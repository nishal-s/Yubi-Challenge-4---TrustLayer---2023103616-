"""Multi-agent analysis execution service with atomic DB persistence and invariant checks."""

import logging
from sqlalchemy.orm import Session

from app.agents.orchestrator import SafetyOrchestrator
from app.core.exceptions import ResourceNotFoundError
from app.database.base import utcnow
from app.models.models import (
    AgentExecution,
    Conversation,
    Policy,
    ProcessingJob,
    SafetyDecision,
    SystemMetric,
    User,
    ViolationFinding,
)
from app.safety.invariants import verify_pipeline_invariants
from app.schemas.agent import Agent5Output, NormalizedSegmentSchema
from app.services.audit_service import record_audit_event

logger = logging.getLogger(__name__)


def run_conversation_analysis(
    db: Session,
    conversation_id: str,
    orchestrator: SafetyOrchestrator | None = None,
    force_reanalyze: bool = False,
    actor: User | None = None,
) -> SafetyDecision:
    """Execute the 6-agent pipeline for a conversation and persist all traceable artifacts."""
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise ResourceNotFoundError(f"Conversation '{conversation_id}' not found.")

    # Idempotency guard (Invariant 7): do not overwrite completed decisions unless explicitly retrying failed/forced
    existing_decision = (
        db.query(SafetyDecision).filter(SafetyDecision.conversation_id == conv.id).first()
    )
    if existing_decision and not force_reanalyze and existing_decision.final_status != "PROCESSING_FAILED":
        return existing_decision

    job = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.conversation_id == conv.id)
        .order_by(ProcessingJob.queued_at.desc())
        .first()
    )
    if job:
        job.status = "RUNNING"
        job.attempts += 1
        job.started_at = utcnow()
    conv.status = "PROCESSING"
    db.commit()

    try:
        segments = [
            NormalizedSegmentSchema(
                segment_index=s.segment_index,
                speaker=s.speaker,
                raw_speaker=s.raw_speaker,
                text=s.text,
                normalized_text=s.normalized_text,
                start_time_sec=s.start_time_sec,
                end_time_sec=s.end_time_sec,
                injection_flagged=s.injection_flagged,
            )
            for s in sorted(conv.segments, key=lambda x: x.segment_index)
        ]

        policy_rows = db.query(Policy).all()
        policy_dicts = [
            {
                "policy_id": p.policy_id,
                "name": p.name,
                "category": p.category,
                "description": p.description,
                "severity": p.severity,
                "detection_criteria": p.detection_criteria,
                "verification_criteria": p.verification_criteria,
                "enabled": p.enabled,
                "version": p.version,
            }
            for p in policy_rows
        ]
        valid_policy_ids = {p["policy_id"] for p in policy_dicts}

        orch = orchestrator or SafetyOrchestrator()
        state = orch.execute(
            conversation_id=conv.id,
            voice_agent_id=conv.voice_agent_id,
            segments=segments,
            policies=policy_dicts,
        )

        # Clear previous transient executions/findings ONLY when recovering/reanalyzing
        if existing_decision:
            db.query(ViolationFinding).filter(ViolationFinding.conversation_id == conv.id).delete()
            db.query(AgentExecution).filter(AgentExecution.conversation_id == conv.id).delete()

        # Persist all AgentExecution rows
        for rec in state.get("execution_records", []):
            db.add(
                AgentExecution(
                    conversation_id=conv.id,
                    agent_name=rec.agent_name,
                    agent_order=rec.agent_order,
                    status=rec.status,
                    input_payload=rec.input_payload,
                    output_payload=rec.output_payload,
                    error_message=rec.error_message,
                    retry_count=rec.retry_count,
                    duration_ms=rec.duration_ms,
                    started_at=rec.started_at,
                    completed_at=rec.completed_at,
                )
            )

        a4_res = state.get("agent4_res")
        a4_out = a4_res.output if a4_res and a4_res.output else None
        a5_res = state.get("agent5_res")
        a5_out: Agent5Output = (
            a5_res.output
            if a5_res and a5_res.output
            else Agent5Output(
                final_status="PROCESSING_FAILED",
                requires_human_review=True,
                review_status="PENDING",
                explanation="SafetyAdjudicationAgent failed to produce output.",
                invariant_checks={"INVARIANT_5_NO_SAFE_ON_AGENT_FAILURE": True},
            )
        )

        seg_id_by_idx = {s.segment_index: s.id for s in conv.segments}
        scored_findings = a4_out.scored_findings if a4_out else []
        for f in scored_findings:
            db.add(
                ViolationFinding(
                    conversation_id=conv.id,
                    policy_id=f.policy_id,
                    segment_id=seg_id_by_idx.get(f.segment_index) if f.segment_index is not None else None,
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
            )

        verified_count = sum(1 for f in scored_findings if f.verification_status == "VERIFIED")
        inconclusive_count = sum(1 for f in scored_findings if f.verification_status == "INCONCLUSIVE")
        total_dur_ms = state.get("total_duration_ms", 0.0)

        # Final independent invariant verification before commit
        inv_report = verify_pipeline_invariants(
            conversation_id=conv.id,
            final_status=a5_out.final_status,
            agent_statuses=state.get("agent_statuses", {}),
            findings=[f.model_dump() for f in scored_findings],
            valid_policy_ids=valid_policy_ids,
            has_audit_record=True,
        )
        final_status = a5_out.final_status if inv_report.passed else "PROCESSING_FAILED"
        explanation = (
            a5_out.explanation
            if inv_report.passed
            else f"{a5_out.explanation} | Invariant breach: {'; '.join(inv_report.violations)}"
        )

        now = utcnow()
        if existing_decision:
            # Preserve prior decision snapshot in audit log (Invariant 8 & 12) before updating recovery record
            record_audit_event(
                db=db,
                action="SAFETY_DECISION_REANALYZED",
                resource_type="safety_decision",
                resource_id=existing_decision.id,
                details={
                    "conversation_id": conv.id,
                    "previous_status": existing_decision.final_status,
                    "previous_risk_score": existing_decision.overall_risk_score,
                    "new_status": final_status,
                },
                actor_id=actor.id if actor else None,
                actor_email=actor.email if actor else "system@trustlayer.local",
                actor_role=(actor.role.name if actor and actor.role else "system"),
            )
            existing_decision.final_status = final_status
            existing_decision.overall_risk_score = a4_out.overall_risk_score if a4_out else 0.0
            existing_decision.max_severity = a4_out.max_severity if a4_out else "NONE"
            existing_decision.uncertainty_score = a4_out.uncertainty_score if a4_out else 1.0
            existing_decision.violation_count = len(scored_findings)
            existing_decision.verified_violation_count = verified_count
            existing_decision.inconclusive_count = inconclusive_count
            existing_decision.explanation = explanation
            existing_decision.invariant_checks = inv_report.checks
            existing_decision.requires_human_review = a5_out.requires_human_review or (final_status == "PROCESSING_FAILED")
            existing_decision.review_status = a5_out.review_status
            existing_decision.decided_at = now
            existing_decision.processing_duration_ms = total_dur_ms
            decision = existing_decision
        else:
            decision = SafetyDecision(
                conversation_id=conv.id,
                final_status=final_status,
                overall_risk_score=a4_out.overall_risk_score if a4_out else 0.0,
                max_severity=a4_out.max_severity if a4_out else "NONE",
                uncertainty_score=a4_out.uncertainty_score if a4_out else 1.0,
                violation_count=len(scored_findings),
                verified_violation_count=verified_count,
                inconclusive_count=inconclusive_count,
                explanation=explanation,
                invariant_checks=inv_report.checks,
                requires_human_review=a5_out.requires_human_review or (final_status == "PROCESSING_FAILED"),
                review_status=a5_out.review_status,
                decided_at=now,
                processing_duration_ms=total_dur_ms,
            )
            db.add(decision)
            db.flush()

        conv.status = "FAILED" if final_status == "PROCESSING_FAILED" else "COMPLETED"
        conv.safety_status = final_status
        conv.processed_at = now

        if job:
            job.status = "FAILED" if final_status == "PROCESSING_FAILED" else "COMPLETED"
            job.completed_at = now
            if final_status == "PROCESSING_FAILED":
                job.last_error = explanation

        db.add(
            SystemMetric(
                metric_name="pipeline_latency_ms",
                metric_value=total_dur_ms,
                labels_json={"final_status": final_status, "voice_agent_id": conv.voice_agent_id},
            )
        )

        record_audit_event(
            db=db,
            action="SAFETY_DECISION_RECORDED",
            resource_type="safety_decision",
            resource_id=decision.id,
            details={
                "conversation_id": conv.id,
                "final_status": final_status,
                "overall_risk_score": decision.overall_risk_score,
                "verified_violations": verified_count,
                "inconclusive": inconclusive_count,
                "invariant_checks": inv_report.checks,
                "agent_statuses": state.get("agent_statuses", {}),
            },
            actor_id=actor.id if actor else None,
            actor_email=actor.email if actor else "system@trustlayer.local",
            actor_role=(actor.role.name if actor and actor.role else "system"),
        )
        db.commit()
        db.refresh(decision)
        return decision

    except Exception as exc:
        db.rollback()
        logger.exception("Unhandled analysis error for conversation %s: %s", conversation_id, exc)
        now = utcnow()
        conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if conv:
            conv.status = "FAILED"
            conv.safety_status = "PROCESSING_FAILED"
            conv.processed_at = now
            job = (
                db.query(ProcessingJob)
                .filter(ProcessingJob.conversation_id == conv.id)
                .order_by(ProcessingJob.queued_at.desc())
                .first()
            )
            if job:
                job.status = "FAILED"
                job.last_error = str(exc)
                job.completed_at = now

            dec = db.query(SafetyDecision).filter(SafetyDecision.conversation_id == conv.id).first()
            if not dec:
                dec = SafetyDecision(
                    conversation_id=conv.id,
                    final_status="PROCESSING_FAILED",
                    overall_risk_score=0.0,
                    max_severity="NONE",
                    uncertainty_score=1.0,
                    violation_count=0,
                    verified_violation_count=0,
                    inconclusive_count=0,
                    explanation=f"Pipeline failed safely without marking SAFE: {exc}",
                    invariant_checks={"INVARIANT_5_NO_SAFE_ON_AGENT_FAILURE": True},
                    requires_human_review=True,
                    review_status="PENDING",
                    decided_at=now,
                    processing_duration_ms=0.0,
                )
                db.add(dec)
                db.flush()

            record_audit_event(
                db=db,
                action="SAFETY_PROCESSING_FAILED",
                resource_type="conversation",
                resource_id=conv.id,
                details={"error": str(exc)},
            )
            db.commit()
            db.refresh(dec)
            return dec
        raise
