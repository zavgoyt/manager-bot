"""Real-time moderation via OpenRouter API + pgvector similarity."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Message, ModerationLog, User, ViolationExample
from app.prompts.moderation import MODERATION_SYSTEM_PROMPT
from app.schemas import IncomingMessage, ModerationResult
from app.services.openrouter_client import openrouter_client

logger = logging.getLogger(__name__)
settings = get_settings()


class LLMModerationVerdict(BaseModel):
    """Schema for OpenRouter structured moderation output."""

    flagged: bool
    flag_reason: str = Field(description="none | toxicity | spam | scam | offtopic | flood")
    confidence_score: float = Field(ge=0.0, le=1.0)
    action_recommended: str = Field(description="none | delete | warn_user | flag_for_human | hide")
    is_technical_question: bool = False
    extracted_topic: str | None = None
    reasoning: str | None = None


class ModerationService:
    """
    Two-stage moderation via OpenRouter:
    1. Embeddings → cosine search against violation_examples (pgvector).
    2. LLM → structured JSON classification.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    def process(self, payload: IncomingMessage) -> ModerationResult:
        user = self._upsert_user(payload)
        embedding = openrouter_client.embed_one(payload.content)

        vector_match = self._find_violation_match(embedding)
        llm_verdict = self._classify_with_llm(payload.content, vector_match)
        result = self._merge_verdicts(llm_verdict, vector_match)

        message = self._persist_message(payload, user, embedding, result)
        self._write_moderation_log(message.id, result)
        result.message_id = str(message.id)
        return result

    def _classify_with_llm(
        self,
        content: str,
        vector_match: tuple[int, str, float] | None,
    ) -> LLMModerationVerdict:
        context = ""
        if vector_match:
            example_id, category, similarity = vector_match
            context = (
                f"\n\nКонтекст: векторный поиск нашёл похожий пример нарушения "
                f"(id={example_id}, category={category}, similarity={similarity:.2f})."
            )

        prompt = f"Проанализируй сообщение:\n\n```\n{content}\n```{context}"

        return openrouter_client.generate_json(
            prompt,
            LLMModerationVerdict,
            model_name=settings.openrouter_moderation_model,
            system_instruction=MODERATION_SYSTEM_PROMPT,
            temperature=0.1,
            max_tokens=512,
        )

    def _merge_verdicts(
        self,
        llm: LLMModerationVerdict,
        vector_match: tuple[int, str, float] | None,
    ) -> ModerationResult:
        valid_reasons = {"none", "toxicity", "spam", "scam", "offtopic", "flood"}
        valid_actions = {"none", "delete", "warn_user", "flag_for_human", "hide"}

        flag_reason = llm.flag_reason if llm.flag_reason in valid_reasons else "none"
        action = llm.action_recommended if llm.action_recommended in valid_actions else "none"
        flagged = llm.flagged
        confidence = llm.confidence_score
        matched_id: int | None = None
        similarity: float | None = None

        if vector_match:
            example_id, category, sim = vector_match
            matched_id = example_id
            similarity = sim
            if sim >= settings.moderation_similarity_threshold:
                flagged = True
                flag_reason = category if category in valid_reasons else flag_reason
                confidence = max(confidence, sim)
                if sim >= 0.92:
                    action = "delete"
                elif action == "none":
                    action = "flag_for_human"

        return ModerationResult(
            message_id="",
            flagged=flagged,
            flag_reason=flag_reason,  # type: ignore[arg-type]
            confidence_score=confidence,
            action_recommended=action,  # type: ignore[arg-type]
            is_technical_question=llm.is_technical_question,
            extracted_topic=llm.extracted_topic,
            matched_example_id=matched_id,
            similarity_score=similarity,
        )

    def _find_violation_match(self, embedding: list[float]) -> tuple[int, str, float] | None:
        # Literal vector in SQL — avoids SQLAlchemy parsing :embedding::vector as two params.
        embedding_literal = "[" + ",".join(str(float(v)) for v in embedding) + "]"
        row = self.db.execute(
            text(f"""
                SELECT example_id, category, similarity
                FROM find_similar_violations(
                    '{embedding_literal}'::vector,
                    :threshold,
                    1
                )
            """),
            {"threshold": settings.moderation_similarity_threshold},
        ).fetchone()
        if row:
            return int(row.example_id), str(row.category), float(row.similarity)
        return None

    def _upsert_user(self, payload: IncomingMessage) -> User:
        stmt = select(User).where(
            User.platform == payload.platform,
            User.external_id == payload.author_id,
        )
        user = self.db.execute(stmt).scalar_one_or_none()
        if user is None:
            user = User(
                platform=payload.platform,
                external_id=payload.author_id,
                username=payload.author_username,
            )
            self.db.add(user)
            self.db.flush()
        return user

    def _persist_message(
        self,
        payload: IncomingMessage,
        user: User,
        embedding: list[float],
        result: ModerationResult,
    ) -> Message:
        message = Message(
            platform=payload.platform,
            external_id=payload.message_id,
            chat_id=payload.chat_id,
            user_id=user.id,
            content=payload.content,
            embedding=embedding,
            is_flagged=result.flagged,
            flag_reason=result.flag_reason if result.flagged else "none",
            confidence_score=result.confidence_score,
            is_technical=result.is_technical_question,
            topic=result.extracted_topic,
            created_at=payload.timestamp,
            processed_at=datetime.now(timezone.utc),
        )
        self.db.add(message)
        self.db.flush()
        return message

    def _write_moderation_log(self, message_id, result: ModerationResult) -> None:
        log = ModerationLog(
            message_id=message_id,
            action=result.action_recommended,
            flag_reason=result.flag_reason,
            confidence_score=result.confidence_score,
            matched_example_id=result.matched_example_id,
            similarity_score=result.similarity_score,
        )
        self.db.add(log)

    def seed_violation_embeddings(self) -> int:
        examples = self.db.execute(
            select(ViolationExample).where(ViolationExample.is_active.is_(True))
        ).scalars().all()

        texts = [ex.content for ex in examples]
        vectors = openrouter_client.embed(texts)

        for ex, vec in zip(examples, vectors):
            ex.embedding = vec.tolist()

        self.db.commit()
        logger.info("Seeded %d violation embeddings via OpenRouter", len(examples))
        return len(examples)