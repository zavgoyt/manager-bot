"""Application configuration loaded from environment variables."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration — all AI powered by OpenRouter API."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+asyncpg://moderator:moderator_secret@localhost:5432/community_moderator"
    database_url_sync: str = "postgresql://moderator:moderator_secret@localhost:5432/community_moderator"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"

    # OpenRouter API (OpenAI-compatible)
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "google/gemini-2.5-flash"
    openrouter_moderation_model: str = "google/gemini-2.5-flash"
    openrouter_clustering_model: str = "google/gemini-2.5-flash"
    openrouter_embedding_model: str = "openai/text-embedding-3-small"
    openrouter_site_url: str = "http://localhost:8000"
    openrouter_app_name: str = "Community AI Moderator"
    embedding_dimension: int = 768

    telegram_bot_token: str = ""
    telegram_moderator_chat_id: int = 0
    telegram_admin_log_enabled: bool = True

    moderation_similarity_threshold: float = 0.85
    clustering_merge_threshold: float = 0.90
    temporal_window_minutes: int = 30
    max_messages_per_cluster_batch: int = 80

    api_base_url: str = "http://localhost:8000"


@lru_cache
def get_settings() -> Settings:
    return Settings()