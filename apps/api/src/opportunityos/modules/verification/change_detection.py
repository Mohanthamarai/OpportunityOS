import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.db.models import (
    FieldVerificationState,
    Opportunity,
    OpportunityVersion,
    SourceChangeEvent,
)

TRACKED_CHANGE_FIELDS = (
    "title",
    "deadline_at",
    "original_deadline_text",
    "starts_at",
    "ends_at",
    "eligibility_summary",
    "fee_amount",
    "fee_currency",
    "reward_amount_min",
    "reward_amount_max",
    "reward_currency",
    "application_url",
    "official_url",
    "source_external_status",
)


def _classify_change(field_name: str, new_value: object) -> str:
    if field_name == "deadline_at":
        return "deadline_changed"
    if field_name in {"application_url", "official_url"}:
        return "link_changed"
    if field_name == "source_external_status" and isinstance(new_value, str):
        low = new_value.lower()
        if "cancel" in low:
            return "cancellation_signal"
        if "postpon" in low or "defer" in low:
            return "postponement_signal"
    return "value_changed"


async def detect_opportunity_changes(
    session: AsyncSession,
    opportunity: Opportunity,
    incoming_fields: dict[str, object],
    *,
    source_id: str | None = None,
    source_url: str | None = None,
    old_snapshot_id: str | None = None,
    new_snapshot_id: str | None = None,
) -> list[SourceChangeEvent]:
    """Compare incoming snapshot fields against canonical Opportunity without overwriting.

    - Never silently overwrites verified canonical fields.
    - Flags previously verified fields as `conflicting` for human re-review.
    - Missing incoming values (`None`) are NEVER treated as cancellations or deletions.
    - Appends an `OpportunityVersion` record when changes are detected.
    """
    events: list[SourceChangeEvent] = []
    changed_diff: dict[str, dict[str, object]] = {}

    for field_name in TRACKED_CHANGE_FIELDS:
        if field_name not in incoming_fields:
            continue
        new_val = incoming_fields[field_name]
        # Missing text is NEVER proof of cancellation or deletion
        if new_val is None:
            continue

        old_val = getattr(opportunity, field_name, None)
        if hasattr(old_val, "isoformat"):
            old_str = old_val.isoformat()
        elif old_val is not None and not isinstance(old_val, (str, int, float, bool)):
            old_str = str(old_val)
        else:
            old_str = old_val
        if hasattr(new_val, "isoformat"):
            new_str = new_val.isoformat()
        elif new_val is not None and not isinstance(new_val, (str, int, float, bool)):
            new_str = str(new_val)
        else:
            new_str = new_val
        if old_str is not None and str(old_str) == str(new_str):
            continue
        if old_str is None and new_str is None:
            continue

        change_type = _classify_change(field_name, new_str)
        event = SourceChangeEvent(
            opportunity_id=opportunity.id,
            source_id=source_id,
            field_name=field_name,
            change_type=change_type,
            previous_value_json=json.dumps(old_str, default=str),
            new_value_json=json.dumps(new_str, default=str),
            source_url=source_url,
            old_snapshot_id=old_snapshot_id,
            new_snapshot_id=new_snapshot_id,
            review_status="conflict" if old_val is not None else "pending_review",
        )
        session.add(event)
        events.append(event)
        changed_diff[field_name] = {"old": old_str, "new": new_str, "change_type": change_type}

        # Flag previously verified field for re-review instead of overwriting
        fvs = await session.scalar(
            select(FieldVerificationState).where(
                FieldVerificationState.opportunity_id == opportunity.id,
                FieldVerificationState.field_name == field_name,
            )
        )
        if fvs is not None and fvs.status == "verified":
            fvs.status = "conflicting"
            fvs.proposed_value_json = json.dumps(new_str, default=str)
            fvs.raw_snapshot_id = new_snapshot_id
            fvs.source_url = source_url

    if changed_diff:
        latest_ver = (
            await session.scalar(
                select(OpportunityVersion.version_number)
                .where(OpportunityVersion.opportunity_id == opportunity.id)
                .order_by(OpportunityVersion.version_number.desc())
                .limit(1)
            )
            or 0
        )
        session.add(
            OpportunityVersion(
                opportunity_id=opportunity.id,
                version_number=latest_ver + 1,
                changed_fields_json=changed_diff,
                raw_snapshot_id=new_snapshot_id,
                change_reason="conflict_detected",
            )
        )

    await session.commit()
    return events
