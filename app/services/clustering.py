"""Message clustering via OpenRouter (LLM grouping + embedding merge)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
from pydantic import BaseModel

from app.config import get_settings
from app.prompts.clustering import CLUSTERING_SYSTEM_PROMPT
from app.schemas import ClusterMessage, MessageCluster
from app.services.openrouter_client import openrouter_client

logger = logging.getLogger(__name__)
settings = get_settings()


@dataclass
class RawMessage:
    db_id: str
    author: str
    text: str
    timestamp: datetime
    embedding: list[float] | None = None


class LLMCluster(BaseModel):
    cluster_id: int
    message_indices: list[int]
    topic: str
    is_noise: bool = False


class LLMClusteringResult(BaseModel):
    clusters: list[LLMCluster]


def cluster_messages(
    messages: list[RawMessage],
    window_minutes: int | None = None,
) -> list[MessageCluster]:
    if not messages:
        return []

    window_minutes = window_minutes or settings.temporal_window_minutes
    sorted_idx = sorted(range(len(messages)), key=lambda i: messages[i].timestamp.timestamp())
    messages_sorted = [messages[i] for i in sorted_idx]

    windows = _split_temporal_windows(messages_sorted, window_minutes)
    local_clusters: list[MessageCluster] = []
    cluster_counter = 0

    for window_msgs in windows:
        if not window_msgs:
            continue
        if len(window_msgs) == 1:
            local_clusters.append(_to_cluster(cluster_counter, window_msgs))
            cluster_counter += 1
            continue

        llm_clusters = _cluster_window_batched(window_msgs)
        for gc in llm_clusters:
            if gc.is_noise:
                continue
            cluster_msgs = [window_msgs[i] for i in gc.message_indices if 0 <= i < len(window_msgs)]
            if not cluster_msgs:
                continue
            mc = _to_cluster(cluster_counter, cluster_msgs)
            mc.representative_topic = gc.topic
            local_clusters.append(mc)
            cluster_counter += 1

    merged = _merge_similar_clusters(local_clusters)
    filtered = [
        c for c in merged
        if len(c.messages) > 1 or len(c.messages[0].text.strip()) >= 20
    ]
    for i, cluster in enumerate(filtered):
        cluster.cluster_id = i

    logger.info("OpenRouter clustered %d messages into %d topics", len(messages), len(filtered))
    return filtered


def _cluster_window_batched(messages: list[RawMessage]) -> list[LLMCluster]:
    max_batch = settings.max_messages_per_cluster_batch
    if len(messages) <= max_batch:
        return _cluster_window_with_llm(messages, offset=0)

    all_clusters: list[LLMCluster] = []
    for start in range(0, len(messages), max_batch):
        sub = messages[start : start + max_batch]
        all_clusters.extend(_cluster_window_with_llm(sub, offset=start))
    return all_clusters


def _cluster_window_with_llm(messages: list[RawMessage], offset: int = 0) -> list[LLMCluster]:
    payload = [{"index": i, "author": m.author, "text": m.text} for i, m in enumerate(messages)]
    prompt = (
        f"Сгруппируй {len(messages)} сообщений в логические темы.\n\n"
        f"```json\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n```"
    )

    try:
        result = openrouter_client.generate_json(
            prompt,
            LLMClusteringResult,
            model_name=settings.openrouter_clustering_model,
            system_instruction=CLUSTERING_SYSTEM_PROMPT,
            temperature=0.1,
        )
        return [
            LLMCluster(
                cluster_id=gc.cluster_id,
                message_indices=[i + offset for i in gc.message_indices],
                topic=gc.topic,
                is_noise=gc.is_noise,
            )
            for gc in result.clusters
        ]
    except Exception as exc:
        logger.warning("OpenRouter clustering failed, fallback: %s", exc)
        return [LLMCluster(cluster_id=0, message_indices=list(range(len(messages))), topic="общее")]


def _split_temporal_windows(messages: list[RawMessage], window_minutes: int) -> list[list[RawMessage]]:
    if not messages:
        return []
    windows: list[list[RawMessage]] = []
    window_start = messages[0].timestamp
    current: list[RawMessage] = []
    delta = timedelta(minutes=window_minutes)

    for msg in messages:
        if msg.timestamp - window_start > delta and current:
            windows.append(current)
            current = []
            window_start = msg.timestamp
        current.append(msg)
    if current:
        windows.append(current)
    return windows


def _to_cluster(cluster_id: int, msgs: list[RawMessage]) -> MessageCluster:
    return MessageCluster(
        cluster_id=cluster_id,
        messages=[
            ClusterMessage(author=m.author, text=m.text, timestamp=m.timestamp)
            for m in msgs
        ],
    )


def _merge_similar_clusters(clusters: list[MessageCluster]) -> list[MessageCluster]:
    if len(clusters) <= 1:
        return clusters

    texts = [" ".join(m.text for m in c.messages) for c in clusters]
    centroids = openrouter_client.embed(texts)
    merged_flags = [False] * len(clusters)
    result: list[MessageCluster] = []

    for i in range(len(clusters)):
        if merged_flags[i]:
            continue
        combined = list(clusters[i].messages)
        topic = clusters[i].representative_topic
        for j in range(i + 1, len(clusters)):
            if merged_flags[j]:
                continue
            if float(np.dot(centroids[i], centroids[j])) >= settings.clustering_merge_threshold:
                combined.extend(clusters[j].messages)
                merged_flags[j] = True
                if not topic and clusters[j].representative_topic:
                    topic = clusters[j].representative_topic
        result.append(MessageCluster(cluster_id=clusters[i].cluster_id, messages=combined, representative_topic=topic))
    return result