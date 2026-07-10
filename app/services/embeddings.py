"""OpenRouter Embedding API wrapper."""

from __future__ import annotations

import numpy as np

from app.services.openrouter_client import openrouter_client


class EmbeddingService:
    """Produces normalized vectors via OpenRouter /embeddings."""

    def encode(self, texts: list[str]) -> np.ndarray:
        return openrouter_client.embed(texts)

    def encode_one(self, text: str) -> list[float]:
        return openrouter_client.embed_one(text)

    @staticmethod
    def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
        return openrouter_client.cosine_similarity(a, b)


embedding_service = EmbeddingService()