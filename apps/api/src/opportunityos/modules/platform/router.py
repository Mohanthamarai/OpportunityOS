"""Phase 5 user platform API routes under /api/v1/me/*."""

import calendar as py_calendar
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from opportunityos.core.security import AuthenticatedPrincipal, get_current_user
from opportunityos.db.models import (
    ApplicationStatusHistory,
    CollectionItem,
    Notification,
    NotificationPreference,
    Opportunity,
    OpportunityCollection,
    ReminderSchedule,
    SavedSearch,
    User,
    UserProfile,
    UserTrackedOpportunity,
)
from opportunityos.db.session import get_db_session
from opportunityos.modules.opportunities.router import _to_summary
from opportunityos.modules.platform.recommendations import score_recommendations
from opportunityos.modules.platform.schemas import (
    ApplicationCreateIn,
    ApplicationOut,
    ApplicationPatchIn,
    ApplicationStatusHistoryOut,
    CalendarEventOut,
    CalendarOut,
    CollectionCreateIn,
    CollectionItemIn,
    CollectionItemOut,
    CollectionOut,
    DeleteStatusOut,
    NotificationListOut,
    NotificationOut,
    NotificationPreferenceIn,
    NotificationPreferenceOut,
    RecommendationItemOut,
    RecommendationsOut,
    ReminderCreateIn,
    ReminderOut,
    ReminderPatchIn,
    SavedOpportunityIn,
    SavedOpportunityOut,
    SavedSearchCreateIn,
    SavedSearchOut,
    SavedSearchPatchIn,
    UserProfileDetailOut,
    UserProfileIn,
)

