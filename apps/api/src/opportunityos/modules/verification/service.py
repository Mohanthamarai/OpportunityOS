import json
import re
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.db.models import (
    AuditLog,
    Category,
    FieldVerificationState,
    MergeHistory,
    Opportunity,
    OpportunityCandidate,
    OpportunityEligibilityCountry,
    OpportunitySource,
    PublicationDecision,
    SourceChangeEvent,
    SourceItem,
)
from opportunityos.modules.ingestion.standards import (
    validate_country_code,
    validate_currency_code,
)
from opportunityos.modules.intelligence.translations import mark_stale_translations

_TRANSLATABLE_OPP_FIELDS = frozenset(
    {"title", "summary", "description", "eligibility_summary", "reward_summary"}
)

PUBLICATION_POLICY_VERSION = "v1.0"


class ModerationError(ValueError):
    """Base error for invalid moderation transitions."""


class VersionConflictError(ModerationError):
    """Raised on optimistic-locking version mismatch (concurrent reviewer edit)."""


class PublicationPolicyError(ModerationError):
    """Raised when an opportunity does not satisfy explicit publication policy checks."""


def _write_audit(
    session: AsyncSession,
    *,
    actor_user_id: str,
    actor_role: str,
    action: str,
    entity_type: str,
    entity_id: str,
    before_state: dict | None = None,
    after_state: dict | None = None,
) -> None:
    session.add(
        AuditLog(
            actor_user_id=actor_user_id,
            actor_type=actor_role,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before_state=before_state,
            after_state=after_state,
        )
    )


async def decide_field_verification(
    session: AsyncSession,
    *,
    field_state_id: str,
    decision: str,  # "verified" | "rejected"
    actor_user_id: str,
    actor_role: str,
    corrected_value: object | None = None,
    reason: str | None = None,
) -> FieldVerificationState:
    if decision not in {"verified", "rejected"}:
        raise ModerationError(f"Unsupported field decision: {decision!r}")
    if decision == "rejected" and not (reason and reason.strip()):
        raise ModerationError("A reason is required when rejecting a field.")
    if corrected_value is not None and not (reason and reason.strip()):
        raise ModerationError("A reason is required when correcting a field value.")

    fvs = await session.scalar(
        select(FieldVerificationState).where(FieldVerificationState.id == field_state_id)
    )
    if fvs is None:
        raise ModerationError("Field verification record not found.")

    before = {
        "status": fvs.status,
        "canonical_value_json": fvs.canonical_value_json,
        "reason": fvs.reason,
    }
    now = datetime.now(UTC)
    fvs.status = decision
    fvs.reviewer_user_id = actor_user_id
    fvs.verified_at = now
    fvs.last_checked_at = now
    fvs.reason = reason

    if decision == "verified":
        if corrected_value is not None:
            fvs.canonical_value_json = json.dumps(corrected_value, default=str)
        elif fvs.proposed_value_json is not None:
            fvs.canonical_value_json = fvs.proposed_value_json

        # Atomically propagate verified translatable field changes to Opportunity
        # and mark dependent translations stale in the same transaction.
        if fvs.opportunity_id is not None and fvs.field_name in _TRANSLATABLE_OPP_FIELDS:
            opp = await session.scalar(
                select(Opportunity).where(Opportunity.id == fvs.opportunity_id)
            )
            if opp is not None:
                if corrected_value is not None:
                    setattr(opp, fvs.field_name, str(corrected_value))
                elif fvs.proposed_value_json is not None:
                    try:
                        parsed = json.loads(fvs.proposed_value_json)
                    except (TypeError, ValueError):
                        parsed = fvs.proposed_value_json
                    if parsed is not None:
                        setattr(opp, fvs.field_name, str(parsed))
                await mark_stale_translations(session, opp)

    _write_audit(
        session,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=f"field.{decision}",
        entity_type="field_verification_state",
        entity_id=fvs.id,
        before_state=before,
        after_state={
            "status": fvs.status,
            "canonical_value_json": fvs.canonical_value_json,
            "reason": fvs.reason,
        },
    )
    await session.commit()
    await session.refresh(fvs)
    return fvs


