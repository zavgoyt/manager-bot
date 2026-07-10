"""Telegram bot routers."""

from app.bot.handlers.menu import router as menu_router
from app.bot.handlers.moderation import router as moderation_router

__all__ = ["menu_router", "moderation_router"]