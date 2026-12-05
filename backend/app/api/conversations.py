"""Conversation ingestion, listing, detail retrieval, and analysis trigger routes."""

from datetime import datetime
from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy import desc
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import ResourceNotFoundError
from app.core.security import ROLE_ADMIN, ROLE_ANALYST, ROLE_REVIEWER, ROLE_VIEWER, require_roles
from app.database.session import get_db
from app.models.models import Conversation, ProcessingJob, User, ViolationFinding
from app.schemas.conversation import (
    AgentExecutionOut,
    BatchConversationRequest,
    BatchSubmitResponse,
    ConversationCreateRequest,
    ConversationDetailOut,
    ConversationListResponse,
    ConversationSubmitResponse,
    ConversationSummaryOut,
    HumanReviewOut,
    SafetyDecisionOut,
    TranscriptSegmentOut,
    ViolationFindingOut,
)
from app.services.analysis_service import run_conversation_analysis
from app.services.ingestion_service import ingest_conversation
from app.workers.queue_manager import dispatch_analysis_job

router = APIRouter(prefix="/api/v1/conversations", tags=["Conversations"])


@router.post("", response_model=ConversationSubmitResponse, status_code=status.HTTP_201_CREATED)
def submit_conversation(
    payload: ConversationCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ROLE_ADMIN, ROLE_ANALYST, ROLE_REVIEWER)),
):
    """Ingest a single conversation transcript and run/enqueue safety analysis."""
    conv, job, deduplicated = ingest_conversation(
        db=db,
        req=payload,
        channel="transcript",
        actor=current_user,
    )
    if deduplicated:
        return ConversationSubmitResponse(
            conversation_id=conv.id,
            job_id=job.id if job else "",
            status=conv.status,
            safety_status=conv.safety_status,
            deduplicated=True,
            message="Duplicate submission detected via idempotency key; returning existing record.",
        )

    if payload.analyze_immediately:
        dispatch_analysis_job(db=db, conversation_id=conv.id, job=job)
        db.refresh(conv)

    return ConversationSubmitResponse(
        conversation_id=conv.id,
        job_id=job.id,
        status=conv.status,
        safety_status=conv.safety_status,
        deduplicated=False,
        message="Conversation ingested and processed.",
    )


@router.post("/batch", response_model=BatchSubmitResponse, status_code=status.HTTP_201_CREATED)
def submit_batch_conversations(
    payload: BatchConversationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ROLE_ADMIN, ROLE_ANALYST)),
):
    """Ingest multiple conversations in batch with per-item deduplication."""
    items: list[ConversationSubmitResponse] = []
    dedup_count = 0

    for item in payload.conversations:
        conv, job, deduplicated = ingest_conversation(
            db=db,
            req=item,
            channel="batch",
            actor=current_user,
        )
        if deduplicated:
            dedup_count += 1
            items.append(
                ConversationSubmitResponse(
                    conversation_id=conv.id,
                    job_id=job.id if job else "",
                    status=conv.status,
                    safety_status=conv.safety_status,
                    deduplicated=True,
                    message="Deduplicated existing conversation.",
                )
            )
            continue

        if item.analyze_immediately:
            dispatch_analysis_job(db=db, conversation_id=conv.id, job=job)
            db.refresh(conv)

        items.append(
            ConversationSubmitResponse(
                conversation_id=conv.id,
                job_id=job.id,
                status=conv.status,
                safety_status=conv.safety_status,
                deduplicated=False,
                message="Accepted.",
            )
        )

    return BatchSubmitResponse(
        accepted_count=len(items) - dedup_count,
        deduplicated_count=dedup_count,
        items=items,
    )


@router.post("/{conversation_id}/analyze", response_model=SafetyDecisionOut)
def analyze_conversation(
    conversation_id: str,
    force: bool = Query(default=False, description="Force re-evaluation of failed or existing analysis"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ROLE_ADMIN, ROLE_ANALYST, ROLE_REVIEWER)),
):
    """Trigger or retry safety analysis for an existing conversation."""
    decision = run_conversation_analysis(
        db=db,
        conversation_id=conversation_id,
        force_reanalyze=force,
        actor=current_user,
    )
    return SafetyDecisionOut(
        id=decision.id,
        final_status=decision.final_status,
        overall_risk_score=decision.overall_risk_score,
        max_severity=decision.max_severity,
        uncertainty_score=decision.uncertainty_score,
        violation_count=decision.violation_count,
        verified_violation_count=decision.verified_violation_count,
        inconclusive_count=decision.inconclusive_count,
        explanation=decision.explanation,
        invariant_checks=decision.invariant_checks,
        requires_human_review=decision.requires_human_review,
        review_status=decision.review_status,
        decided_at=decision.decided_at,
        processing_duration_ms=decision.processing_duration_ms,
    )


