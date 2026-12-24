from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.core.security import (
    AuthenticatedPrincipal,
    require_admin,
    require_auditor,
    require_reviewer,
)
from opportunityos.db.models import (
    AuditLog,
    OpportunityCandidate,
    SourceChangeEvent,
)
from opportunityos.db.session import get_db_session
from opportunityos.modules.verification.service import (
    ModerationError,
    PublicationPolicyError,
    VersionConflictError,
    approve_duplicate_merge,
    decide_field_verification,
    publish_opportunity,
    unpublish_or_withdraw_opportunity,
)

reviews_router = APIRouter(prefix="/admin/reviews", tags=["admin-reviews"])


class PendingCandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source_id: str
    external_id: str | None = None
    title: str
    original_url: str
    canonical_url: str
    category_slugs_json: list = Field(default_factory=list)
    status: str
    is_published: bool
    duplicate_of_opportunity_id: str | None = None
    created_at: datetime


class FieldStateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    opportunity_id: str | None = None
    candidate_id: str | None = None
    field_name: str
    proposed_value_json: str | None = None
    canonical_value_json: str | None = None
    status: str
    reason: str | None = None
    verified_at: datetime | None = None


class FieldDecisionIn(BaseModel):
    decision: Literal["verified", "rejected"]
    corrected_value: object | None = None
    reason: str | None = None


class MergeApproveIn(BaseModel):
    primary_opportunity_id: str
    reason: str = Field(min_length=3)


class PublishIn(BaseModel):
    expected_version: int = Field(ge=1)
    reason: str | None = None


class WithdrawIn(BaseModel):
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3)


class ChangeEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    opportunity_id: str
    field_name: str
    change_type: str
    previous_value_json: str | None = None
    new_value_json: str | None = None
    review_status: str
    detected_at: datetime


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    actor_user_id: str | None = None
    actor_type: str
    action: str
    entity_type: str
    entity_id: str
    before_state: dict | None = None
    after_state: dict | None = None
    created_at: datetime


@reviews_router.get("/candidates", response_model=list[PendingCandidateOut])
async def list_pending_candidates(
    status_filter: str | None = Query(default=None, alias="status"),
    source_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    session: AsyncSession = Depends(get_db_session),
) -> list[PendingCandidateOut]:
    stmt = select(OpportunityCandidate)
    if status_filter:
        stmt = stmt.where(OpportunityCandidate.status == status_filter)
    if source_id:
        stmt = stmt.where(OpportunityCandidate.source_id == source_id)
    rows = (
        await session.scalars(stmt.order_by(OpportunityCandidate.created_at.desc()).limit(limit))
    ).all()
    return [PendingCandidateOut.model_validate(r) for r in rows]


@reviews_router.get("/changes", response_model=list[ChangeEventOut])
async def list_source_changes(
    opportunity_id: str | None = Query(default=None),
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    session: AsyncSession = Depends(get_db_session),
) -> list[ChangeEventOut]:
    stmt = select(SourceChangeEvent)
    if opportunity_id:
        stmt = stmt.where(SourceChangeEvent.opportunity_id == opportunity_id)
    rows = (
        await session.scalars(stmt.order_by(SourceChangeEvent.detected_at.desc()).limit(100))
    ).all()
    return [ChangeEventOut.model_validate(r) for r in rows]


@reviews_router.get("/audit-logs", response_model=list[AuditLogOut])
async def list_audit_logs(
    entity_id: str | None = Query(default=None),
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    session: AsyncSession = Depends(get_db_session),
) -> list[AuditLogOut]:
    stmt = select(AuditLog)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    rows = (await session.scalars(stmt.order_by(AuditLog.created_at.desc()).limit(100))).all()
    return [AuditLogOut.model_validate(r) for r in rows]


@reviews_router.post("/fields/{field_state_id}/decide", response_model=FieldStateOut)
async def decide_field(
    field_state_id: str,
    payload: FieldDecisionIn,
    principal: AuthenticatedPrincipal = Depends(require_reviewer),
    session: AsyncSession = Depends(get_db_session),
) -> FieldStateOut:
    try:
        updated = await decide_field_verification(
            session,
            field_state_id=field_state_id,
            decision=payload.decision,
            actor_user_id=principal.user_id,
            actor_role=principal.role,
            corrected_value=payload.corrected_value,
            reason=payload.reason,
        )
    except ModerationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return FieldStateOut.model_validate(updated)


@reviews_router.post("/candidates/{candidate_id}/merge")
async def merge_duplicate_candidate(
    candidate_id: str,
    payload: MergeApproveIn,
    principal: AuthenticatedPrincipal = Depends(require_reviewer),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    try:
        merge = await approve_duplicate_merge(
            session,
            candidate_id=candidate_id,
            primary_opportunity_id=payload.primary_opportunity_id,
            actor_user_id=principal.user_id,
            actor_role=principal.role,
            reason=payload.reason,
        )
    except ModerationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"merge_id": merge.id, "primary_opportunity_id": merge.primary_opportunity_id}


@reviews_router.post("/opportunities/{opportunity_id}/publish")
async def publish_opp(
    opportunity_id: str,
    payload: PublishIn,
    principal: AuthenticatedPrincipal = Depends(require_reviewer),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    try:
        opp = await publish_opportunity(
            session,
            opportunity_id=opportunity_id,
            expected_version=payload.expected_version,
            actor_user_id=principal.user_id,
            actor_role=principal.role,
            reason=payload.reason,
        )
    except VersionConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (PublicationPolicyError, ModerationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "id": opp.id,
        "is_published": opp.is_published,
        "version": opp.version,
        "policy_version": opp.publication_policy_version,
    }


@reviews_router.post("/opportunities/{opportunity_id}/unpublish")
async def unpublish_opp(
    opportunity_id: str,
    payload: WithdrawIn,
    principal: AuthenticatedPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    try:
        opp = await unpublish_or_withdraw_opportunity(
            session,
            opportunity_id=opportunity_id,
            action="unpublish",
            expected_version=payload.expected_version,
            actor_user_id=principal.user_id,
            actor_role=principal.role,
            reason=payload.reason,
        )
    except VersionConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ModerationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"id": opp.id, "is_published": opp.is_published, "version": opp.version}


@reviews_router.post("/opportunities/{opportunity_id}/withdraw")
async def withdraw_opp(
    opportunity_id: str,
    payload: WithdrawIn,
    principal: AuthenticatedPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    try:
        opp = await unpublish_or_withdraw_opportunity(
            session,
            opportunity_id=opportunity_id,
            action="withdraw",
            expected_version=payload.expected_version,
            actor_user_id=principal.user_id,
            actor_role=principal.role,
            reason=payload.reason,
        )
    except VersionConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ModerationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "id": opp.id,
        "is_published": opp.is_published,
        "lifecycle_status": opp.lifecycle_status,
        "version": opp.version,
    }
