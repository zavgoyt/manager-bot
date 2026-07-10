"""Celery task for non-blocking admin chat logging."""

from __future__ import annotations

from typing import Any

from celery import shared_task

from app.services.admin_log import send_admin_log


@shared_task(
    name="app.tasks.admin_log_tasks.log_admin_event",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 2},
)
def log_admin_event(
    category: str,
    title: str,
    details: dict[str, Any] | None = None,
) -> None:
    send_admin_log(category, title, details)