"""Validated audio upload and Whisper-compatible transcription ingestion endpoint."""

from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy.orm import Session

from app.core.security import ROLE_ADMIN, ROLE_ANALYST, ROLE_REVIEWER, require_roles
from app.database.session import get_db
from app.models.models import User
from app.schemas.conversation import AudioUploadResponse, ConversationCreateRequest, TranscriptTurnInput
from app.services.ingestion_service import ingest_conversation
from app.services.stt_service import SpeechToTextService
from app.workers.queue_manager import dispatch_analysis_job

router = APIRouter(prefix="/api/v1/conversations", tags=["Audio Ingestion"])


@router.post("/audio", response_model=AudioUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_audio_conversation(
    file: UploadFile = File(...),
    voice_agent_id: str = Form(...),
    language: str = Form("en"),
    external_id: str | None = Form(None),
    idempotency_key: str | None = Form(None),
    companion_transcript: str | None = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ROLE_ADMIN, ROLE_ANALYST, ROLE_REVIEWER)),
):
    """Upload a voice call recording, transcribe via STT interface, and execute safety analysis."""
    safe_filename = Path(file.filename or "audio.wav").name
    content = await file.read()

    stt = SpeechToTextService()
    transcription = stt.transcribe(
        filename=safe_filename,
        content=content,
        fallback_transcript=companion_transcript,
    )

    turns = [
        TranscriptTurnInput(
            speaker=s["speaker"],
            text=s["text"],
            start_time_sec=s.get("start_time_sec"),
            end_time_sec=s.get("end_time_sec"),
        )
        for s in transcription.segments
    ]
    req = ConversationCreateRequest(
        external_id=external_id,
        idempotency_key=idempotency_key,
        voice_agent_id=voice_agent_id,
        language=language,
        transcript=turns,
        metadata={"stt_provider": transcription.provider_used},
        analyze_immediately=True,
    )
    conv, job, deduplicated = ingest_conversation(
        db=db,
        req=req,
        channel="audio",
        audio_filename=safe_filename,
        audio_duration_seconds=transcription.duration_seconds,
        actor=current_user,
    )
    if not deduplicated:
        dispatch_analysis_job(db=db, conversation_id=conv.id, job=job)
        db.refresh(conv)

    return AudioUploadResponse(
        conversation_id=conv.id,
        job_id=job.id if job else "",
        status=conv.status,
        safety_status=conv.safety_status,
        deduplicated=deduplicated,
        message="Audio transcribed and analyzed." if not deduplicated else "Deduplicated audio submission.",
        audio_filename=safe_filename,
        transcribed_segments=len(turns),
        stt_provider=transcription.provider_used,
    )
