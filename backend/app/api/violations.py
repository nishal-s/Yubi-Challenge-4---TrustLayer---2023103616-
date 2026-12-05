"""Violation findings monitoring endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session, joinedload

from app.core.security import ROLE_ADMIN, ROLE_ANALYST, ROLE_REVIEWER, ROLE_VIEWER, require_roles
from app.database.session import get_db
from app.models.models import User, ViolationFinding

router = APIRouter(prefix="/api/v1/violations", tags=["Violations"])


@router.get("")
def list_violations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    severity: str | None = Query(default=None),
    verification_status: str | None = Query(default=None),
    policy_id: str | None = Query(default=None),
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(ROLE_ADMIN, ROLE_REVIEWER, ROLE_ANALYST, ROLE_VIEWER)),
):
    """Retrieve violation findings with evidence, risk scores, and policy references."""
    query = db.query(ViolationFinding).options(
        joinedload(ViolationFinding.policy),
        joinedload(ViolationFinding.conversation),
    )
    if severity:
        query = query.filter(ViolationFinding.severity == severity)
    if verification_status:
        query = query.filter(ViolationFinding.verification_status == verification_status)
    if policy_id:
        query = query.filter(ViolationFinding.policy_id == policy_id)

    rows = query.order_by(desc(ViolationFinding.created_at)).all()
    if category:
        rows = [r for r in rows if r.policy and r.policy.category == category]

    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start : start + page_size]

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": r.id,
                "conversation_id": r.conversation_id,
                "voice_agent_id": r.conversation.voice_agent_id if r.conversation else None,
                "policy_id": r.policy_id,
                "policy_name": r.policy.name if r.policy else None,
                "category": r.policy.category if r.policy else None,
                "segment_index": r.segment_index,
                "evidence_text": r.evidence_text,
                "context_excerpt": r.context_excerpt,
                "verification_status": r.verification_status,
                "evidence_quality": r.evidence_quality,
                "detection_confidence": r.detection_confidence,
                "risk_score": r.risk_score,
                "severity": r.severity,
                "rationale": r.rationale,
                "detector_source": r.detector_source,
                "created_at": r.created_at,
            }
            for r in page_rows
        ],
    }