async def approve_duplicate_merge(
    session: AsyncSession,
    *,
    candidate_id: str,
    primary_opportunity_id: str,
    actor_user_id: str,
    actor_role: str,
    reason: str,
) -> MergeHistory:
    """Link a duplicate candidate to an existing opportunity without destroying either record."""
    if not reason.strip():
        raise ModerationError("Merge approval requires an explicit reason.")

    cand = await session.scalar(
        select(OpportunityCandidate).where(OpportunityCandidate.id == candidate_id)
    )
    opp = await session.scalar(select(Opportunity).where(Opportunity.id == primary_opportunity_id))
    if cand is None or opp is None:
        raise ModerationError("Candidate or primary opportunity not found.")

    existing_link = await session.scalar(
        select(OpportunitySource).where(
            OpportunitySource.opportunity_id == opp.id,
            OpportunitySource.original_url == cand.original_url,
        )
    )
    if existing_link is None:
        session.add(
            OpportunitySource(
                opportunity_id=opp.id,
                source_id=cand.source_id,
                raw_snapshot_id=cand.raw_snapshot_id,
                external_id=cand.external_id,
                original_url=cand.original_url,
                canonical_url=cand.canonical_url,
                is_primary=False,
            )
        )

    if cand.source_item_id:
        si = await session.scalar(select(SourceItem).where(SourceItem.id == cand.source_item_id))
        if si is not None:
            si.linked_opportunity_id = opp.id

    cand.status = "linked_existing"
    cand.duplicate_of_opportunity_id = opp.id

    merge = MergeHistory(
        primary_opportunity_id=opp.id,
        candidate_id=cand.id,
        decided_by_user_id=actor_user_id,
        decision_reason=reason,
    )
    session.add(merge)
    await session.flush()

    _write_audit(
        session,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="duplicate.merge_approved",
        entity_type="opportunity",
        entity_id=opp.id,
        after_state={"candidate_id": cand.id, "reason": reason},
    )
    await session.commit()
    await session.refresh(merge)
    return merge


async def publish_opportunity(
    session: AsyncSession,
    *,
    opportunity_id: str,
    expected_version: int,
    actor_user_id: str,
    actor_role: str,
    reason: str | None = None,
) -> Opportunity:
    """Explicit controlled publication enforcing policy checks & optimistic locking."""
    opp = await session.scalar(select(Opportunity).where(Opportunity.id == opportunity_id))
    if opp is None:
        raise ModerationError("Opportunity not found.")
    if opp.version != expected_version:
        raise VersionConflictError(
            f"Version conflict: expected {expected_version}, current is {opp.version}."
        )

    # Policy check 1: required identity/application fields
    if not opp.title or not opp.title.strip():
        raise PublicationPolicyError("Opportunity title is required to publish.")
    if not (opp.official_url or opp.application_url):
        raise PublicationPolicyError("Official or application URL is required to publish.")

    # Policy check 2: no unresolved critical conflicts
    open_conflicts = (
        await session.scalars(
            select(SourceChangeEvent).where(
                SourceChangeEvent.opportunity_id == opp.id,
                SourceChangeEvent.review_status == "conflict",
            )
        )
    ).all()
    if open_conflicts:
        raise PublicationPolicyError(
            f"Cannot publish with {len(open_conflicts)} unresolved source conflict(s)."
        )

    # Policy check 3: required fields explicitly verified by a human reviewer
    verified_fields = {
        fvs.field_name
        for fvs in (
            await session.scalars(
                select(FieldVerificationState).where(
                    FieldVerificationState.opportunity_id == opp.id,
                    FieldVerificationState.status == "verified",
                    FieldVerificationState.reviewer_user_id.is_not(None),
                )
            )
        ).all()
    }
    if "title" not in verified_fields:
        raise PublicationPolicyError("Field 'title' must be human-verified before publishing.")
    if not ({"official_url", "application_url"} & verified_fields):
        raise PublicationPolicyError(
            "Either 'official_url' or 'application_url' must be human-verified before publishing."
        )

    now = datetime.now(UTC)
    before = {
        "verification_status": opp.verification_status,
        "is_published": opp.is_published,
        "version": opp.version,
    }
    opp.verification_status = "verified"
    opp.is_published = True
    opp.published_at = now
    opp.last_verified_at = now
    opp.published_by_user_id = actor_user_id
    opp.publication_policy_version = PUBLICATION_POLICY_VERSION
    opp.approved_version = opp.version
    opp.version += 1

    session.add(
        PublicationDecision(
            opportunity_id=opp.id,
            action="publish",
            actor_user_id=actor_user_id,
            policy_version=PUBLICATION_POLICY_VERSION,
            approved_version=opp.approved_version,
            reason=reason,
        )
    )
    _write_audit(
        session,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="opportunity.published",
        entity_type="opportunity",
        entity_id=opp.id,
        before_state=before,
        after_state={
            "verification_status": opp.verification_status,
            "is_published": True,
            "version": opp.version,
            "policy_version": PUBLICATION_POLICY_VERSION,
        },
    )
    await session.commit()
    await session.refresh(opp)
    return opp


