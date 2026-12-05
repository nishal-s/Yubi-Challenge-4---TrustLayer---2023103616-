"""Append-only audit trail query endpoint."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.security import ROLE_ADMIN, ROLE_ANALYST, ROLE_REVIEWER, require_roles
from app.database.session import get_db
from app.models.models import AuditLog, User
from app.schemas.dashboard import AuditLogOut

router = APIRouter(prefix="/api/v1/audit-logs", tags=["Audit Logs"])


@router.get("")
def list_audit_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=200),
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    resource_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(ROLE_ADMIN, ROLE_REVIEWER, ROLE_ANALYST)),
):
    """Retrieve immutable hash-chained audit records (restricted from unauthorized viewers)."""
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action == action)
    if resource_type:
        query = query.filter(AuditLog.resource_type == resource_type)
    if resource_id:
        query = query.filter(AuditLog.resource_id == resource_id)

    total = query.count()
    rows = (
        query.order_by(desc(AuditLog.created_at))
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            AuditLogOut(
                id=r.id,
                correlation_id=r.correlation_id,
                actor_email=r.actor_email,
                actor_role=r.actor_role,
                action=r.action,
                resource_type=r.resource_type,
                resource_id=r.resource_id,
                details=r.details,
                previous_hash=r.previous_hash,
                record_hash=r.record_hash,
                created_at=r.created_at,
            )
            for r in rows
        ],
    }
