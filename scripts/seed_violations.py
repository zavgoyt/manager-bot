"""Populate violation_examples with OpenRouter embeddings (or mock vectors for offline dev)."""

import argparse
import hashlib
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings
from app.db.session import SyncSessionContext
from app.services.moderation import ModerationService

settings = get_settings()


def _mock_embedding(text: str) -> list[float]:
    """Deterministic pseudo-embedding when OpenRouter API is unavailable."""
    seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    vec = rng.standard_normal(settings.embedding_dimension).astype(np.float32)
    vec /= np.linalg.norm(vec)
    return vec.tolist()


def seed_mock(db) -> int:
    """Seed with deterministic mock vectors (no API calls)."""
    from sqlalchemy import select
    from app.db.models import ViolationExample

    examples = db.execute(
        select(ViolationExample).where(ViolationExample.is_active.is_(True))
    ).scalars().all()

    for ex in examples:
        ex.embedding = _mock_embedding(ex.content)

    db.commit()
    return len(examples)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed violation example embeddings")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use offline mock vectors (when OpenRouter API unavailable)",
    )
    args = parser.parse_args()

    with SyncSessionContext() as db:
        if args.mock:
            count = seed_mock(db)
            print(f"Seeded {count} MOCK violation embeddings (offline mode)")
            return

        try:
            service = ModerationService(db)
            count = service.seed_violation_embeddings()
            print(f"Seeded {count} violation embeddings via OpenRouter API")
        except RuntimeError as exc:
            if "регион" in str(exc).lower() or "location" in str(exc).lower():
                print(f"ERROR: {exc}", file=sys.stderr)
                print(
                    "\nВарианты:\n"
                    "  1. Включите VPN и повторите без --mock\n"
                    "  2. Offline-режим: python scripts/seed_violations.py --mock\n",
                    file=sys.stderr,
                )
            raise


if __name__ == "__main__":
    main()