async def unpublish_or_withdraw_opportunity(
    session: AsyncSession,
    *,
    opportunity_id: str,
    action: str,  # "unpublish" | "withdraw"
    expected_version: int,
    actor_user_id: str,
    actor_role: str,
    reason: str,
) -> Opportunity:
    if action not in {"unpublish", "withdraw"}:
        raise ModerationError(f"Invalid action: {action!r}")
    if not reason.strip():
        raise ModerationError(f"Reason is required to {action} an opportunity.")

    opp = await session.scalar(select(Opportunity).where(Opportunity.id == opportunity_id))
    if opp is None:
        raise ModerationError("Opportunity not found.")
    if opp.version != expected_version:
        raise VersionConflictError(
            f"Version conflict: expected {expected_version}, current is {opp.version}."
        )

    before = {
        "is_published": opp.is_published,
        "lifecycle_status": opp.lifecycle_status,
        "version": opp.version,
    }
    now = datetime.now(UTC)
    opp.is_published = False
    if action == "withdraw":
        opp.lifecycle_status = "withdrawn"
        opp.withdrawn_at = now
        opp.withdrawal_reason = reason
    opp.version += 1

    session.add(
        PublicationDecision(
            opportunity_id=opp.id,
            action=action,
            actor_user_id=actor_user_id,
            policy_version=PUBLICATION_POLICY_VERSION,
            approved_version=opp.version,
            reason=reason,
        )
    )
    _write_audit(
        session,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=f"opportunity.{action}",
        entity_type="opportunity",
        entity_id=opp.id,
        before_state=before,
        after_state={
            "is_published": False,
            "lifecycle_status": opp.lifecycle_status,
            "version": opp.version,
            "reason": reason,
        },
    )
    await session.commit()
    await session.refresh(opp)
    return opp


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:200] or "opportunity"


def validate_fee_pair(
    fee_amount: Decimal | None,
    fee_currency: str | None,
) -> tuple[Decimal | None, str | None]:
    """Validate fee amount/currency while preserving NULL vs 0 distinction."""
    if fee_amount is not None and fee_amount < 0:
        raise ModerationError("fee_amount cannot be negative.")
    norm_currency = validate_currency_code(fee_currency) if fee_currency is not None else None
    if fee_amount is not None and fee_amount > 0 and not norm_currency:
        raise ModerationError("fee_currency (ISO 4217) is required when fee_amount > 0.")
    return fee_amount, norm_currency


async def set_opportunity_eligibility_countries(
    session: AsyncSession,
    *,
    opportunity: Opportunity,
    included: list[str] | None = None,
    excluded: list[str] | None = None,
    actor_user_id: str | None = None,
    actor_role: str = "reviewer",
) -> list[OpportunityEligibilityCountry]:
    """Validate and replace applicant country eligibility rules for an opportunity.

    Enforces:
    - ISO 3166-1 alpha-2 uppercase country codes.
    - No country may appear in both ``included`` and ``excluded``.
    - Global opportunities (``is_global=True``) cannot have ``included`` country rules.
    """
    norm_included = sorted({validate_country_code(c) for c in (included or [])})
    norm_excluded = sorted({validate_country_code(c) for c in (excluded or [])})

    if opportunity.is_global and norm_included:
        raise ModerationError(
            "Global opportunities (is_global=True) cannot also specify included country rules."
        )
    overlap = set(norm_included) & set(norm_excluded)
    if overlap:
        raise ModerationError(
            f"Countries cannot be both included and excluded: {', '.join(sorted(overlap))}"
        )

    await session.execute(
        delete(OpportunityEligibilityCountry).where(
            OpportunityEligibilityCountry.opportunity_id == opportunity.id
        )
    )
    rows: list[OpportunityEligibilityCountry] = []
    for code in norm_included:
        row = OpportunityEligibilityCountry(
            opportunity_id=opportunity.id,
            country_code=code,
            rule_type="included",
        )
        session.add(row)
        rows.append(row)
    for code in norm_excluded:
        row = OpportunityEligibilityCountry(
            opportunity_id=opportunity.id,
            country_code=code,
            rule_type="excluded",
        )
        session.add(row)
        rows.append(row)

    if actor_user_id is not None:
        _write_audit(
            session,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action="eligibility.countries_updated",
            entity_type="opportunity",
            entity_id=opportunity.id,
            after_state={"included": norm_included, "excluded": norm_excluded},
        )
    await session.flush()
    return rows


