"""Celery application with beat schedule for nightly digests."""

from celery import Celery
from celery.schedules import crontab

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "community_moderator",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "app.tasks.moderation_tasks",
        "app.tasks.digest_tasks",
        "app.tasks.admin_log_tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_default_retry_delay=30,
    task_max_retries=3,
)

# Nightly digest at 23:00 UTC; adjust per community timezone
celery_app.conf.beat_schedule = {
    "daily-digest-all-chats": {
        "task": "app.tasks.digest_tasks.generate_daily_digests",
        "schedule": crontab(hour=23, minute=0),
    },
    "seed-violation-embeddings-weekly": {
        "task": "app.tasks.moderation_tasks.seed_violation_embeddings",
        "schedule": crontab(hour=3, minute=0, day_of_week=1),
    },
}