import asyncio

from opportunityos.db.session import get_session_factory
from opportunityos.modules.platform.notifications_service import (
    dispatch_due_reminders,
    dispatch_upcoming_deadline_notifications,
)
from opportunityos.workers.celery_app import celery_app


@celery_app.task(
    name="opportunityos.dispatch_notifications",
    bind=True,
    queue="default",
    acks_late=True,
    max_retries=3,
)
def dispatch_notifications_task(self) -> dict:
    """Periodic in-app reminder & upcoming-deadline dispatcher with bounded retries."""

    async def _run() -> dict:
        factory = get_session_factory()
        async with factory() as session:
            reminders_sent = await dispatch_due_reminders(session)
            deadlines_sent = await dispatch_upcoming_deadline_notifications(session)
            return {
                "reminders_delivered": reminders_sent,
                "deadline_alerts_delivered": deadlines_sent,
            }

    try:
        return asyncio.run(_run())
    except Exception as exc:
        if self.request.retries < self.max_retries:
            countdown = min(300, 30 * (2**self.request.retries))
            raise self.retry(exc=exc, countdown=countdown) from exc
        raise
