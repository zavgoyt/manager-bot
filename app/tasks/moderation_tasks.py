"""Async Celery tasks for moderation side-effects."""

from __future__ import annotations

import logging

import httpx
from celery import shared_task

from app.config import get_settings
from app.db.session import get_sync_session
from app.schemas import IncomingMessage, ModerationResult
from app.services.moderation import ModerationService
from app.tasks.admin_log_tasks import log_admin_event

logger = logging.getLogger(__name__)
settings = get_settings()


@shared_task(
    bind=True,
    name="app.tasks.moderation_tasks.process_message",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def process_message(self, payload_dict: dict) -> dict:
    """
    Background moderation task — called from webhook or bot handler.

    Returns serialized ModerationResult for downstream actions (delete, alert).
    """
    payload = IncomingMessage(**payload_dict)

    log_admin_event.delay(
        "moderation",
        "Модерация: задача получена",
        {
            "chat_id": payload.chat_id,
            "message_id": payload.message_id,
            "author_id": payload.author_id,
            "author": payload.author_username or payload.author_id,
            "текст": payload.content,
        },
    )

    with get_sync_session() as db:
        try:
            service = ModerationService(db)
            result = service.process(payload)
            db.commit()

            title = "Модерация: нарушение" if result.flagged else "Модерация: ок"
            log_admin_event.delay(
                "moderation",
                title,
                {
                    "chat_id": payload.chat_id,
                    "message_id": payload.message_id,
                    "db_message_id": result.message_id,
                    "flagged": result.flagged,
                    "причина": result.flag_reason,
                    "уверенность": f"{result.confidence_score:.0%}",
                    "действие": result.action_recommended,
                    "тех. вопрос": result.is_technical_question,
                    "тема": result.extracted_topic,
                    "similarity": result.similarity_score,
                    "текст": payload.content,
                },
            )

            return result.model_dump()
        except Exception as exc:
            db.rollback()
            log_admin_event.delay(
                "error",
                "Модерация: ошибка",
                {
                    "chat_id": payload.chat_id,
                    "message_id": payload.message_id,
                    "ошибка": str(exc),
                },
            )
            logger.exception("Moderation failed for message %s", payload.message_id)
            raise self.retry(exc=exc) from exc


@shared_task(name="app.tasks.moderation_tasks.notify_moderators")
def notify_moderators(result_dict: dict, original_payload: dict) -> None:
    """Send Telegram alert to moderator channel when message is flagged."""
    if not settings.telegram_bot_token or not settings.telegram_moderator_chat_id:
        logger.warning("Moderator notification skipped — Telegram not configured")
        return

    result = ModerationResult(**result_dict)
    text = (
        f"🚨 *Модерация*\n"
        f"Причина: `{result.flag_reason}`\n"
        f"Уверенность: {result.confidence_score:.0%}\n"
        f"Действие: `{result.action_recommended}`\n"
        f"Автор: `{original_payload.get('author_id')}`\n"
        f"Чат: `{original_payload.get('chat_id')}`\n\n"
        f"```\n{original_payload.get('content', '')[:500]}\n```"
    )

    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    try:
        httpx.post(
            url,
            json={
                "chat_id": settings.telegram_moderator_chat_id,
                "text": text,
                "parse_mode": "Markdown",
            },
            timeout=10.0,
        ).raise_for_status()
    except httpx.HTTPError as exc:
        logger.error("Failed to notify moderators: %s", exc)


@shared_task(name="app.tasks.moderation_tasks.seed_violation_embeddings")
def seed_violation_embeddings() -> int:
    """Weekly job: refresh violation example embeddings."""
    log_admin_event.delay("system", "Обновление эмбеддингов нарушений: старт")
    with get_sync_session() as db:
        service = ModerationService(db)
        count = service.seed_violation_embeddings()
    log_admin_event.delay(
        "system",
        "Обновление эмбеддингов нарушений: готово",
        {"количество": count},
    )
    return count