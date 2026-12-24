from celery import Celery

from opportunityos.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "opportunityos",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend or None,
    include=[
        "opportunityos.workers.tasks.ingestion",
        "opportunityos.workers.tasks.notifications",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_ignore_result=True,
    task_default_queue="default",
    task_queues={
        "default": {},
        "ingest": {},
        "extract": {},
        "browser": {},
    },
    beat_schedule={
        "dispatch-due-sources-every-5m": {
            "task": "opportunityos.dispatch_due_sources",
            "schedule": 300.0,
        },
        "dispatch-in-app-notifications-every-15m": {
            "task": "opportunityos.dispatch_notifications",
            "schedule": 900.0,
        },
    },
)
