from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True)
class LifecycleResult:
    status: str
    reason: str


def calculate_lifecycle_status(
    *,
    now: datetime | None = None,
    current_status: str = "unknown",
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    deadline_at: datetime | None = None,
    is_cancelled: bool = False,
    is_postponed: bool = False,
    is_withdrawn: bool = False,
    closing_soon_days: int = 7,
) -> LifecycleResult:
    """Deterministic UTC lifecycle calculation.

    HARD RULES:
      - Never infer a deadline when none is supplied.
      - Never assume a missing deadline means `open` — return `unknown`.
      - Distinguish registration closing from event completion.
    """
    if is_withdrawn or current_status == "withdrawn":
        return LifecycleResult(status="withdrawn", reason="explicit_withdrawal")
    if is_cancelled or current_status == "cancelled":
        return LifecycleResult(status="cancelled", reason="explicit_cancellation")
    if is_postponed:
        return LifecycleResult(status="postponed", reason="explicit_postponement")

    ts = (now or datetime.now(UTC)).astimezone(UTC)

    def _utc(dt: datetime | None) -> datetime | None:
        if dt is None:
            return None
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)

    start_utc = _utc(starts_at)
    end_utc = _utc(ends_at)
    deadline_utc = _utc(deadline_at)

    if end_utc is not None and end_utc < ts:
        return LifecycleResult(status="completed", reason="event_end_in_past")

    if deadline_utc is not None:
        if deadline_utc < ts:
            return LifecycleResult(status="closed", reason="deadline_passed")
        if deadline_utc <= ts + timedelta(days=closing_soon_days):
            return LifecycleResult(status="closing_soon", reason="deadline_within_closing_window")
        if start_utc is not None and start_utc > ts:
            return LifecycleResult(status="upcoming", reason="future_start_with_open_deadline")
        return LifecycleResult(status="open", reason="deadline_in_future")

    if start_utc is not None and start_utc > ts:
        return LifecycleResult(status="upcoming", reason="future_start_no_deadline")

    # Missing deadline & no future start -> NEVER assume `open`
    return LifecycleResult(status="unknown", reason="no_deadline_provided")
