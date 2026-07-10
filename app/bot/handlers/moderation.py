"""Message ingestion → moderation pipeline."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from aiogram import F, Router
from aiogram.types import Message

from app.bot.services.chat_settings import is_moderation_enabled
from app.db.session import SyncSessionContext
from app.schemas import IncomingMessage
from app.tasks.admin_log_tasks import log_admin_event
from app.tasks.moderation_tasks import process_message

logger = logging.getLogger(__name__)
router = Router(name="moderation")

MENU_COMMANDS = frozenset({
    "/start", "/menu", "/add", "/settings", "/digest", "/status", "/help",
})


@router.message(F.text)
async def on_text_message(message: Message) -> None:
    """Forward group messages to moderation (if enabled for chat)."""
    if not message.from_user or not message.text or not message.chat:
        return

    text = message.text.strip()

    if text.startswith("/") or text in {"📋 Меню", "⚙️ Настройки", "➕ Добавить бота", "❓ Помощь"}:
        return

    chat_id = str(message.chat.id)

    with SyncSessionContext() as db:
        if not is_moderation_enabled(db, chat_id):
            log_admin_event.delay(
                "moderation",
                "Сообщение пропущено (модерация выкл)",
                {"chat_id": chat_id, "текст": text[:500]},
            )
            return

    payload = IncomingMessage(
        message_id=str(message.message_id),
        author_id=str(message.from_user.id),
        author_username=message.from_user.username,
        chat_id=chat_id,
        platform="telegram",
        timestamp=message.date or datetime.now(timezone.utc),
        content=message.text,
        reply_to_id=(
            str(message.reply_to_message.message_id) if message.reply_to_message else None
        ),
    )

    loop = asyncio.get_event_loop()
    task = await loop.run_in_executor(
        None,
        lambda: process_message.delay(payload.model_dump(mode="json")),
    )

    logger.info("Moderation queued: msg=%s chat=%s task=%s", payload.message_id, chat_id, task.id)
    log_admin_event.delay(
        "moderation",
        "Сообщение в очередь модерации",
        {
            "chat_id": chat_id,
            "message_id": payload.message_id,
            "author": payload.author_username or payload.author_id,
            "task_id": task.id,
            "текст": payload.content,
        },
    )