async def promote_candidate_to_opportunity(
    session: AsyncSession,
    *,
    candidate_id: str,
    category_slug: str,
    actor_user_id: str,
    actor_role: str = "reviewer",
    canonical_slug: str | None = None,
    eligible_countries_included: list[str] | None = None,
    eligible_countries_excluded: list[str] | None = None,
) -> Opportunity:
    """Promote a staged candidate into an unpublished, pending_review Opportunity.

    - Preserves ``fee_amount`` (distinguishing ``0`` from ``NULL``) and ``fee_currency``.
    - Preserves ``original_deadline_text`` even when ``deadline_at`` is ``NULL``.
    - Never auto-verifies or auto-publishes.
    - Never infers applicant eligibility from host ``country_code``.
    """
    cand = await session.scalar(
        select(OpportunityCandidate).where(OpportunityCandidate.id == candidate_id)
    )
    if cand is None:
        raise ModerationError("Candidate not found.")

    category = await session.scalar(select(Category).where(Category.slug == category_slug))
    if category is None:
        raise ModerationError(f"Unknown category slug: {category_slug!r}")

    fee_amount, fee_currency = validate_fee_pair(cand.fee_amount, cand.fee_currency)
    slug = canonical_slug or f"{_slugify(cand.title)}-{cand.id[:8]}"

    opp = Opportunity(
        category_id=category.id,
        canonical_slug=slug,
        title=cand.title,
        summary=cand.summary,
        description=cand.description,
        language_code=cand.language_code,
        format=cand.format,
        country_code=cand.country_code,
        region=cand.region,
        city=cand.city,
        is_global=cand.is_global,
        starts_at=cand.starts_at,
        ends_at=cand.ends_at,
        deadline_at=cand.deadline_at,
        original_deadline_text=cand.original_deadline_text,
        timezone_hint=cand.timezone_hint,
        reward_amount_min=cand.reward_amount_min,
        reward_amount_max=cand.reward_amount_max,
        reward_currency=validate_currency_code(cand.reward_currency)
        if cand.reward_currency
        else None,
        reward_interval=cand.reward_interval,
        reward_summary=cand.reward_summary,
        fee_amount=fee_amount,
        fee_currency=fee_currency,
        eligibility_summary=cand.eligibility_summary,
        source_external_status=cand.source_external_status,
        application_url=cand.application_url,
        official_url=cand.official_url,
        # Strictly unpublished & pending human review
        verification_status="pending_review",
        lifecycle_status="draft",
        is_published=False,
    )
    session.add(opp)
    await session.flush()

    if eligible_countries_included or eligible_countries_excluded:
        await set_opportunity_eligibility_countries(
            session,
            opportunity=opp,
            included=eligible_countries_included,
            excluded=eligible_countries_excluded,
        )

    session.add(
        OpportunitySource(
            opportunity_id=opp.id,
            source_id=cand.source_id,
            raw_snapshot_id=cand.raw_snapshot_id,
            external_id=cand.external_id,
            original_url=cand.original_url,
            canonical_url=cand.canonical_url,
            is_primary=True,
        )
    )

    if cand.source_item_id:
        si = await session.scalar(select(SourceItem).where(SourceItem.id == cand.source_item_id))
        if si is not None:
            si.linked_opportunity_id = opp.id

    pending_fields: dict[str, object] = {
        "title": cand.title,
        "official_url": cand.official_url,
        "application_url": cand.application_url,
        "deadline_at": cand.deadline_at.isoformat() if cand.deadline_at else None,
        "original_deadline_text": cand.original_deadline_text,
        "fee_amount": str(fee_amount) if fee_amount is not None else None,
        "fee_currency": fee_currency,
        "eligibility_summary": cand.eligibility_summary,
    }
    for fname, val in pending_fields.items():
        if val is None:
            continue
        session.add(
            FieldVerificationState(
                opportunity_id=opp.id,
                candidate_id=cand.id,
                field_name=fname,
                proposed_value_json=json.dumps(val, default=str),
                raw_snapshot_id=cand.raw_snapshot_id,
                source_url=cand.original_url,
                status="pending",
            )
        )

    cand.duplicate_of_opportunity_id = opp.id
    _write_audit(
        session,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="candidate.promoted",
        entity_type="opportunity",
        entity_id=opp.id,
        after_state={
            "candidate_id": cand.id,
            "is_published": False,
            "verification_status": "pending_review",
            "has_original_deadline_text": cand.original_deadline_text is not None,
            "fee_amount": str(fee_amount) if fee_amount is not None else None,
        },
    )
    await session.commit()
    await session.refresh(opp)
    return opp
