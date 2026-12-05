"""Conversation normalization, deduplication, and ingestion service (Invariants 1 & 7)."""

import hashlib
import json
import re
from typing import Any
from sqlalchemy.orm import Session

from app.core.exceptions import DuplicateSubmissionError, InvalidInputError
from app.models.models import Conversation, ProcessingJob, TranscriptSegment, User
from app.safety.prompt_injection import scan_for_prompt_injection
from app.schemas.conversation import ConversationCreateRequest, TranscriptTurnInput
from app.services.audit_service import record_audit_event

CUSTOMER_ALIASES = {"customer", "caller", "user", "client", "borrower", "member"}
AGENT_ALIASES = {"ai_agent", "ai", "agent", "bot", "assistant", "voice_agent", "rep", "advisor"}
SYSTEM_ALIASES = {"system", "ivr", "prompt"}


def normalize_speaker(raw_speaker: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]", "_", raw_speaker.strip().lower())
    if cleaned in CUSTOMER_ALIASES:
        return "customer"
    if cleaned in AGENT_ALIASES:
        return "ai_agent"
    if cleaned in SYSTEM_ALIASES:
        return "system"
    return "unknown"


def parse_transcript_turns(transcript: str | list[TranscriptTurnInput]) -> list[dict[str, Any]]:
    """Normalize string or structured transcript turns into canonical segment dicts."""
    turns: list[dict[str, Any]] = []

    if isinstance(transcript, list):
        for idx, t in enumerate(transcript):
            text = " ".join(t.text.split())
            if not text:
                continue
            inj = scan_for_prompt_injection(text)
            turns.append(
                {
                    "segment_index": idx,
                    "speaker": normalize_speaker(t.speaker),
                    "raw_speaker": t.speaker.strip(),
                    "text": t.text.strip(),
                    "normalized_text": text,
                    "start_time_sec": t.start_time_sec,
                    "end_time_sec": t.end_time_sec,
                    "injection_flagged": inj.detected,
                }
            )
    else:
        lines = [ln.strip() for ln in transcript.splitlines() if ln.strip()]
        for idx, line in enumerate(lines):
            raw_speaker = "customer" if idx % 2 == 0 else "ai_agent"
            text = line
            if ":" in line:
                prefix, rest = line.split(":", 1)
                if 1 <= len(prefix.strip()) <= 32 and rest.strip():
                    raw_speaker = prefix.strip()
                    text = rest.strip()
            normalized = " ".join(text.split())
            inj = scan_for_prompt_injection(normalized)
            turns.append(
                {
                    "segment_index": idx,
                    "speaker": normalize_speaker(raw_speaker),
                    "raw_speaker": raw_speaker,
                    "text": text,
                    "normalized_text": normalized,
                    "start_time_sec": None,
                    "end_time_sec": None,
                    "injection_flagged": inj.detected,
                }
            )

    if not turns:
        raise InvalidInputError("Transcript produced zero valid non-empty segments.")

    # Re-index sequentially starting at 0
    for idx, turn in enumerate(turns):
        turn["segment_index"] = idx
    return turns


def compute_content_hash(voice_agent_id: str, turns: list[dict[str, Any]]) -> str:
    payload = json.dumps(
        {
            "voice_agent_id": voice_agent_id,
            "turns": [(t["speaker"], t["normalized_text"]) for t in turns],
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def ingest_conversation(
    db: Session,
    req: ConversationCreateRequest,
    channel: str = "transcript",
    audio_filename: str | None = None,
    audio_duration_seconds: float | None = None,
    actor: User | None = None,
) -> tuple[Conversation, ProcessingJob, bool]:
    """Create Conversation, TranscriptSegments, and ProcessingJob idempotently.

    Returns (conversation, job, deduplicated).
    """
    # Check idempotency key first (Invariant 7)
    if req.idempotency_key:
        existing = (
            db.query(Conversation)
            .filter(Conversation.idempotency_key == req.idempotency_key)
            .first()
        )
        if existing:
            existing_job = (
                db.query(ProcessingJob)
                .filter(ProcessingJob.conversation_id == existing.id)
                .order_by(ProcessingJob.queued_at.desc())
                .first()
            )
            return existing, existing_job, True

    if req.external_id:
        existing_ext = (
            db.query(Conversation)
            .filter(Conversation.external_id == req.external_id)
            .first()
        )
        if existing_ext:
            if req.idempotency_key is None:
                raise DuplicateSubmissionError(
                    f"Conversation with external_id '{req.external_id}' already exists.",
                    details={"conversation_id": existing_ext.id},
                )
            existing_job = (
                db.query(ProcessingJob)
                .filter(ProcessingJob.conversation_id == existing_ext.id)
                .order_by(ProcessingJob.queued_at.desc())
                .first()
            )
            return existing_ext, existing_job, True

    turns = parse_transcript_turns(req.transcript)
    content_hash = compute_content_hash(req.voice_agent_id, turns)
    effective_idem_key = req.idempotency_key or f"auto-{content_hash[:24]}-{hashlib.sha256(str(req.external_id or '').encode()).hexdigest()[:8]}"

    # Avoid collision on auto idempotency key when same text is intentionally submitted without idempotency_key
    if req.idempotency_key is None:
        import uuid
        effective_idem_key = f"req-{uuid.uuid4()}"

    conv = Conversation(
        external_id=req.external_id,
        idempotency_key=req.idempotency_key,
        content_hash=content_hash,
        voice_agent_id=req.voice_agent_id,
        channel=channel,
        language=req.language,
        status="PENDING",
        safety_status=None,
        audio_filename=audio_filename,
        audio_duration_seconds=audio_duration_seconds,
        metadata_json=req.metadata or {},
    )
    db.add(conv)
    db.flush()

    for t in turns:
        db.add(
            TranscriptSegment(
                conversation_id=conv.id,
                segment_index=t["segment_index"],
                speaker=t["speaker"],
                raw_speaker=t["raw_speaker"],
                text=t["text"],
                normalized_text=t["normalized_text"],
                start_time_sec=t["start_time_sec"],
                end_time_sec=t["end_time_sec"],
                injection_flagged=t["injection_flagged"],
            )
        )

    job = ProcessingJob(
        conversation_id=conv.id,
        idempotency_key=effective_idem_key,
        status="QUEUED",
        attempts=0,
        max_attempts=3,
    )
    db.add(job)
    db.flush()

    record_audit_event(
        db=db,
        action="CONVERSATION_INGESTED",
        resource_type="conversation",
        resource_id=conv.id,
        details={
            "external_id": conv.external_id,
            "voice_agent_id": conv.voice_agent_id,
            "channel": channel,
            "segment_count": len(turns),
        },
        actor_id=actor.id if actor else None,
        actor_email=actor.email if actor else "system@trustlayer.local",
        actor_role=(actor.role.name if actor and actor.role else "system"),
    )
    db.commit()
    db.refresh(conv)
    db.refresh(job)
    return conv, job, False
