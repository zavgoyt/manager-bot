"""Unified OpenRouter API client — embeddings, chat, structured JSON."""

from __future__ import annotations

import json
import logging
from typing import TypeVar

import numpy as np
from openai import APIConnectionError, APIStatusError, OpenAI, RateLimitError
from pydantic import BaseModel
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

T = TypeVar("T", bound=BaseModel)

RETRYABLE = (RateLimitError, APIConnectionError, APIStatusError)

EMBEDDING_FALLBACKS = (
    "openai/text-embedding-3-small",
    "qwen/qwen3-embedding-8b",
)

CHAT_MODEL_FALLBACKS = (
    "google/gemini-2.5-flash",
    "google/gemini-flash-1.5-8b",
    "openai/gpt-4o-mini",
)


class OpenRouterClient:
    """
    Central gateway to OpenRouter (OpenAI-compatible API).

    Docs: https://openrouter.ai/docs/api/reference/overview
    """

    def __init__(self) -> None:
        if not settings.openrouter_api_key:
            logger.warning("OPENROUTER_API_KEY not set")
        headers = {
            "HTTP-Referer": settings.openrouter_site_url,
            "X-Title": settings.openrouter_app_name,
        }
        self._client = OpenAI(
            base_url=settings.openrouter_base_url,
            api_key=settings.openrouter_api_key,
            default_headers=headers,
        )

    def _embed_batch(self, batch: list[str], model_name: str) -> list[list[float]]:
        kwargs: dict = {
            "model": model_name,
            "input": batch,
        }
        if "text-embedding-3" in model_name:
            kwargs["dimensions"] = settings.embedding_dimension

        response = self._client.embeddings.create(**kwargs)
        return [list(item.embedding) for item in response.data]

    @retry(
        retry=retry_if_exception_type(RETRYABLE),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=2, min=2, max=60),
        reraise=True,
    )
    def embed(self, texts: list[str]) -> np.ndarray:
        """Batch-embed texts via OpenRouter /embeddings endpoint."""
        if not texts:
            return np.empty((0, settings.embedding_dimension), dtype=np.float32)

        models = [settings.openrouter_embedding_model, *EMBEDDING_FALLBACKS]
        seen: set[str] = set()
        models = [m for m in models if not (m in seen or seen.add(m))]

        last_error: Exception | None = None
        batch_size = 50
        all_vectors: list[list[float]] = []

        for model_name in models:
            try:
                all_vectors = []
                for i in range(0, len(texts), batch_size):
                    batch = texts[i : i + batch_size]
                    vectors = self._embed_batch(batch, model_name)
                    if len(vectors) != len(batch):
                        raise ValueError(f"Expected {len(batch)} embeddings, got {len(vectors)}")
                    all_vectors.extend(vectors)
                logger.info("Embeddings via OpenRouter model: %s", model_name)
                break
            except APIStatusError as exc:
                if exc.status_code == 404:
                    logger.warning("Embedding model %s not found: %s", model_name, exc)
                    last_error = exc
                    continue
                raise
        else:
            raise RuntimeError(
                f"No working embedding model on OpenRouter. Tried: {models}. "
                "Set OPENROUTER_EMBEDDING_MODEL=openai/text-embedding-3-small"
            ) from last_error

        matrix = np.array(all_vectors, dtype=np.float32)
        if matrix.shape[1] != settings.embedding_dimension:
            matrix = matrix[:, : settings.embedding_dimension]

        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1, norms)
        return (matrix / norms).astype(np.float32)

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0].tolist()

    @staticmethod
    def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
        return float(np.dot(a, b))

    def _chat_models(self, model_name: str | None) -> list[str]:
        primary = model_name or settings.openrouter_model
        seen: set[str] = set()
        return [m for m in (primary, *CHAT_MODEL_FALLBACKS) if not (m in seen or seen.add(m))]

    def _create_chat_completion(self, *, model: str, messages: list[dict], **kwargs):
        try:
            return self._client.chat.completions.create(
                model=model,
                messages=messages,
                **kwargs,
            )
        except APIStatusError as exc:
            if exc.status_code in (403, 404):
                raise
            raise

    @retry(
        retry=retry_if_exception_type(RETRYABLE),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=2, min=4, max=60),
        reraise=True,
    )
    def generate_text(
        self,
        prompt: str,
        *,
        model_name: str | None = None,
        system_instruction: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> str:
        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        last_error: Exception | None = None
        for model in self._chat_models(model_name):
            try:
                response = self._create_chat_completion(
                    model=model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                content = response.choices[0].message.content
                if not content:
                    raise ValueError("OpenRouter returned empty response")
                logger.info("Chat completion via OpenRouter model: %s", model)
                return content.strip()
            except APIStatusError as exc:
                if exc.status_code in (403, 404):
                    logger.warning("Chat model %s unavailable: %s", model, exc)
                    last_error = exc
                    continue
                raise

        raise RuntimeError(
            f"No working chat model on OpenRouter. Tried: {self._chat_models(model_name)}"
        ) from last_error

    @retry(
        retry=retry_if_exception_type(RETRYABLE),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=2, min=4, max=60),
        reraise=True,
    )
    def generate_json(
        self,
        prompt: str,
        schema: type[T],
        *,
        model_name: str | None = None,
        system_instruction: str | None = None,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> T:
        """Structured JSON via response_format=json_object + Pydantic schema."""
        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False, indent=2)
        system = (system_instruction or "") + (
            f"\n\nОтветь ТОЛЬКО валидным JSON по схеме:\n```json\n{schema_json}\n```"
        )

        messages = [
            {"role": "system", "content": system.strip()},
            {"role": "user", "content": prompt},
        ]

        last_error: Exception | None = None
        for model in self._chat_models(model_name):
            try:
                response = self._create_chat_completion(
                    model=model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format={"type": "json_object"},
                )
                raw = response.choices[0].message.content
                if not raw:
                    raise ValueError("OpenRouter returned empty JSON")
                logger.info("JSON completion via OpenRouter model: %s", model)
                return schema.model_validate(json.loads(raw))
            except APIStatusError as exc:
                if exc.status_code in (403, 404):
                    logger.warning("JSON chat model %s unavailable: %s", model, exc)
                    last_error = exc
                    continue
                raise

        raise RuntimeError(
            f"No working chat model on OpenRouter. Tried: {self._chat_models(model_name)}"
        ) from last_error


openrouter_client = OpenRouterClient()