"""OpenRouter-powered digest generation."""

from __future__ import annotations

import json

from app.config import get_settings
from app.prompts.summarization import SUMMARIZATION_SYSTEM_PROMPT, SUMMARIZATION_USER_TEMPLATE
from app.schemas import SummarizationInput
from app.services.openrouter_client import openrouter_client

settings = get_settings()


class SummarizationService:
    """Generates Markdown digests from clustered messages via OpenRouter."""

    def generate_digest(self, payload: SummarizationInput) -> str:
        clusters_json = json.dumps(
            [c.model_dump(mode="json") for c in payload.clusters],
            ensure_ascii=False,
            indent=2,
        )
        user_prompt = SUMMARIZATION_USER_TEMPLATE.format(
            chat_id=payload.chat_id,
            period_start=payload.period_start.isoformat(),
            period_end=payload.period_end.isoformat(),
            cluster_count=len(payload.clusters),
            message_count=sum(len(c.messages) for c in payload.clusters),
            clusters_json=clusters_json,
        )
        return openrouter_client.generate_text(
            user_prompt,
            model_name=settings.openrouter_model,
            system_instruction=SUMMARIZATION_SYSTEM_PROMPT,
            temperature=0.3,
            max_tokens=4096,
        )