platform_router = APIRouter(prefix="/me", tags=["platform"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


async def ensure_user_exists(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
) -> User:
    """Idempotently provision a User row on first authenticated write."""
    existing = await session.get(User, principal.user_id)
    if existing is not None:
        return existing

    safe_role = principal.role if principal.role in {"user", "reviewer", "admin"} else "user"
    email = principal.email or f"{principal.user_id}@placeholder.local"

    user = User(
        id=principal.user_id,
        email=email,
        role=safe_role,
    )
    session.add(user)
    try:
        await session.flush()
        return user
    except IntegrityError:
        await session.rollback()
        existing = await session.get(User, principal.user_id)
        if existing is not None:
            return existing
        # Handle rare email uniqueness collision with a deterministic synthetic email
        user = User(
            id=principal.user_id,
            email=f"{principal.user_id}@placeholder.local",
            role=safe_role,
        )
        session.add(user)
        await session.flush()
        return user


async def _get_published_verified_opportunity(
    session: AsyncSession,
    opportunity_id: str,
) -> Opportunity:
    stmt = (
        select(Opportunity)
        .options(
            selectinload(Opportunity.category),
            selectinload(Opportunity.organization),
            selectinload(Opportunity.eligibility_countries),
        )
        .where(
            Opportunity.id == opportunity_id,
            Opportunity.is_published.is_(True),
            Opportunity.verification_status == "verified",
        )
    )
    opp = await session.scalar(stmt)
    if opp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Published verified opportunity not found.",
        )
    return opp


def _profile_is_complete(profile: UserProfile | None) -> bool:
    if profile is None:
        return False
    return bool(
        profile.persona
        or profile.country_code
        or profile.preferred_categories_json
        or profile.interests_json
        or profile.skills_json
    )


def _profile_to_out(user_id: str, profile: UserProfile | None) -> UserProfileDetailOut:
    if profile is None:
        return UserProfileDetailOut(user_id=user_id, is_complete=False)
    return UserProfileDetailOut(
        user_id=profile.user_id,
        display_name=profile.display_name,
        persona=profile.persona,
        country_code=profile.country_code,
        preferred_regions=list(profile.preferred_regions_json or []),
        education_level=profile.education_level,
        field_of_study=profile.field_of_study,
        skills=list(profile.skills_json or []),
        interests=list(profile.interests_json or []),
        preferred_categories=list(profile.preferred_categories_json or []),
        preferred_formats=list(profile.preferred_formats_json or []),
        experience_level=profile.experience_level,
        preferred_languages=list(profile.preferred_languages_json or []),
        timezone=profile.timezone,
        is_complete=_profile_is_complete(profile),
        updated_at=profile.updated_at,
    )


async def create_notification_idempotent(
    session: AsyncSession,
    *,
    user_id: str,
    notification_type: str,
    title: str,
    body: str,
    dedup_key: str,
    opportunity_id: str | None = None,
    scheduled_for: datetime | None = None,
) -> tuple[Notification, bool]:
    """Create an in-app notification deduplicated on (user_id, dedup_key).

    Returns ``(notification, created)`` where ``created`` is False if a matching
    notification already existed for this user and dedup key.
    """
    existing = await session.scalar(
        select(Notification).where(
            Notification.user_id == user_id,
            Notification.dedup_key == dedup_key,
        )
    )
    if existing is not None:
        return existing, False

    notification = Notification(
        user_id=user_id,
        opportunity_id=opportunity_id,
        notification_type=notification_type,
        title=title,
        body=body,
        dedup_key=dedup_key,
        delivery_status="in_app_delivered",
        is_read=False,
        scheduled_for=scheduled_for,
    )
    session.add(notification)
    try:
        await session.flush()
        return notification, True
    except IntegrityError:
        await session.rollback()
        existing = await session.scalar(
            select(Notification).where(
                Notification.user_id == user_id,
                Notification.dedup_key == dedup_key,
            )
        )
        if existing is not None:
            return existing, False
        raise


def _is_opportunity_available(opp: Opportunity) -> bool:
    return (
        bool(opp.is_published)
        and opp.verification_status == "verified"
        and opp.lifecycle_status not in {"withdrawn", "cancelled"}
    )


def _application_to_out(tracked: UserTrackedOpportunity, opp: Opportunity) -> ApplicationOut:
    return ApplicationOut(
        id=tracked.id,
        opportunity_id=tracked.opportunity_id,
        track_status=tracked.track_status,
        personal_note=tracked.personal_note,
        applied_at=tracked.applied_at,
        personal_deadline_at=tracked.personal_deadline_at,
        application_url=tracked.application_url,
        is_active=tracked.is_active,
        is_available=_is_opportunity_available(opp),
        updated_at=tracked.updated_at,
        external_confirmation=False,
        opportunity=_to_summary(opp),
    )


# ---------------------------------------------------------------------------
# 1. Profile
# ---------------------------------------------------------------------------


@platform_router.get("/profile", response_model=UserProfileDetailOut)
async def get_my_profile(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> UserProfileDetailOut:
    profile = await session.get(UserProfile, principal.user_id)
    return _profile_to_out(principal.user_id, profile)


@platform_router.put("/profile", response_model=UserProfileDetailOut)
async def upsert_my_profile(
    payload: UserProfileIn,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> UserProfileDetailOut:
    await ensure_user_exists(session, principal)
    profile = await session.get(UserProfile, principal.user_id)
    country_code = payload.country_code.upper() if payload.country_code else None

    if profile is None:
        profile = UserProfile(
            user_id=principal.user_id,
            display_name=payload.display_name,
            persona=payload.persona,
            country_code=country_code,
            preferred_regions_json=payload.preferred_regions,
            education_level=payload.education_level,
            field_of_study=payload.field_of_study,
            skills_json=payload.skills,
            interests_json=payload.interests,
            preferred_categories_json=payload.preferred_categories,
            preferred_formats_json=list(payload.preferred_formats),
            experience_level=payload.experience_level,
            preferred_languages_json=payload.preferred_languages,
            timezone=payload.timezone,
        )
        session.add(profile)
    else:
        profile.display_name = payload.display_name
        profile.persona = payload.persona
        profile.country_code = country_code
        profile.preferred_regions_json = payload.preferred_regions
        profile.education_level = payload.education_level
        profile.field_of_study = payload.field_of_study
        profile.skills_json = payload.skills
        profile.interests_json = payload.interests
        profile.preferred_categories_json = payload.preferred_categories
        profile.preferred_formats_json = list(payload.preferred_formats)
        profile.experience_level = payload.experience_level
        profile.preferred_languages_json = payload.preferred_languages
        profile.timezone = payload.timezone

    await session.commit()
    await session.refresh(profile)
    return _profile_to_out(principal.user_id, profile)


# ---------------------------------------------------------------------------
# 2. Saved / Bookmarks & Collections
# ---------------------------------------------------------------------------


@platform_router.get("/saved", response_model=list[SavedOpportunityOut])
async def list_saved_opportunities(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[SavedOpportunityOut]:
    stmt = (
        select(UserTrackedOpportunity, Opportunity)
        .join(Opportunity, UserTrackedOpportunity.opportunity_id == Opportunity.id)
        .options(
            selectinload(Opportunity.category),
            selectinload(Opportunity.organization),
            selectinload(Opportunity.eligibility_countries),
        )
        .where(
            UserTrackedOpportunity.user_id == principal.user_id,
            UserTrackedOpportunity.is_active.is_(True),
        )
        .order_by(UserTrackedOpportunity.updated_at.desc())
    )
    rows = (await session.execute(stmt)).all()
    return [
        SavedOpportunityOut(
            id=tracked.id,
            opportunity_id=tracked.opportunity_id,
            track_status=tracked.track_status,
            personal_note=tracked.personal_note,
            is_active=tracked.is_active,
            is_available=_is_opportunity_available(opp),
            updated_at=tracked.updated_at,
            opportunity=_to_summary(opp),
        )
        for tracked, opp in rows
    ]


@platform_router.post(
    "/saved",
    response_model=SavedOpportunityOut,
    status_code=status.HTTP_201_CREATED,
)
async def save_opportunity(
    payload: SavedOpportunityIn,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> SavedOpportunityOut:
    await ensure_user_exists(session, principal)
    opp = await _get_published_verified_opportunity(session, payload.opportunity_id)

    existing = await session.scalar(
        select(UserTrackedOpportunity).where(
            UserTrackedOpportunity.user_id == principal.user_id,
            UserTrackedOpportunity.opportunity_id == opp.id,
        )
    )
    if existing is None:
        tracked = UserTrackedOpportunity(
            user_id=principal.user_id,
            opportunity_id=opp.id,
            track_status="saved",
            personal_note=payload.personal_note,
            is_active=True,
        )
        session.add(tracked)
        await session.flush()
        session.add(
            ApplicationStatusHistory(
                tracked_id=tracked.id,
                user_id=principal.user_id,
                from_status=None,
                to_status="saved",
                note="Bookmarked opportunity.",
            )
        )
    else:
        tracked = existing
        if not tracked.is_active:
            prev = tracked.track_status
            tracked.is_active = True
            tracked.track_status = "saved"
            session.add(
                ApplicationStatusHistory(
                    tracked_id=tracked.id,
                    user_id=principal.user_id,
                    from_status=prev,
                    to_status="saved",
                    note="Re-bookmarked opportunity.",
                )
            )
        if payload.personal_note is not None:
            tracked.personal_note = payload.personal_note

    await session.commit()
    await session.refresh(tracked)
    return SavedOpportunityOut(
        id=tracked.id,
        opportunity_id=tracked.opportunity_id,
        track_status=tracked.track_status,
        personal_note=tracked.personal_note,
        is_active=tracked.is_active,
        updated_at=tracked.updated_at,
        opportunity=_to_summary(opp),
    )


@platform_router.delete("/saved/{opportunity_id}", response_model=DeleteStatusOut)
async def unsave_opportunity(
    opportunity_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> DeleteStatusOut:
    existing = await session.scalar(
        select(UserTrackedOpportunity).where(
            UserTrackedOpportunity.user_id == principal.user_id,
            UserTrackedOpportunity.opportunity_id == opportunity_id,
        )
    )
    if existing is None or not existing.is_active:
        return DeleteStatusOut(removed=False, id=opportunity_id)

    existing.is_active = False
    await session.commit()
    return DeleteStatusOut(removed=True, id=opportunity_id)


@platform_router.get("/collections", response_model=list[CollectionOut])
async def list_collections(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[CollectionOut]:
    collections = (
        await session.scalars(
            select(OpportunityCollection)
            .where(OpportunityCollection.user_id == principal.user_id)
            .order_by(OpportunityCollection.created_at.desc())
        )
    ).all()

    if not collections:
        return []

    collection_ids = [c.id for c in collections]
    items_stmt = (
        select(CollectionItem, Opportunity)
        .join(Opportunity, CollectionItem.opportunity_id == Opportunity.id)
        .options(
            selectinload(Opportunity.category),
            selectinload(Opportunity.organization),
            selectinload(Opportunity.eligibility_countries),
        )
        .where(
            CollectionItem.user_id == principal.user_id,
            CollectionItem.collection_id.in_(collection_ids),
        )
        .order_by(CollectionItem.created_at.desc())
    )
    item_rows = (await session.execute(items_stmt)).all()
    items_by_collection: dict[str, list[CollectionItemOut]] = {cid: [] for cid in collection_ids}
    for item, opp in item_rows:
        items_by_collection[item.collection_id].append(
            CollectionItemOut(
                id=item.id,
                collection_id=item.collection_id,
                opportunity_id=item.opportunity_id,
                is_available=_is_opportunity_available(opp),
                created_at=item.created_at,
                opportunity=_to_summary(opp),
            )
        )

    return [
        CollectionOut(
            id=c.id,
            name=c.name,
            description=c.description,
            item_count=len(items_by_collection.get(c.id, [])),
            created_at=c.created_at,
            updated_at=c.updated_at,
            items=items_by_collection.get(c.id, []),
        )
        for c in collections
    ]


@platform_router.post(
    "/collections",
    response_model=CollectionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_collection(
    payload: CollectionCreateIn,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CollectionOut:
    await ensure_user_exists(session, principal)
    cleaned_name = payload.name.strip()
    if not cleaned_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Collection name cannot be empty.",
        )

    existing = await session.scalar(
        select(OpportunityCollection).where(
            OpportunityCollection.user_id == principal.user_id,
            OpportunityCollection.name == cleaned_name,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A collection with this name already exists.",
        )

    collection = OpportunityCollection(
        user_id=principal.user_id,
        name=cleaned_name,
        description=payload.description,
    )
    session.add(collection)
    await session.commit()
    await session.refresh(collection)
    return CollectionOut(
        id=collection.id,
        name=collection.name,
        description=collection.description,
        item_count=0,
        created_at=collection.created_at,
        updated_at=collection.updated_at,
        items=[],
    )


@platform_router.delete("/collections/{collection_id}", response_model=DeleteStatusOut)
async def delete_collection(
    collection_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> DeleteStatusOut:
    collection = await session.scalar(
        select(OpportunityCollection).where(
            OpportunityCollection.id == collection_id,
            OpportunityCollection.user_id == principal.user_id,
        )
    )
    if collection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Collection not found.",
        )
    await session.delete(collection)
    await session.commit()
    return DeleteStatusOut(removed=True, id=collection_id)


@platform_router.post(
    "/collections/{collection_id}/items",
    response_model=CollectionItemOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_collection_item(
    collection_id: str,
    payload: CollectionItemIn,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CollectionItemOut:
    await ensure_user_exists(session, principal)
    collection = await session.scalar(
        select(OpportunityCollection).where(
            OpportunityCollection.id == collection_id,
            OpportunityCollection.user_id == principal.user_id,
        )
    )
    if collection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Collection not found.",
        )

    opp = await _get_published_verified_opportunity(session, payload.opportunity_id)

    existing = await session.scalar(
        select(CollectionItem).where(
            CollectionItem.collection_id == collection.id,
            CollectionItem.opportunity_id == opp.id,
            CollectionItem.user_id == principal.user_id,
        )
    )
    if existing is None:
        item = CollectionItem(
            collection_id=collection.id,
            user_id=principal.user_id,
            opportunity_id=opp.id,
        )
        session.add(item)
        await session.commit()
        await session.refresh(item)
    else:
        item = existing

    return CollectionItemOut(
        id=item.id,
        collection_id=item.collection_id,
        opportunity_id=item.opportunity_id,
        created_at=item.created_at,
        opportunity=_to_summary(opp),
    )


@platform_router.delete(
    "/collections/{collection_id}/items/{opportunity_id}",
    response_model=DeleteStatusOut,
)
async def remove_collection_item(
    collection_id: str,
    opportunity_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> DeleteStatusOut:
    collection = await session.scalar(
        select(OpportunityCollection).where(
            OpportunityCollection.id == collection_id,
            OpportunityCollection.user_id == principal.user_id,
        )
    )
    if collection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Collection not found.",
        )

    item = await session.scalar(
        select(CollectionItem).where(
            CollectionItem.collection_id == collection.id,
            CollectionItem.opportunity_id == opportunity_id,
            CollectionItem.user_id == principal.user_id,
        )
    )
    if item is None:
        return DeleteStatusOut(removed=False, id=opportunity_id)

    await session.delete(item)
    await session.commit()
    return DeleteStatusOut(removed=True, id=opportunity_id)


# ---------------------------------------------------------------------------
# 3. Saved Searches
# ---------------------------------------------------------------------------


@platform_router.get("/saved-searches", response_model=list[SavedSearchOut])
async def list_saved_searches(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[SavedSearchOut]:
    rows = (
        await session.scalars(
            select(SavedSearch)
            .where(SavedSearch.user_id == principal.user_id)
            .order_by(SavedSearch.created_at.desc())
        )
    ).all()
    return [SavedSearchOut.model_validate(row) for row in rows]


@platform_router.post(
    "/saved-searches",
    response_model=SavedSearchOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_saved_search(
    payload: SavedSearchCreateIn,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> SavedSearchOut:
    await ensure_user_exists(session, principal)
    saved_search = SavedSearch(
        user_id=principal.user_id,
        name=payload.name.strip(),
        filter_query=payload.filter_query,
        notify_frequency=payload.notify_frequency,
    )
    session.add(saved_search)
    await session.commit()
    await session.refresh(saved_search)
    return SavedSearchOut.model_validate(saved_search)


@platform_router.patch("/saved-searches/{search_id}", response_model=SavedSearchOut)
async def update_saved_search(
    search_id: str,
    payload: SavedSearchPatchIn,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> SavedSearchOut:
    saved_search = await session.scalar(
        select(SavedSearch).where(
            SavedSearch.id == search_id,
            SavedSearch.user_id == principal.user_id,
        )
    )
    if saved_search is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Saved search not found.",
        )

    if payload.name is not None:
        saved_search.name = payload.name.strip()
    if payload.filter_query is not None:
        saved_search.filter_query = payload.filter_query
    if payload.notify_frequency is not None:
        saved_search.notify_frequency = payload.notify_frequency

    await session.commit()
    await session.refresh(saved_search)
    return SavedSearchOut.model_validate(saved_search)


@platform_router.delete("/saved-searches/{search_id}", response_model=DeleteStatusOut)
async def delete_saved_search(
    search_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> DeleteStatusOut:
    saved_search = await session.scalar(
        select(SavedSearch).where(
            SavedSearch.id == search_id,
            SavedSearch.user_id == principal.user_id,
        )
    )
    if saved_search is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Saved search not found.",
        )
    await session.delete(saved_search)
    await session.commit()
    return DeleteStatusOut(removed=True, id=search_id)


# ---------------------------------------------------------------------------
# 4. Deterministic Recommendations
# ---------------------------------------------------------------------------


@platform_router.get("/recommendations", response_model=RecommendationsOut)
async def get_recommendations(
    limit: int = Query(default=20, ge=1, le=50),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> RecommendationsOut:
    profile = await session.get(UserProfile, principal.user_id)
    saved_searches = list(
        (
            await session.scalars(
                select(SavedSearch).where(SavedSearch.user_id == principal.user_id)
            )
        ).all()
    )
    opportunities = list(
        (
            await session.scalars(
                select(Opportunity)
                .options(
                    selectinload(Opportunity.category),
                    selectinload(Opportunity.organization),
                    selectinload(Opportunity.eligibility_countries),
                )
                .where(
                    Opportunity.is_published.is_(True),
                    Opportunity.verification_status == "verified",
                )
            )
        ).all()
    )

    ranked = score_recommendations(
        opportunities,
        profile,
        saved_searches,
        limit=limit,
    )
    return RecommendationsOut(
        items=[
            RecommendationItemOut(
                opportunity=_to_summary(r.opportunity),
                score=r.score,
                eligibility_status=r.eligibility_status,
                reasons=r.reasons,
            )
            for r in ranked
        ],
        total=len(ranked),
        profile_complete=_profile_is_complete(profile),
    )


# ---------------------------------------------------------------------------
# 5. Application Tracker
# ---------------------------------------------------------------------------


@platform_router.get("/applications", response_model=list[ApplicationOut])
async def list_applications(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[ApplicationOut]:
    stmt = (
        select(UserTrackedOpportunity, Opportunity)
        .join(Opportunity, UserTrackedOpportunity.opportunity_id == Opportunity.id)
        .options(
            selectinload(Opportunity.category),
            selectinload(Opportunity.organization),
            selectinload(Opportunity.eligibility_countries),
        )
        .where(
            UserTrackedOpportunity.user_id == principal.user_id,
            UserTrackedOpportunity.is_active.is_(True),
        )
        .order_by(UserTrackedOpportunity.updated_at.desc())
    )
    rows = (await session.execute(stmt)).all()
    return [_application_to_out(tracked, opp) for tracked, opp in rows]


@platform_router.post(
    "/applications",
    response_model=ApplicationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_application(
    payload: ApplicationCreateIn,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApplicationOut:
    await ensure_user_exists(session, principal)
    opp = await _get_published_verified_opportunity(session, payload.opportunity_id)

    existing = await session.scalar(
        select(UserTrackedOpportunity).where(
            UserTrackedOpportunity.user_id == principal.user_id,
            UserTrackedOpportunity.opportunity_id == opp.id,
        )
    )
    if existing is None:
        tracked = UserTrackedOpportunity(
            user_id=principal.user_id,
            opportunity_id=opp.id,
            track_status=payload.track_status,
            personal_note=payload.personal_note,
            applied_at=payload.applied_at,
            personal_deadline_at=payload.personal_deadline_at,
            application_url=payload.application_url,
            is_active=True,
        )
        session.add(tracked)
        await session.flush()
        session.add(
            ApplicationStatusHistory(
                tracked_id=tracked.id,
                user_id=principal.user_id,
                from_status=None,
                to_status=payload.track_status,
                note=payload.personal_note,
            )
        )
    else:
        tracked = existing
        prev_status = tracked.track_status
        was_inactive = not tracked.is_active
        tracked.is_active = True
        tracked.track_status = payload.track_status
        if payload.personal_note is not None:
            tracked.personal_note = payload.personal_note
        if payload.applied_at is not None:
            tracked.applied_at = payload.applied_at
        if payload.personal_deadline_at is not None:
            tracked.personal_deadline_at = payload.personal_deadline_at
        if payload.application_url is not None:
            tracked.application_url = payload.application_url
        if prev_status != payload.track_status or was_inactive:
            session.add(
                ApplicationStatusHistory(
                    tracked_id=tracked.id,
                    user_id=principal.user_id,
                    from_status=prev_status,
                    to_status=payload.track_status,
                    note="Reactivated application tracker entry." if was_inactive else None,
                )
            )

    await session.commit()
    await session.refresh(tracked)
    return _application_to_out(tracked, opp)


@platform_router.patch("/applications/{tracked_id}", response_model=ApplicationOut)
async def update_application(
    tracked_id: str,
    payload: ApplicationPatchIn,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApplicationOut:
    tracked = await session.scalar(
        select(UserTrackedOpportunity).where(
            UserTrackedOpportunity.id == tracked_id,
            UserTrackedOpportunity.user_id == principal.user_id,
        )
    )
    if tracked is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tracked application not found.",
        )

    # Preserve personal edit ability even if an already-tracked opportunity is withdrawn/unpublished
    opp = await session.scalar(
        select(Opportunity)
        .options(
            selectinload(Opportunity.category),
            selectinload(Opportunity.organization),
            selectinload(Opportunity.eligibility_countries),
        )
        .where(Opportunity.id == tracked.opportunity_id)
    )
    if opp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tracked opportunity record not found.",
        )

    if payload.track_status is not None and payload.track_status != tracked.track_status:
        prev_status = tracked.track_status
        tracked.track_status = payload.track_status
        session.add(
            ApplicationStatusHistory(
                tracked_id=tracked.id,
                user_id=principal.user_id,
                from_status=prev_status,
                to_status=payload.track_status,
                note=payload.status_note,
            )
        )

    fields_set = payload.model_fields_set
    if "personal_note" in fields_set:
        tracked.personal_note = payload.personal_note
    if "applied_at" in fields_set:
        tracked.applied_at = payload.applied_at
    if "personal_deadline_at" in fields_set:
        tracked.personal_deadline_at = payload.personal_deadline_at
    if "application_url" in fields_set:
        tracked.application_url = payload.application_url

    await session.commit()
    await session.refresh(tracked)
    return _application_to_out(tracked, opp)


@platform_router.delete("/applications/{tracked_id}", response_model=DeleteStatusOut)
async def delete_application(
    tracked_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> DeleteStatusOut:
    tracked = await session.scalar(
        select(UserTrackedOpportunity).where(
            UserTrackedOpportunity.id == tracked_id,
            UserTrackedOpportunity.user_id == principal.user_id,
        )
    )
    if tracked is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tracked application not found.",
        )

    # Soft-remove preserves ApplicationStatusHistory for auditability.
    tracked.is_active = False
    await session.commit()
    return DeleteStatusOut(removed=True, id=tracked_id)


@platform_router.get(
    "/applications/{tracked_id}/history",
    response_model=list[ApplicationStatusHistoryOut],
)
async def get_application_history(
    tracked_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[ApplicationStatusHistoryOut]:
    tracked = await session.scalar(
        select(UserTrackedOpportunity).where(
            UserTrackedOpportunity.id == tracked_id,
            UserTrackedOpportunity.user_id == principal.user_id,
        )
    )
    if tracked is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tracked application not found.",
        )

    rows = (
        await session.scalars(
            select(ApplicationStatusHistory)
            .where(
                ApplicationStatusHistory.tracked_id == tracked.id,
                ApplicationStatusHistory.user_id == principal.user_id,
            )
            .order_by(ApplicationStatusHistory.created_at.asc())
        )
    ).all()
    return [ApplicationStatusHistoryOut.model_validate(r) for r in rows]


# ---------------------------------------------------------------------------
# 6. Notifications & Preferences
# ---------------------------------------------------------------------------


@platform_router.get("/notifications", response_model=NotificationListOut)
async def list_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10_000),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> NotificationListOut:
    base_filters = [Notification.user_id == principal.user_id]
    if unread_only:
        base_filters.append(Notification.is_read.is_(False))

    total = int(
        (await session.scalar(select(func.count(Notification.id)).where(*base_filters))) or 0
    )
    unread_count = int(
        (
            await session.scalar(
                select(func.count(Notification.id)).where(
                    Notification.user_id == principal.user_id,
                    Notification.is_read.is_(False),
                )
            )
        )
        or 0
    )
    rows = (
        await session.scalars(
            select(Notification)
            .where(*base_filters)
            .order_by(Notification.created_at.desc(), Notification.id.asc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return NotificationListOut(
        items=[NotificationOut.model_validate(r) for r in rows],
        total=total,
        unread_count=unread_count,
    )


@platform_router.post("/notifications/{notification_id}/read", response_model=NotificationOut)
async def mark_notification_read(
    notification_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> NotificationOut:
    notification = await session.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == principal.user_id,
        )
    )
    if notification is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )

    notification.is_read = True
    await session.commit()
    await session.refresh(notification)
    return NotificationOut.model_validate(notification)


@platform_router.get("/notification-preferences", response_model=NotificationPreferenceOut)
async def get_notification_preferences(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> NotificationPreferenceOut:
    prefs = await session.get(NotificationPreference, principal.user_id)
    if prefs is None:
        return NotificationPreferenceOut(user_id=principal.user_id)
    return NotificationPreferenceOut(
        user_id=prefs.user_id,
        in_app_enabled=prefs.in_app_enabled,
        saved_search_alerts=prefs.saved_search_alerts,
        deadline_reminders=prefs.deadline_reminders,
        reminder_days_before=prefs.reminder_days_before,
        updated_at=prefs.updated_at,
    )


@platform_router.put("/notification-preferences", response_model=NotificationPreferenceOut)
async def upsert_notification_preferences(
    payload: NotificationPreferenceIn,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> NotificationPreferenceOut:
    await ensure_user_exists(session, principal)
    prefs = await session.get(NotificationPreference, principal.user_id)
    if prefs is None:
        prefs = NotificationPreference(
            user_id=principal.user_id,
            in_app_enabled=payload.in_app_enabled,
            saved_search_alerts=payload.saved_search_alerts,
            deadline_reminders=payload.deadline_reminders,
            reminder_days_before=payload.reminder_days_before,
        )
        session.add(prefs)
    else:
        prefs.in_app_enabled = payload.in_app_enabled
        prefs.saved_search_alerts = payload.saved_search_alerts
        prefs.deadline_reminders = payload.deadline_reminders
        prefs.reminder_days_before = payload.reminder_days_before

    await session.commit()
    await session.refresh(prefs)
    return NotificationPreferenceOut(
        user_id=prefs.user_id,
        in_app_enabled=prefs.in_app_enabled,
        saved_search_alerts=prefs.saved_search_alerts,
        deadline_reminders=prefs.deadline_reminders,
        reminder_days_before=prefs.reminder_days_before,
        updated_at=prefs.updated_at,
    )


# ---------------------------------------------------------------------------
# 7. Calendar
# ---------------------------------------------------------------------------


@platform_router.get("/calendar", response_model=CalendarOut)
async def get_my_calendar(
    month: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    from_date: datetime | None = Query(default=None),
    to_date: datetime | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CalendarOut:
    range_start: datetime | None = _as_utc(from_date) if from_date else None
    range_end: datetime | None = _as_utc(to_date) if to_date else None

    if month:
        year_str, month_str = month.split("-")
        year, mon = int(year_str), int(month_str)
        last_day = py_calendar.monthrange(year, mon)[1]
        month_start = datetime(year, mon, 1, 0, 0, 0, tzinfo=UTC)
        month_end = datetime(year, mon, last_day, 23, 59, 59, 999999, tzinfo=UTC)
        range_start = month_start if range_start is None else max(range_start, month_start)
        range_end = month_end if range_end is None else min(range_end, month_end)

    def _in_range(dt: datetime) -> bool:
        dt_utc = _as_utc(dt)
        if range_start is not None and dt_utc < range_start:
            return False
        return not (range_end is not None and dt_utc > range_end)

    events: list[CalendarEventOut] = []

    # 1. Organizer dates & personal deadlines from user's active tracked published verified opps
    tracked_stmt = (
        select(UserTrackedOpportunity, Opportunity)
        .join(Opportunity, UserTrackedOpportunity.opportunity_id == Opportunity.id)
        .options(selectinload(Opportunity.category))
        .where(
            UserTrackedOpportunity.user_id == principal.user_id,
            UserTrackedOpportunity.is_active.is_(True),
            Opportunity.is_published.is_(True),
            Opportunity.verification_status == "verified",
        )
    )
    tracked_rows = (await session.execute(tracked_stmt)).all()

    for tracked, opp in tracked_rows:
        cat_slug = opp.category.slug if opp.category else None

        # NEVER invent events from NULL dates.
        if opp.deadline_at is not None and _in_range(opp.deadline_at):
            events.append(
                CalendarEventOut(
                    id=f"org-deadline-{opp.id}",
                    title=f"Deadline: {opp.title}",
                    event_at=opp.deadline_at,
                    event_type="deadline",
                    event_source="organizer",
                    timezone_hint=opp.timezone_hint or "UTC",
                    opportunity_id=opp.id,
                    opportunity_slug=opp.canonical_slug,
                    category_slug=cat_slug,
                    lifecycle_status=opp.lifecycle_status,
                )
            )
        if opp.starts_at is not None and _in_range(opp.starts_at):
            events.append(
                CalendarEventOut(
                    id=f"org-start-{opp.id}",
                    title=f"Starts: {opp.title}",
                    event_at=opp.starts_at,
                    event_type="starts_at",
                    event_source="organizer",
                    timezone_hint=opp.timezone_hint or "UTC",
                    opportunity_id=opp.id,
                    opportunity_slug=opp.canonical_slug,
                    category_slug=cat_slug,
                    lifecycle_status=opp.lifecycle_status,
                )
            )
        if opp.ends_at is not None and _in_range(opp.ends_at):
            events.append(
                CalendarEventOut(
                    id=f"org-end-{opp.id}",
                    title=f"Ends: {opp.title}",
                    event_at=opp.ends_at,
                    event_type="ends_at",
                    event_source="organizer",
                    timezone_hint=opp.timezone_hint or "UTC",
                    opportunity_id=opp.id,
                    opportunity_slug=opp.canonical_slug,
                    category_slug=cat_slug,
                    lifecycle_status=opp.lifecycle_status,
                )
            )
        if tracked.personal_deadline_at is not None and _in_range(tracked.personal_deadline_at):
            events.append(
                CalendarEventOut(
                    id=f"personal-deadline-{tracked.id}",
                    title=f"Personal deadline: {opp.title}",
                    event_at=tracked.personal_deadline_at,
                    event_type="personal_deadline",
                    event_source="personal",
                    timezone_hint=opp.timezone_hint or "UTC",
                    opportunity_id=opp.id,
                    opportunity_slug=opp.canonical_slug,
                    category_slug=cat_slug,
                    lifecycle_status=opp.lifecycle_status,
                )
            )

    # 2. User personal reminders
    reminders = (
        await session.scalars(
            select(ReminderSchedule).where(
                ReminderSchedule.user_id == principal.user_id,
                ReminderSchedule.status == "scheduled",
            )
        )
    ).all()
    for reminder in reminders:
        if reminder.remind_at is not None and _in_range(reminder.remind_at):
            events.append(
                CalendarEventOut(
                    id=f"reminder-{reminder.id}",
                    title=reminder.title,
                    event_at=reminder.remind_at,
                    event_type="reminder",
                    event_source="personal",
                    timezone_hint=reminder.timezone_hint or "UTC",
                    opportunity_id=reminder.opportunity_id,
                )
            )

    events.sort(key=lambda e: _as_utc(e.event_at))
    return CalendarOut(items=events, total=len(events))


# ---------------------------------------------------------------------------
# 8. User-owned Reminder Schedules CRUD
# ---------------------------------------------------------------------------


@platform_router.get("/reminders", response_model=list[ReminderOut])
async def list_reminders(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[ReminderOut]:
    rows = (
        await session.scalars(
            select(ReminderSchedule)
            .where(ReminderSchedule.user_id == principal.user_id)
            .order_by(ReminderSchedule.remind_at.asc())
        )
    ).all()
    return [ReminderOut.model_validate(r) for r in rows]


@platform_router.post(
    "/reminders",
    response_model=ReminderOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_reminder(
    payload: ReminderCreateIn,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ReminderOut:
    await ensure_user_exists(session, principal)
    if payload.opportunity_id is not None:
        await _get_published_verified_opportunity(session, payload.opportunity_id)

    rem = ReminderSchedule(
        user_id=principal.user_id,
        opportunity_id=payload.opportunity_id,
        title=payload.title.strip(),
        remind_at=_as_utc(payload.remind_at),
        timezone_hint=payload.timezone_hint,
        status="scheduled",
    )
    session.add(rem)
    await session.commit()
    await session.refresh(rem)
    return ReminderOut.model_validate(rem)


@platform_router.patch("/reminders/{reminder_id}", response_model=ReminderOut)
async def update_reminder(
    reminder_id: str,
    payload: ReminderPatchIn,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ReminderOut:
    rem = await session.scalar(
        select(ReminderSchedule).where(
            ReminderSchedule.id == reminder_id,
            ReminderSchedule.user_id == principal.user_id,
        )
    )
    if rem is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reminder not found.",
        )
    if payload.title is not None:
        rem.title = payload.title.strip()
    if payload.remind_at is not None:
        rem.remind_at = _as_utc(payload.remind_at)
    if payload.timezone_hint is not None:
        rem.timezone_hint = payload.timezone_hint
    if payload.status is not None:
        rem.status = payload.status
    await session.commit()
    await session.refresh(rem)
    return ReminderOut.model_validate(rem)


@platform_router.delete("/reminders/{reminder_id}", response_model=DeleteStatusOut)
async def delete_reminder(
    reminder_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> DeleteStatusOut:
    rem = await session.scalar(
        select(ReminderSchedule).where(
            ReminderSchedule.id == reminder_id,
            ReminderSchedule.user_id == principal.user_id,
        )
    )
    if rem is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reminder not found.",
        )
    rem.status = "cancelled"
    await session.commit()
    return DeleteStatusOut(removed=True, id=reminder_id)
