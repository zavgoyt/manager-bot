"""Log every bot update to the admin Telegram chat."""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, ChatMemberUpdated, Message, Update

from app.config import get_settings
from app.tasks.admin_log_tasks import log_admin_event

settings = get_settings()


def _user_label(user) -> str:
    if user is None:
        return "—"
    name = user.full_name or user.username or str(user.id)
    uname = f"@{user.username}" if user.username else ""
    return f"{name} ({user.id}{', ' + uname if uname else ''})"


def _chat_label(chat) -> str:
    if chat is None:
        return "—"
    title = chat.title or chat.username or chat.first_name or str(chat.id)
    return f"{title} [{chat.type}] ({chat.id})"


def _build_update_details(update: Update) -> tuple[str, str, dict[str, Any]] | None:
    if update.message:
        msg: Message = update.message
        if msg.from_user and msg.from_user.is_bot:
            return None
        if settings.telegram_moderator_chat_id and msg.chat.id == settings.telegram_moderator_chat_id:
            return None
        text = msg.text or msg.caption or f"[{msg.content_type}]"
        return (
            "message",
            "Входящее сообщение",
            {
                "Пользователь": _user_label(msg.from_user),
                "Чат": _chat_label(msg.chat),
                "Тип": msg.content_type,
                "Текст": text,
                "message_id": msg.message_id,
            },
        )

    if update.callback_query:
        cb: CallbackQuery = update.callback_query
        if cb.from_user and cb.from_user.is_bot:
            return None
        chat = cb.message.chat if cb.message else None
        return (
            "bot",
            "Нажата inline-кнопка",
            {
                "Пользователь": _user_label(cb.from_user),
                "Чат": _chat_label(chat),
                "callback_data": cb.data,
            },
        )

    if update.my_chat_member:
        ev: ChatMemberUpdated = update.my_chat_member
        old = ev.old_chat_member.status
        new = ev.new_chat_member.status
        return (
            "bot",
            "Изменение статуса бота в чате",
            {
                "Чат": _chat_label(ev.chat),
                "Кто изменил": _user_label(ev.from_user),
                "Было": old,
                "Стало": new,
            },
        )

    if update.chat_member:
        ev = update.chat_member
        return (
            "bot",
            "Изменение участника чата",
            {
                "Чат": _chat_label(ev.chat),
                "Участник": _user_label(ev.new_chat_member.user),
                "Было": ev.old_chat_member.status,
                "Стало": ev.new_chat_member.status,
            },
        )

    if update.edited_message:
        msg = update.edited_message
        return (
            "message",
            "Сообщение отредактировано",
            {
                "Пользователь": _user_label(msg.from_user),
                "Чат": _chat_label(msg.chat),
                "Текст": msg.text or msg.caption or "—",
            },
        )

    return (
        "bot",
        "Неизвестное обновление",
        {
            "update_id": update.update_id,
            "тип": ", ".join(update.model_dump(exclude_none=True).keys()),
        },
    )


class AdminLogMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[Update, dict[str, Any]], Awaitable[Any]],
        event: Update,
        data: dict[str, Any],
    ) -> Any:
        parsed = _build_update_details(event)
        if parsed is not None:
            category, title, details = parsed
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(
                None,
                lambda: log_admin_event.delay(category, title, details),
            )
        return await handler(event, data)