"""Bot message templates."""

from aiogram.types import User

from app.bot.services.chat_settings import ChatSettingsDTO


def welcome_text(user: User | None, bot_username: str) -> str:
    name = user.first_name if user else "друг"
    return (
        f"👋 Привет, <b>{name}</b>!\n\n"
        "Я <b>Community AI Moderator</b> — модерирую dev-чаты и делаю ежедневные дайджесты "
        "на базе <b>OpenRouter API</b>.\n\n"
        "<b>Что умею:</b>\n"
        "• 🛡 Модерация — токсичность, спам, скам\n"
        "• 📋 Дайджест — тренды, баги, ссылки за 24ч\n"
        "• ⚙️ Настройки — для каждой группы отдельно\n\n"
        f"Добавь меня в группу: <code>@{bot_username}</code>\n"
        "Или нажми кнопку ниже 👇"
    )


def add_bot_guide(bot_username: str) -> str:
    return (
        "➕ <b>Как добавить бота в группу</b>\n\n"
        "<b>Шаг 1.</b> Откройте ваш dev-чат в Telegram\n"
        "<b>Шаг 2.</b> Нажмите на название группы → <b>Добавить участника</b>\n"
        f"<b>Шаг 3.</b> Найдите <code>@{bot_username}</code> и добавьте\n\n"
        "<b>Шаг 4.</b> Сделайте бота <b>администратором</b> (рекомендуется):\n"
        "• Удаление сообщений — для авто-модерации\n"
        "• Чтение сообщений — обязательно\n\n"
        "<b>Шаг 5.</b> Отключите Privacy Mode в @BotFather:\n"
        "<code>/mybots → ваш бот → Bot Settings → Group Privacy → Turn off</code>\n"
        "Иначе бот не увидит обычные сообщения в группе.\n\n"
        "<b>Шаг 6.</b> В группе напишите <code>/settings</code> — настройте модерацию и дайджест.\n\n"
        f"🔗 Ссылка для добавления:\n"
        f"https://t.me/{bot_username}?startgroup=true"
    )


def help_text() -> str:
    return (
        "❓ <b>Справка</b>\n\n"
        "<b>Команды:</b>\n"
        "/start — главное меню\n"
        "/menu — открыть меню\n"
        "/add — инструкция по добавлению в группу\n"
        "/settings — настройки чата (только админы группы)\n"
        "/digest — запустить дайджест вручную\n"
        "/status — статус API и воркеров\n"
        "/help — эта справка\n\n"
        "<b>Кнопки внизу экрана:</b>\n"
        "📋 Меню · ⚙️ Настройки · ➕ Добавить бота · ❓ Помощь\n\n"
        "<b>Настройки чата</b> (для админов):\n"
        "• Модерация вкл/выкл\n"
        "• Авто-дайджест вкл/выкл\n"
        "• Алерты модераторам\n\n"
        "💡 Дайджест генерируется автоматически в 23:00 UTC."
    )


def settings_text(cfg: ChatSettingsDTO, is_admin: bool) -> str:
    if not is_admin:
        return (
            "⚙️ <b>Настройки чата</b>\n\n"
            "❌ Только <b>администраторы</b> группы могут менять настройки.\n\n"
            "Попросите админа написать /settings в группе."
        )

    on, off = "✅ Вкл", "❌ Выкл"
    title = cfg.chat_title or cfg.chat_id
    return (
        f"⚙️ <b>Настройки чата</b>\n"
        f"📌 <code>{title}</code>\n\n"
        f"🛡 Модерация: <b>{on if cfg.moderation_enabled else off}</b>\n"
        f"📋 Авто-дайджест: <b>{on if cfg.digest_enabled else off}</b>\n"
        f"🔔 Алерты: <b>{on if cfg.notify_moderators else off}</b>\n"
        f"🕐 Час дайджеста: <b>{cfg.digest_hour_utc}:00 UTC</b>\n\n"
        "Нажмите кнопку, чтобы переключить:"
    )


def status_text(api_ok: bool) -> str:
    api_status = "✅ Работает" if api_ok else "❌ Недоступен"
    return (
        "📊 <b>Статус системы</b>\n\n"
        f"🌐 API: {api_status}\n"
        "🤖 Бот: ✅ Работает\n"
        "📦 Модерация: OpenRouter API\n"
        "📋 Дайджест: OpenRouter API + Celery\n\n"
        "Проверка: /digest для ручного запуска."
    )