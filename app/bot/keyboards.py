"""Telegram inline keyboards and bot command menu."""

from aiogram.types import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

BOT_COMMANDS: list[BotCommand] = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="menu", description="Открыть меню"),
    BotCommand(command="add", description="Как добавить бота в группу"),
    BotCommand(command="settings", description="Настройки чата"),
    BotCommand(command="digest", description="Запустить дайджест"),
    BotCommand(command="status", description="Статус системы"),
    BotCommand(command="help", description="Справка"),
]


def main_menu_keyboard() -> InlineKeyboardMarkup:
    """Primary navigation menu for all users."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="➕ Добавить в группу", callback_data="menu:add"),
                InlineKeyboardButton(text="⚙️ Настройки", callback_data="menu:settings"),
            ],
            [
                InlineKeyboardButton(text="📋 Дайджест", callback_data="menu:digest"),
                InlineKeyboardButton(text="📊 Статус", callback_data="menu:status"),
            ],
            [
                InlineKeyboardButton(text="❓ Помощь", callback_data="menu:help"),
            ],
        ]
    )


def settings_keyboard(
    moderation: bool,
    digest: bool,
    notify: bool,
) -> InlineKeyboardMarkup:
    """Per-chat settings toggles (admin only)."""
    on, off = "✅", "❌"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Модерация: {on if moderation else off}",
                    callback_data="set:toggle:moderation",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"Авто-дайджест: {on if digest else off}",
                    callback_data="set:toggle:digest",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"Алерты модераторам: {on if notify else off}",
                    callback_data="set:toggle:notify",
                ),
            ],
            [
                InlineKeyboardButton(text="« Назад в меню", callback_data="menu:main"),
            ],
        ]
    )


def persistent_reply_keyboard() -> ReplyKeyboardMarkup:
    """Bottom keyboard — always visible in chat."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📋 Меню"), KeyboardButton(text="⚙️ Настройки")],
            [KeyboardButton(text="➕ Добавить бота"), KeyboardButton(text="❓ Помощь")],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )