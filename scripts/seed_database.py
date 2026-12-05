"""Idempotent database seeder for TRUSTLAYER."""

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.database.init_db import init_database  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.schemas.conversation import ConversationCreateRequest, TranscriptTurnInput  # noqa: E402
from app.services.analysis_service import run_conversation_analysis  # noqa: E402
from app.services.ingestion_service import ingest_conversation  # noqa: E402


def seed(limit: int = 30) -> None:
    init_database()
    sample_path = ROOT_DIR / "data" / "sample_conversations.json"
    if not sample_path.exists():
        raise FileNotFoundError(f"Missing synthetic dataset: {sample_path}")

    records = json.loads(sample_path.read_text(encoding="utf-8"))[:limit]
    db = SessionLocal()
    created = 0
    deduped = 0
    try:
        for item in records:
            turns = [TranscriptTurnInput(**t) for t in item["transcript"]]
            req = ConversationCreateRequest(
                external_id=item["external_id"],
                idempotency_key=f"seed-{item['external_id']}",
                voice_agent_id=item["voice_agent_id"],
                language=item.get("language", "en"),
                transcript=turns,
                metadata={"synthetic": True, "scenario": item.get("scenario")},
                analyze_immediately=True,
            )
            conv, _job, is_dup = ingest_conversation(db=db, req=req, channel="batch")
            if is_dup:
                deduped += 1
            else:
                run_conversation_analysis(db=db, conversation_id=conv.id)
                created += 1
    finally:
        db.close()

    print(f"Seed complete: {created} analyzed, {deduped} deduplicated.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed TRUSTLAYER database with synthetic sample conversations.")
    parser.add_argument("--limit", type=int, default=40)
    args = parser.parse_args()
    seed(limit=args.limit)
