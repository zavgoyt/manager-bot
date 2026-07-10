"""Celery tasks for daily digest generation."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx
from celery import shared_task
from sqlalchemy import select

from app.config import get_settings
from app.db.models import ChatSettings, Digest, Message, User
from app.db.session import get_sync_session
from app.schemas import SummarizationInput
from app.services.clustering import RawMessage, cluster_messages
from app.services.summarization import SummarizationService
from app.tasks.admin_log_tasks import log_admin_event

logger = logging.getLogger(__name__)
settings = get_settings()

TELEGRAM_MESSAGE_LIMIT = 4096


def _split_telegram_text(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        split_at = remaining.rfind("\n\n", 0, limit)
        if split_at < limit // 2:
            split_at = remaining.rfind("\n", 0, limit)
        if split_at < limit // 2:
            split_at = limit
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()
    return chunks


def _send_telegram_message(chat_id: str, text: str) -> None:
    if not settings.telegram_bot_token:
        logger.warning("Digest delivery skipped — TELEGRAM_BOT_TOKEN not set")
        return

    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    for chunk in _split_telegram_text(text):
        try:
            httpx.post(
                url,
                json={
                    "chat_id": chat_id,
                    "text": chunk,
                    "disable_web_page_preview": True,
                },
                timeout=15.0,
            ).raise_for_status()
        except httpx.HTTPError as exc:
            logger.error("Failed to deliver digest chunk to chat %s: %s", chat_id, exc)
            raise


@shared_task(name="app.tasks.digest_tasks.deliver_digest_to_telegram")
def deliver_digest_to_telegram(digest_id: str, chat_id: str) -> None:
    """Post completed digest content to the Telegram chat."""
    log_admin_event.delay(
        "digest",
        "Дайджест: отправка в чат",
        {"chat_id": chat_id, "digest_id": digest_id},
    )
    with get_sync_session() as db:
        digest = db.get(Digest, UUID(digest_id))
        if not digest or not digest.content_md:
            logger.warning("Digest %s not found or empty — skip delivery", digest_id)
            log_admin_event.delay(
                "error",
                "Дайджест: не найден для отправки",
                {"chat_id": chat_id, "digest_id": digest_id},
            )
            return

        if digest.status == "failed":
            text = f"❌ Не удалось сгенерировать дайджест.\n\n{digest.error_message or 'Неизвестная ошибка'}"
        elif digest.message_count == 0:
            text = (
                "📋 <b>Дайджест за 24ч</b>\n\n"
                "За последние 24 часа в этом чате нет сохранённых сообщений.\n\n"
                "Проверьте:\n"
                "• Privacy Mode выключен в @BotFather\n"
                "• Бот видит сообщения в группе\n"
                "• Модерация включена в /settings"
            )
            url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
            httpx.post(
                url,
                json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
                timeout=15.0,
            ).raise_for_status()
            log_admin_event.delay(
                "digest",
                "Дайджест: доставлен (пустой)",
                {"chat_id": chat_id, "digest_id": digest_id},
            )
            return
        else:
            text = f"📋 Дайджест за 24ч ({digest.message_count} сообщ., {digest.cluster_count} тем)\n\n{digest.content_md}"

    _send_telegram_message(chat_id, text)
    log_admin_event.delay(
        "digest",
        "Дайджест: доставлен",
        {
            "chat_id": chat_id,
            "digest_id": digest_id,
            "сообщений": digest.message_count,
            "кластеров": digest.cluster_count,
        },
    )


@shared_task(
    bind=True,
    name="app.tasks.digest_tasks.generate_digest_for_chat",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 2},
)
def generate_digest_for_chat(
    self,
    chat_id: str,
    hours: int = 24,
    deliver: bool = True,
) -> dict:
    """
    Full digest pipeline for a single chat:
    1. Fetch messages from last N hours (non-flagged, non-deleted).
    2. Cluster via DBSCAN + temporal windows.
    3. Summarize via OpenRouter.
    4. Store digest in DB.
    """
    period_end = datetime.now(timezone.utc)
    period_start = period_end - timedelta(hours=hours)

    log_admin_event.delay(
        "digest",
        "Дайджест: старт",
        {
            "chat_id": chat_id,
            "hours": hours,
            "deliver": deliver,
            "task_id": self.request.id,
        },
    )

    with get_sync_session() as db:
        digest = Digest(
            chat_id=chat_id,
            period_start=period_start,
            period_end=period_end,
            status="processing",
        )
        db.add(digest)
        db.flush()

        try:
            rows = db.execute(
                select(Message, User)
                .outerjoin(User, Message.user_id == User.id)
                .where(
                    Message.chat_id == chat_id,
                    Message.created_at >= period_start,
                    Message.created_at <= period_end,
                    Message.is_deleted.is_(False),
                    Message.is_flagged.is_(False),
                )
                .order_by(Message.created_at)
            ).all()

            if not rows:
                digest.status = "completed"
                digest.content_md = "_Нет сообщений за указанный период._"
                digest.message_count = 0
                digest.cluster_count = 0
                digest.completed_at = datetime.now(timezone.utc)
                db.commit()
                if deliver:
                    deliver_digest_to_telegram.delay(str(digest.id), chat_id)
                log_admin_event.delay(
                    "digest",
                    "Дайджест: пусто (0 сообщений)",
                    {"chat_id": chat_id, "digest_id": str(digest.id)},
                )
                return {"digest_id": str(digest.id), "status": "completed", "messages": 0}

            raw_messages = [
                RawMessage(
                    db_id=str(msg.id),
                    author=user.username or user.display_name or "anonymous" if user else "anonymous",
                    text=msg.content,
                    timestamp=msg.created_at,
                    embedding=list(msg.embedding) if msg.embedding is not None else None,
                )
                for msg, user in rows
            ]

            clusters = cluster_messages(raw_messages)

            # Persist cluster IDs back to messages
            cluster_map: dict[str, int] = {}
            for cluster in clusters:
                for cm in cluster.messages:
                    for rm in raw_messages:
                        if rm.text == cm.text and rm.author == cm.author:
                            cluster_map[rm.db_id] = cluster.cluster_id

            for msg, _ in rows:
                if str(msg.id) in cluster_map:
                    msg.cluster_id = cluster_map[str(msg.id)]

            summarizer = SummarizationService()
            payload = SummarizationInput(
                chat_id=chat_id,
                period_start=period_start,
                period_end=period_end,
                clusters=clusters,
            )
            content_md = summarizer.generate_digest(payload)

            digest.cluster_count = len(clusters)
            digest.message_count = len(raw_messages)
            digest.content_md = content_md
            digest.status = "completed"
            digest.completed_at = datetime.now(timezone.utc)
            db.commit()

            logger.info(
                "Digest %s completed: %d clusters, %d messages",
                digest.id,
                len(clusters),
                len(raw_messages),
            )
            digest_id = str(digest.id)
            if deliver:
                deliver_digest_to_telegram.delay(digest_id, chat_id)
            log_admin_event.delay(
                "digest",
                "Дайджест: готов",
                {
                    "chat_id": chat_id,
                    "digest_id": digest_id,
                    "сообщений": len(raw_messages),
                    "кластеров": len(clusters),
                },
            )
            return {
                "digest_id": digest_id,
                "status": "completed",
                "cluster_count": len(clusters),
                "message_count": len(raw_messages),
            }

        except Exception as exc:
            digest.status = "failed"
            digest.error_message = str(exc)[:1000]
            db.commit()
            if deliver:
                deliver_digest_to_telegram.delay(str(digest.id), chat_id)
            log_admin_event.delay(
                "error",
                "Дайджест: ошибка",
                {
                    "chat_id": chat_id,
                    "digest_id": str(digest.id),
                    "ошибка": str(exc)[:500],
                },
            )
            logger.exception("Digest generation failed for chat %s", chat_id)
            raise self.retry(exc=exc) from exc


@shared_task(name="app.tasks.digest_tasks.generate_daily_digests")
def generate_daily_digests() -> list[str]:
    """CRON entry point: generate digests for all active chats."""
    with get_sync_session() as db:
        chat_ids = db.execute(
            select(Message.chat_id)
            .where(Message.created_at >= datetime.now(timezone.utc) - timedelta(hours=24))
            .distinct()
        ).scalars().all()

    task_ids = []
    with get_sync_session() as db:
        for chat_id in chat_ids:
            cfg = db.get(ChatSettings, chat_id)
            if cfg is not None and (not cfg.is_active or not cfg.digest_enabled):
                continue
            result = generate_digest_for_chat.delay(chat_id)
            task_ids.append(result.id)

    logger.info("Scheduled %d digest tasks", len(task_ids))
    log_admin_event.delay(
        "digest",
        "CRON: ночные дайджесты",
        {"запланировано": len(task_ids), "task_ids": task_ids[:10]},
    )
    return task_ids