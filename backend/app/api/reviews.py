"""Human review center endpoints (append-only, preserves original AI decisions - Invariant 12)."""

from fastapi import APIRouter, Depends, status
from sqlalchemy import desc
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import ResourceNotFoundError
from app.core.security import ROLE_ADMIN, ROLE_ANALYST, ROLE_REVIEWER, ROLE_VIEWER, require_roles
from app.database.session import get_db
from app.models.models import Conversation, HumanReview, SafetyDecision, User, ViolationFinding
from app.schemas.dashboard import HumanReviewRequest, HumanReviewResponse
from app.services.audit_service import record_audit_event

router = APIRouter(prefix="/api/v1/reviews", tags=["Human Review"])

ACTION_TO_REVIEW_STATUS = {
    "CONFIRM_VIOLATION": "CONFIRMED",
    "REJECT_FINDING": "REJECTED",
    "REQUEST_INVESTIGATION": "INVESTIGATING",
}


@router.get("/pending")
def list_pending_reviews(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(ROLE_ADMIN, ROLE_REVIEWER, ROLE_ANALYST, ROLE_VIEWER)),
):
    """List conversations requiring or undergoing human compliance review."""
    decisions = (
        db.query(SafetyDecision)
        .options(
            joinedload(SafetyDecision.conversation).joinedload(Conversation.findings).joinedload(ViolationFinding.policy),
            joinedload(SafetyDecision.conversation).joinedload(Conversation.human_reviews),
        )
        .filter(
            (SafetyDecision.review_status.in_(["PENDING", "INVESTIGATING"]))
            | (SafetyDecision.final_status.in_(["FLAGGED", "REVIEW_REQUIRED", "PROCESSING_FAILED"]))
        )
        .order_by(desc(SafetyDecision.overall_risk_score), desc(SafetyDecision.decided_at))
        .all()
    )

    items = []
    for dec in decisions:
        conv = dec.conversation
        if not conv:
            continue
        items.append(
            {
                "conversation_id": conv.id,
                "external_id": conv.external_id,
                "voice_agent_id": conv.voice_agent_id,
                "final_status": dec.final_status,
                "review_status": dec.review_status,
                "overall_risk_score": dec.overall_risk_score,
                "max_severity": dec.max_severity,
                "uncertainty_score": dec.uncertainty_score,
                "verified_violation_count": dec.verified_violation_count,
                "inconclusive_count": dec.inconclusive_count,
                "explanation": dec.explanation,
                "decided_at": dec.decided_at,
                "findings": [
                    {
                        "id": f.id,
                        "policy_id": f.policy_id,
                        "policy_name": f.policy.name if f.policy else f.policy_id,
                        "severity": f.severity,
                        "verification_status": f.verification_status,
                        "evidence_text": f.evidence_text,
                        "risk_score": f.risk_score,
                        "rationale": f.rationale,
                    }
                    for f in conv.findings
                    if f.verification_status != "REJECTED"
                ],
                "review_history": [
                    {
                        "id": r.id,
                        "action": r.action,
                        "resulting_status": r.resulting_status,
                        "reason": r.reason,
                        "comments": r.comments,
                        "original_ai_status": r.original_ai_status,
                        "created_at": r.created_at,
                    }
                    for r in conv.human_reviews
                ],
            }
        )
    return {"total": len(items), "items": items}


@router.post("/{conversation_id}", response_model=HumanReviewResponse, status_code=status.HTTP_201_CREATED)
def submit_human_review(
    conversation_id: str,
    payload: HumanReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ROLE_ADMIN, ROLE_REVIEWER)),
):
    """Record an append-only human review decision without erasing prior AI/audit decisions (Invariant 12)."""
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise ResourceNotFoundError(f"Conversation '{conversation_id}' not found.")

    decision = db.query(SafetyDecision).filter(SafetyDecision.conversation_id == conv.id).first()
    if not decision:
        raise ResourceNotFoundError(f"No safety decision recorded yet for conversation '{conversation_id}'.")

    resulting_status = ACTION_TO_REVIEW_STATUS[payload.action]
    original_ai_status = decision.final_status

    review = HumanReview(
        conversation_id=conv.id,
        safety_decision_id=decision.id,
        reviewer_id=current_user.id,
        action=payload.action,
        resulting_status=resulting_status,
        reason=payload.reason,
        comments=payload.comments,
        original_ai_status=original_ai_status,
    )
    db.add(review)
    db.flush()

    # Update current review_status without erasing SafetyDecision.final_status or earlier reviews
    decision.review_status = resulting_status

    record_audit_event(
        db=db,
        action="HUMAN_REVIEW_SUBMITTED",
        resource_type="human_review",
        resource_id=review.id,
        details={
            "conversation_id": conv.id,
            "safety_decision_id": decision.id,
            "action": payload.action,
            "resulting_status": resulting_status,
            "original_ai_status": original_ai_status,
            "reason": payload.reason,
        },
        actor_id=current_user.id,
        actor_email=current_user.email,
        actor_role=current_user.role.name if current_user.role else ROLE_REVIEWER,
    )
    db.commit()
    db.refresh(review)

    return HumanReviewResponse(
        review_id=review.id,
        conversation_id=conv.id,
        action=review.action,
        resulting_status=review.resulting_status,
        original_ai_status=review.original_ai_status,
        created_at=review.created_at,
    )
