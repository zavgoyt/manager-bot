"""Menu, settings, and navigation handlers."""

from __future__ import annotations

import logging

import httpx
from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus, ChatType, ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, ChatMemberUpdated, Message

from app.bot.keyboards import (
    main_menu_keyboard,
    persistent_reply_keyboard,
    settings_keyboard,
)
from app.bot.services.chat_settings import get_or_create, toggle_setting
from app.bot import texts
from app.config import get_settings
from app.db.session import SyncSessionContext
from app.tasks.admin_log_tasks import log_admin_event
from app.tasks.digest_tasks import generate_digest_for_chat

logger = logging.getLogger(__name__)
router = Router(name="menu")
settings = get_settings()

async def _bot_username(bot: Bot) -> str:
    me = await bot.get_me()
    return me.username or "CommunityAIModeratorBot"


async def _is_group_admin(bot: Bot, chat_id: int, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
    except Exception:
        return False


def _chat_type_str(chat_type: ChatType) -> str:
    return chat_type.value if hasattr(chat_type, "value") else str(chat_type)


async def _check_api_health() -> bool:
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{settings.api_base_url}/health")
            return resp.status_code == 200 and resp.json().get("status") == "ok"
    except Exception:
        return False


@router.my_chat_member()
async def on_bot_added_to_chat(event: ChatMemberUpdated, bot: Bot) -> None:
    """Welcome message when bot is added to a group."""
    new_status = event.new_chat_member.status
    if new_status not in (ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR):
        return

    chat = event.chat
    user = event.from_user
    chat_id = str(chat.id)

    with SyncSessionContext() as db:
        get_or_create(
            db,
            chat_id,
            chat_title=chat.title,
            chat_type=_chat_type_str(chat.type),
            user_id=str(user.id) if user else None,
        )

    log_admin_event.delay(
        "bot",
        "Бот добавлен в группу",
        {
            "chat_id": chat_id,
            "название": chat.title,
            "кто добавил": str(user.id) if user else None,
            "username": user.username if user else None,
        },
    )

    username = await _bot_username(bot)
    await bot.send_message(
        chat.id,
        f"✅ <b>Бот добавлен в чат!</b>\n\n"
        f"{texts.welcome_text(user, username)}\n\n"
        "Админы: нажмите /settings для настройки модерации и дайджеста.",
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_keyboard(),
    )


@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot) -> None:
    username = await _bot_username(bot)
    await message.answer(
        texts.welcome_text(message.from_user, username),
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_keyboard(),
    )
    await message.answer(
        "Быстрый доступ — кнопки внизу 👇",
        reply_markup=persistent_reply_keyboard(),
    )


@router.message(Command("menu"))
@router.message(F.text == "📋 Меню")
async def cmd_menu(message: Message) -> None:
    await message.answer(
        "📋 <b>Главное меню</b>\nВыберите действие:",
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_keyboard(),
    )


@router.message(Command("add"))
@router.message(F.text == "➕ Добавить бота")
async def cmd_add(message: Message, bot: Bot) -> None:
    username = await _bot_username(bot)
    await message.answer(
        texts.add_bot_guide(username),
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_keyboard(),
    )


@router.message(Command("help"))
@router.message(F.text == "❓ Помощь")
async def cmd_help(message: Message) -> None:
    await message.answer(texts.help_text(), parse_mode=ParseMode.HTML)


@router.message(Command("status"))
async def cmd_status(message: Message) -> None:
    api_ok = await _check_api_health()
    await message.answer(texts.status_text(api_ok), parse_mode=ParseMode.HTML)


@router.message(Command("settings"))
@router.message(F.text == "⚙️ Настройки")
async def cmd_settings(message: Message, bot: Bot) -> None:
    if not message.chat or not message.from_user:
        return

    chat_id = str(message.chat.id)
    is_group = message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP)
    is_admin = True
    if is_group:
        is_admin = await _is_group_admin(bot, message.chat.id, message.from_user.id)

    with SyncSessionContext() as db:
        cfg = get_or_create(
            db,
            chat_id,
            chat_title=message.chat.title,
            chat_type=_chat_type_str(message.chat.type),
            user_id=str(message.from_user.id),
        )

    text = texts.settings_text(cfg, is_admin)
    markup = settings_keyboard(
        cfg.moderation_enabled,
        cfg.digest_enabled,
        cfg.notify_moderators,
    ) if is_admin else main_menu_keyboard()

    if not is_group:
        text += (
            "\n\n💡 <i>Настройки применяются к группе, где установлен бот. "
            "Добавьте бота в чат и откройте /settings там.</i>"
        )

    await message.answer(text, parse_mode=ParseMode.HTML, reply_markup=markup)


