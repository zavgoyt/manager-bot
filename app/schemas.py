"""Pydantic schemas for API payloads and structured LLM outputs."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class IncomingMessage(BaseModel):
    """Webhook payload from ingestion layer (Telegram/Discord/Slack)."""

    message_id: str
    author_id: str
    author_username: str | None = None
    chat_id: str
    platform: Literal["telegram", "discord", "slack"] = "telegram"
    timestamp: datetime
    content: str
    reply_to_id: str | None = None


class ModerationResult(BaseModel):
    """Structured output for real-time moderation pipeline."""

    message_id: str
    flagged: bool
    flag_reason: Literal["none", "toxicity", "spam", "scam", "offtopic", "flood"] = "none"
    confidence_score: float = Field(ge=0.0, le=1.0)
    action_recommended: Literal["none", "delete", "warn_user", "flag_for_human", "hide"] = "none"
    is_technical_question: bool = False
    extracted_topic: str | None = None
    matched_example_id: int | None = None
    similarity_score: float | None = None


class ClusterMessage(BaseModel):
    author: str
    text: str
    timestamp: datetime | None = None


class MessageCluster(BaseModel):
    cluster_id: int
    messages: list[ClusterMessage]
    representative_topic: str | None = None


class SummarizationInput(BaseModel):
    """Input for MODE 2: SUMMARIZATION."""

    chat_id: str
    period_start: datetime
    period_end: datetime
    clusters: list[MessageCluster]


class DigestResponse(BaseModel):
    digest_id: UUID
    chat_id: str
    status: str
    content_md: str | None = None
    cluster_count: int = 0
    message_count: int = 0