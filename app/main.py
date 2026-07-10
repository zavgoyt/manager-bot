"""FastAPI application — webhooks, health checks, manual digest triggers."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

import structlog
from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Digest, Message
from app.db.session import get_async_session
from app.schemas import DigestResponse, IncomingMessage, ModerationResult, SummarizationInput
from app.services.clustering import RawMessage, cluster_messages
from app.services.moderation import ModerationService
from app.services.summarization import SummarizationService
from app.tasks.admin_log_tasks import log_admin_event
from app.tasks.digest_tasks import generate_digest_for_chat
from app.tasks.moderation_tasks import process_message

structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.add_log_level,
        structlog.processors.JSONRenderer(),
    ],
)
logger = structlog.get_logger()

app = FastAPI(
    title="Community AI Moderator",
    description="Real-time moderation + daily digest for dev communities",
    version="0.1.0",
)


@app.get("/health")
async def health() -> dict:
    """Liveness probe for Docker/K8s."""
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()}


# ─── MODE 1: MODERATION ──────────────────────────────────────────────────────


@app.post("/api/v1/moderate", response_model=ModerationResult)
async def moderate_message(
    payload: IncomingMessage,
    async_mode: bool = False,
    db: AsyncSession = Depends(get_async_session),
) -> ModerationResult:
    """
    Real-time moderation endpoint.

    - `async_mode=false` (default): synchronous processing, immediate result.
    - `async_mode=true`: enqueue Celery task, return task ID.
    """
    if async_mode:
        task = process_message.delay(payload.model_dump(mode="json"))
        log_admin_event.delay(
            "api",
            "POST /api/v1/moderate (async)",
            {"chat_id": payload.chat_id, "task_id": task.id},
        )
        return ModerationResult(
            message_id=payload.message_id,
            flagged=False,
            confidence_score=0.0,
            action_recommended="none",
        )

    # Sync path for low-latency webhook responses
    from app.db.session import get_sync_session

    with get_sync_session() as sync_db:
        service = ModerationService(sync_db)
        result = service.process(payload)
        sync_db.commit()
        log_admin_event.delay(
            "api",
            "POST /api/v1/moderate (sync)",
            {
                "chat_id": payload.chat_id,
                "flagged": result.flagged,
                "причина": result.flag_reason,
            },
        )
        return result


@app.post("/api/v1/moderate/async")
async def moderate_message_async(payload: IncomingMessage) -> dict:
    """Enqueue moderation to Celery worker."""
    task = process_message.delay(payload.model_dump(mode="json"))
    log_admin_event.delay(
        "api",
        "POST /api/v1/moderate/async",
        {"chat_id": payload.chat_id, "task_id": task.id},
    )
    return {"task_id": task.id, "status": "queued"}


# ─── MODE 2: SUMMARIZATION ───────────────────────────────────────────────────


@app.post("/api/v1/summarize", response_model=DigestResponse)
async def summarize_clusters(payload: SummarizationInput) -> DigestResponse:
    """
    Generate digest from pre-clustered messages (MODE 2).

    Accepts clusters JSON directly — useful for testing or external pipelines.
    """
    if not payload.clusters:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No clusters provided")

    try:
        summarizer = SummarizationService()
        content_md = summarizer.generate_digest(payload)
    except Exception as exc:
        logger.error("summarization_failed", error=str(exc))
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"LLM error: {exc}") from exc

    return DigestResponse(
        digest_id=UUID(int=0),
        chat_id=payload.chat_id,
        status="completed",
        content_md=content_md,
        cluster_count=len(payload.clusters),
        message_count=sum(len(c.messages) for c in payload.clusters),
    )


@app.post("/api/v1/digest/{chat_id}/trigger")
async def trigger_digest(chat_id: str, hours: int = 24) -> dict:
    """Manually trigger digest generation for a chat."""
    task = generate_digest_for_chat.delay(chat_id, hours)
    log_admin_event.delay(
        "api",
        "POST /api/v1/digest/trigger",
        {"chat_id": chat_id, "hours": hours, "task_id": task.id},
    )
    return {"task_id": task.id, "chat_id": chat_id, "status": "queued"}


@app.get("/api/v1/digest/{digest_id}", response_model=DigestResponse)
async def get_digest(
    digest_id: UUID,
    db: AsyncSession = Depends(get_async_session),
) -> DigestResponse:
    """Fetch a completed digest by ID."""
    digest = await db.get(Digest, digest_id)
    if not digest:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Digest not found")

    return DigestResponse(
        digest_id=digest.id,
        chat_id=digest.chat_id,
        status=digest.status,
        content_md=digest.content_md,
        cluster_count=digest.cluster_count,
        message_count=digest.message_count,
    )


@app.post("/api/v1/cluster/preview")
async def preview_clustering(
    chat_id: str,
    hours: int = 24,
    db: AsyncSession = Depends(get_async_session),
) -> dict:
    """Debug endpoint: cluster messages without calling LLM."""
    from datetime import timedelta

    period_end = datetime.now(timezone.utc)
    period_start = period_end - timedelta(hours=hours)

    result = await db.execute(
        select(Message)
        .where(
            Message.chat_id == chat_id,
            Message.created_at >= period_start,
            Message.is_deleted.is_(False),
            Message.is_flagged.is_(False),
        )
        .order_by(Message.created_at)
    )
    messages = result.scalars().all()

    raw = [
        RawMessage(
            db_id=str(m.id),
            author="user",
            text=m.content,
            timestamp=m.created_at,
            embedding=list(m.embedding) if m.embedding is not None else None,
        )
        for m in messages
    ]

    clusters = cluster_messages(raw)
    return {
        "chat_id": chat_id,
        "message_count": len(messages),
        "cluster_count": len(clusters),
        "clusters": [c.model_dump() for c in clusters],
    }


@app.post("/api/v1/admin/seed-violations")
async def seed_violations() -> dict:
    """One-time: encode violation examples with real embeddings."""
    from app.tasks.moderation_tasks import seed_violation_embeddings

    task = seed_violation_embeddings.delay()
    log_admin_event.delay("api", "POST /api/v1/admin/seed-violations", {"task_id": task.id})
    return {"task_id": task.id, "status": "queued"}