@router.message(Command("digest"))
async def cmd_digest(message: Message) -> None:
    if not message.chat:
        return
    chat_id = str(message.chat.id)
    generate_digest_for_chat.delay(chat_id, deliver=True)
    log_admin_event.delay(
        "digest",
        "Дайджест запрошен (/digest)",
        {
            "chat_id": chat_id,
            "пользователь": str(message.from_user.id) if message.from_user else None,
        },
    )
    await message.answer(
        "⏳ Генерирую дайджест…\n"
        "Результат придёт в этот чат через 1–2 минуты.",
        parse_mode=ParseMode.HTML,
    )


@router.callback_query(F.data == "menu:main")
async def cb_menu_main(callback: CallbackQuery) -> None:
    await callback.message.edit_text(
        "📋 <b>Главное меню</b>\nВыберите действие:",
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("menu:"))
async def cb_menu_nav(callback: CallbackQuery, bot: Bot) -> None:
    action = callback.data.split(":", 1)[1]
    username = await _bot_username(bot)

    if action == "add":
        text = texts.add_bot_guide(username)
    elif action == "help":
        text = texts.help_text()
    elif action == "status":
        text = texts.status_text(await _check_api_health())
    elif action == "settings":
        if callback.message and callback.from_user:
            chat_id = str(callback.message.chat.id)
            is_group = callback.message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP)
            is_admin = True
            if is_group:
                is_admin = await _is_group_admin(
                    bot, callback.message.chat.id, callback.from_user.id
                )
            with SyncSessionContext() as db:
                cfg = get_or_create(db, chat_id, chat_type=_chat_type_str(callback.message.chat.type))
            text = texts.settings_text(cfg, is_admin)
            markup = settings_keyboard(
                cfg.moderation_enabled, cfg.digest_enabled, cfg.notify_moderators
            ) if is_admin else main_menu_keyboard()
            await callback.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
            await callback.answer()
            return
    elif action == "digest":
        if callback.message:
            chat_id = str(callback.message.chat.id)
            generate_digest_for_chat.delay(chat_id, deliver=True)
            text = (
                "⏳ Дайджест запущен.\n"
                "Результат придёт в этот чат через 1–2 минуты."
            )
        else:
            text = "❌ Не удалось определить чат."
    else:
        text = "Неизвестная команда."
        await callback.answer()
        return

    await callback.message.edit_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("set:toggle:"))
async def cb_toggle_setting(callback: CallbackQuery, bot: Bot) -> None:
    if not callback.message or not callback.from_user:
        await callback.answer("Ошибка", show_alert=True)
        return

    is_group = callback.message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP)
    if is_group:
        is_admin = await _is_group_admin(
            bot, callback.message.chat.id, callback.from_user.id
        )
        if not is_admin:
            await callback.answer("Только для админов группы", show_alert=True)
            return

    field_key = callback.data.split(":")[-1]
    field_map = {
        "moderation": "moderation_enabled",
        "digest": "digest_enabled",
        "notify": "notify_moderators",
    }
    field = field_map.get(field_key)
    if not field:
        await callback.answer("Неизвестная настройка", show_alert=True)
        return

    chat_id = str(callback.message.chat.id)
    try:
        with SyncSessionContext() as db:
            cfg = toggle_setting(db, chat_id, field)
    except ValueError:
        with SyncSessionContext() as db:
            cfg = get_or_create(
                db,
                chat_id,
                chat_title=callback.message.chat.title,
                chat_type=_chat_type_str(callback.message.chat.type),
            )
            cfg = toggle_setting(db, chat_id, field)

    log_admin_event.delay(
        "settings",
        "Настройка изменена",
        {
            "chat_id": chat_id,
            "поле": field,
            "модерация": cfg.moderation_enabled,
            "дайджест": cfg.digest_enabled,
            "алерты": cfg.notify_moderators,
            "пользователь": str(callback.from_user.id),
        },
    )

    await callback.message.edit_text(
        texts.settings_text(cfg, is_admin=True),
        parse_mode=ParseMode.HTML,
        reply_markup=settings_keyboard(
            cfg.moderation_enabled,
            cfg.digest_enabled,
            cfg.notify_moderators,
        ),
    )
    await callback.answer("Настройка обновлена ✅")