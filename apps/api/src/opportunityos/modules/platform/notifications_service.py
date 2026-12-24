"""In-app notification & reminder dispatch services (Phase 5.1).

Strictly in-app only: never claims email, Telegram, or Web Push delivery.
All creators deduplicate on `(user_id, dedup_key)` and honor user preferences.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from opportunityos.db.models import (
    Notification,
    NotificationPreference,
    Opportunity,
    ReminderSchedule,
    SavedSearch,
    UserTrackedOpportunity,
)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


async def _get_prefs(session: AsyncSession, user_id: str) -> tuple[bool, bool, bool, int]:
    """Return (in_app_enabled, saved_search_alerts, deadline_reminders, reminder_days_before)."""
    prefs = await session.get(NotificationPreference, user_id)
    if prefs is None:
        return True, True, True, 3
    return (
        bool(prefs.in_app_enabled),
        bool(prefs.saved_search_alerts),
        bool(prefs.deadline_reminders),
        int(prefs.reminder_days_before),
    )


async def _insert_if_new(
    session: AsyncSession,
    *,
    user_id: str,
    notification_type: str,
    title: str,
    body: str,
    dedup_key: str,
    opportunity_id: str | None = None,
    scheduled_for: datetime | None = None,
) -> bool:
    existing = await session.scalar(
        select(Notification.id).where(
            Notification.user_id == user_id,
            Notification.dedup_key == dedup_key,
        )
    )
    if existing is not None:
        return False
    session.add(
        Notification(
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
    )
    return True


async def dispatch_due_reminders(
    session: AsyncSession,
    *,
    now: datetime | None = None,
) -> int:
    """Deliver due user ReminderSchedule items as in-app notifications."""
    ts = _as_utc(now or datetime.now(UTC))
    reminders = (
        await session.scalars(
            select(ReminderSchedule).where(
                ReminderSchedule.status == "scheduled",
                ReminderSchedule.remind_at <= ts,
            )
        )
    ).all()

    created = 0
    for rem in reminders:
        in_app_ok, _ss, _dl, _days = await _get_prefs(session, rem.user_id)
        if not in_app_ok:
            rem.status = "cancelled"
            continue
        inserted = await _insert_if_new(
            session,
            user_id=rem.user_id,
            opportunity_id=rem.opportunity_id,
            notification_type="application_reminder",
            title=f"Reminder: {rem.title}",
            body=f"Scheduled for {_as_utc(rem.remind_at).isoformat()} ({rem.timezone_hint or 'UTC'}).",
            dedup_key=f"reminder:{rem.id}",
            scheduled_for=rem.remind_at,
        )
        rem.status = "delivered"
        if inserted:
            created += 1

    await session.commit()
    return created


async def dispatch_upcoming_deadline_notifications(
    session: AsyncSession,
    *,
    now: datetime | None = None,
) -> int:
    """Notify users of upcoming deadlines on actively tracked opportunities."""
    ts = _as_utc(now or datetime.now(UTC))
    rows = (
        await session.execute(
            select(UserTrackedOpportunity, Opportunity)
            .join(Opportunity, UserTrackedOpportunity.opportunity_id == Opportunity.id)
            .where(
                UserTrackedOpportunity.is_active.is_(True),
                Opportunity.deadline_at.is_not(None),
                Opportunity.lifecycle_status.not_in(("withdrawn", "cancelled", "closed")),
            )
        )
    ).all()

    created = 0
    for tracked, opp in rows:
        if opp.deadline_at is None:
            continue
        in_app_ok, _ss, dl_ok, days_before = await _get_prefs(session, tracked.user_id)
        if not in_app_ok or not dl_ok:
            continue
        dl_utc = _as_utc(opp.deadline_at)
        if dl_utc < ts or dl_utc > ts + timedelta(days=days_before):
            continue
        key = f"deadline:{opp.id}:{dl_utc.date().isoformat()}:{days_before}"
        if await _insert_if_new(
            session,
            user_id=tracked.user_id,
            opportunity_id=opp.id,
            notification_type="deadline_upcoming",
            title=f"Upcoming deadline: {opp.title}",
            body=f"Closes on {dl_utc.strftime('%Y-%m-%d %H:%M UTC')}.",
            dedup_key=key,
        ):
            created += 1

    await session.commit()
    return created


def _matches_saved_search(opp: Opportunity, query: dict) -> bool:
    q = str(query.get("q") or "").strip().lower()
    if q:
        haystack = " ".join(filter(None, [opp.title, opp.summary, opp.description])).lower()
        if q not in haystack:
            return False
    cat = query.get("category")
    if cat and opp.category and opp.category.slug != str(cat).strip().lower():
        return False
    fmt = query.get("format")
    if fmt and opp.format != str(fmt).strip().lower():
        return False
    country = query.get("country")
    return not (country and opp.country_code != str(country).strip().upper())


async def notify_saved_search_matches(
    session: AsyncSession,
    opportunity_id: str,
) -> int:
    """Emit deduplicated in-app alerts for published verified opportunities matching saved searches."""
    opp = await session.scalar(
        select(Opportunity)
        .options(selectinload(Opportunity.category))
        .where(
            Opportunity.id == opportunity_id,
            Opportunity.is_published.is_(True),
            Opportunity.verification_status == "verified",
        )
    )
    if opp is None:
        return 0

    searches = (
        await session.scalars(select(SavedSearch).where(SavedSearch.notify_frequency != "off"))
    ).all()

    created = 0
    for ss in searches:
        in_app_ok, ss_ok, _dl, _days = await _get_prefs(session, ss.user_id)
        if not in_app_ok or not ss_ok:
            continue
        if not _matches_saved_search(opp, ss.filter_query or {}):
            continue
        if await _insert_if_new(
            session,
            user_id=ss.user_id,
            opportunity_id=opp.id,
            notification_type="saved_search_match",
            title=f"New match for '{ss.name}'",
            body=opp.title,
            dedup_key=f"saved_search:{ss.id}:{opp.id}",
        ):
            created += 1

    await session.commit()
    return created


async def notify_opportunity_change(
    session: AsyncSession,
    *,
    opportunity_id: str,
    notification_type: str,  # "deadline_changed" | "postponed_or_cancelled" | "opportunity_updated"
    dedup_suffix: str,
    title: str,
    body: str,
) -> int:
    """Notify users actively tracking an opportunity about a verified change or cancellation."""
    tracked_users = (
        await session.scalars(
            select(UserTrackedOpportunity.user_id).where(
                UserTrackedOpportunity.opportunity_id == opportunity_id,
                UserTrackedOpportunity.is_active.is_(True),
            )
        )
    ).all()

    created = 0
    for user_id in set(tracked_users):
        in_app_ok, _ss, _dl, _days = await _get_prefs(session, user_id)
        if not in_app_ok:
            continue
        if await _insert_if_new(
            session,
            user_id=user_id,
            opportunity_id=opportunity_id,
            notification_type=notification_type,
            title=title,
            body=body,
            dedup_key=f"opp_change:{opportunity_id}:{notification_type}:{dedup_suffix}",
        ):
            created += 1

    await session.commit()
    return created