@router.get("", response_model=ConversationListResponse)
def list_conversations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    safety_status: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    category: str | None = Query(default=None),
    voice_agent_id: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(ROLE_ADMIN, ROLE_REVIEWER, ROLE_ANALYST, ROLE_VIEWER)),
):
    """List conversations with multi-attribute filters and pagination."""
    query = db.query(Conversation).options(joinedload(Conversation.safety_decision))

    if safety_status:
        query = query.filter(Conversation.safety_status == safety_status)
    if voice_agent_id:
        query = query.filter(Conversation.voice_agent_id.ilike(f"%{voice_agent_id}%"))
    if search:
        query = query.filter(
            (Conversation.id.ilike(f"%{search}%"))
            | (Conversation.external_id.ilike(f"%{search}%"))
            | (Conversation.voice_agent_id.ilike(f"%{search}%"))
        )
    if date_from:
        try:
            dt = datetime.fromisoformat(date_from)
            query = query.filter(Conversation.created_at >= dt)
        except ValueError:
            pass
    if date_to:
        try:
            dt = datetime.fromisoformat(date_to)
            query = query.filter(Conversation.created_at <= dt)
        except ValueError:
            pass

    all_rows = query.order_by(desc(Conversation.created_at)).all()

    # Apply severity and category filters over joined decisions/findings cleanly
    filtered = []
    for c in all_rows:
        dec = c.safety_decision
        if severity:
            if not dec or dec.max_severity != severity:
                continue
        if category:
            cats = {f.policy.category for f in c.findings if f.policy and f.verification_status != "REJECTED"}
            if category not in cats:
                continue
        filtered.append(c)

    total = len(filtered)
    start = (page - 1) * page_size
    page_items = filtered[start : start + page_size]

    summaries = [
        ConversationSummaryOut(
            id=c.id,
            external_id=c.external_id,
            voice_agent_id=c.voice_agent_id,
            channel=c.channel,
            language=c.language,
            status=c.status,
            safety_status=c.safety_status,
            violation_count=c.safety_decision.verified_violation_count if c.safety_decision else 0,
            max_severity=c.safety_decision.max_severity if c.safety_decision else "NONE",
            overall_risk_score=c.safety_decision.overall_risk_score if c.safety_decision else 0.0,
            review_status=c.safety_decision.review_status if c.safety_decision else "NOT_REQUIRED",
            processing_duration_ms=c.safety_decision.processing_duration_ms if c.safety_decision else 0.0,
            created_at=c.created_at,
            processed_at=c.processed_at,
        )
        for c in page_items
    ]
    return ConversationListResponse(items=summaries, total=total, page=page, page_size=page_size)


@router.get("/{conversation_id}", response_model=ConversationDetailOut)
def get_conversation_detail(
    conversation_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(ROLE_ADMIN, ROLE_REVIEWER, ROLE_ANALYST, ROLE_VIEWER)),
):
    """Retrieve complete conversation transcript, agent trace, findings, decision, and reviews."""
    c = (
        db.query(Conversation)
        .options(
            joinedload(Conversation.segments),
            joinedload(Conversation.agent_executions),
            joinedload(Conversation.findings).joinedload(ViolationFinding.policy),
            joinedload(Conversation.safety_decision),
            joinedload(Conversation.human_reviews),
        )
        .filter(Conversation.id == conversation_id)
        .first()
    )
    if not c:
        raise ResourceNotFoundError(f"Conversation '{conversation_id}' not found.")

    dec = c.safety_decision
    return ConversationDetailOut(
        id=c.id,
        external_id=c.external_id,
        idempotency_key=c.idempotency_key,
        voice_agent_id=c.voice_agent_id,
        channel=c.channel,
        language=c.language,
        status=c.status,
        safety_status=c.safety_status,
        audio_filename=c.audio_filename,
        audio_duration_seconds=c.audio_duration_seconds,
        metadata_json=c.metadata_json,
        created_at=c.created_at,
        processed_at=c.processed_at,
        segments=[
            TranscriptSegmentOut(
                id=s.id,
                segment_index=s.segment_index,
                speaker=s.speaker,
                raw_speaker=s.raw_speaker,
                text=s.text,
                start_time_sec=s.start_time_sec,
                end_time_sec=s.end_time_sec,
                injection_flagged=s.injection_flagged,
            )
            for s in sorted(c.segments, key=lambda x: x.segment_index)
        ],
        agent_executions=[
            AgentExecutionOut(
                id=a.id,
                agent_name=a.agent_name,
                agent_order=a.agent_order,
                status=a.status,
                output_payload=a.output_payload,
                error_message=a.error_message,
                retry_count=a.retry_count,
                duration_ms=a.duration_ms,
                started_at=a.started_at,
                completed_at=a.completed_at,
            )
            for a in sorted(c.agent_executions, key=lambda x: x.agent_order)
        ],
        findings=[
            ViolationFindingOut(
                id=f.id,
                policy_id=f.policy_id,
                policy_name=f.policy.name if f.policy else None,
                category=f.policy.category if f.policy else None,
                segment_index=f.segment_index,
                evidence_text=f.evidence_text,
                context_excerpt=f.context_excerpt,
                verification_status=f.verification_status,
                evidence_quality=f.evidence_quality,
                detection_confidence=f.detection_confidence,
                impact_score=f.impact_score,
                risk_score=f.risk_score,
                severity=f.severity,
                rationale=f.rationale,
                detector_source=f.detector_source,
            )
            for f in c.findings
        ],
        safety_decision=(
            SafetyDecisionOut(
                id=dec.id,
                final_status=dec.final_status,
                overall_risk_score=dec.overall_risk_score,
                max_severity=dec.max_severity,
                uncertainty_score=dec.uncertainty_score,
                violation_count=dec.violation_count,
                verified_violation_count=dec.verified_violation_count,
                inconclusive_count=dec.inconclusive_count,
                explanation=dec.explanation,
                invariant_checks=dec.invariant_checks,
                requires_human_review=dec.requires_human_review,
                review_status=dec.review_status,
                decided_at=dec.decided_at,
                processing_duration_ms=dec.processing_duration_ms,
            )
            if dec
            else None
        ),
        human_reviews=[
            HumanReviewOut(
                id=r.id,
                reviewer_id=r.reviewer_id,
                reviewer_email=r.reviewer.email if r.reviewer else None,
                action=r.action,
                resulting_status=r.resulting_status,
                reason=r.reason,
                comments=r.comments,
                original_ai_status=r.original_ai_status,
                created_at=r.created_at,
            )
            for r in sorted(c.human_reviews, key=lambda x: x.created_at)
        ],
    )
