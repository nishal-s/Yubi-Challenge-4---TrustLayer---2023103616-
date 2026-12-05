"""Configurable deterministic policy management endpoints (RBAC + audited)."""

from fastapi import APIRouter, Depends, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.exceptions import DuplicateSubmissionError, ResourceNotFoundError
from app.core.security import ROLE_ADMIN, ROLE_ANALYST, ROLE_REVIEWER, ROLE_VIEWER, require_roles
from app.database.session import get_db
from app.models.models import AuditLog, Policy, User
from app.schemas.policy import PolicyCreateRequest, PolicyOut, PolicyUpdateRequest, PolicyVersionOut
from app.services.audit_service import record_audit_event

router = APIRouter(prefix="/api/v1/policies", tags=["Policies"])


@router.get("", response_model=list[PolicyOut])
def list_policies(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(ROLE_ADMIN, ROLE_REVIEWER, ROLE_ANALYST, ROLE_VIEWER)),
):
    """List all configured safety and compliance policies."""
    rows = db.query(Policy).order_by(Policy.policy_id.asc()).all()
    return [
        PolicyOut(
            id=p.id,
            policy_id=p.policy_id,
            name=p.name,
            category=p.category,
            description=p.description,
            severity=p.severity,
            detection_criteria=p.detection_criteria,
            verification_criteria=p.verification_criteria,
            enabled=p.enabled,
            version=p.version,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )
        for p in rows
    ]


@router.post("", response_model=PolicyOut, status_code=status.HTTP_201_CREATED)
def create_policy(
    payload: PolicyCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ROLE_ADMIN)),
):
    """Create a new policy (Admin only, audited)."""
    existing = db.query(Policy).filter(Policy.policy_id == payload.policy_id).first()
    if existing:
        raise DuplicateSubmissionError(f"Policy '{payload.policy_id}' already exists.")

    policy = Policy(
        policy_id=payload.policy_id,
        name=payload.name,
        category=payload.category,
        description=payload.description,
        severity=payload.severity,
        detection_criteria=payload.detection_criteria,
        verification_criteria=payload.verification_criteria,
        enabled=payload.enabled,
        version=1,
        created_by=current_user.id,
    )
    db.add(policy)
    db.flush()

    record_audit_event(
        db=db,
        action="POLICY_CREATED",
        resource_type="policy",
        resource_id=policy.policy_id,
        details={
            "version": policy.version,
            "name": policy.name,
            "category": policy.category,
            "severity": policy.severity,
            "enabled": policy.enabled,
        },
        actor_id=current_user.id,
        actor_email=current_user.email,
        actor_role=current_user.role.name if current_user.role else ROLE_ADMIN,
    )
    db.commit()
    db.refresh(policy)
    return PolicyOut(
        id=policy.id,
        policy_id=policy.policy_id,
        name=policy.name,
        category=policy.category,
        description=policy.description,
        severity=policy.severity,
        detection_criteria=policy.detection_criteria,
        verification_criteria=policy.verification_criteria,
        enabled=policy.enabled,
        version=policy.version,
        created_at=policy.created_at,
        updated_at=policy.updated_at,
    )


@router.patch("/{policy_id}", response_model=PolicyOut)
def update_policy(
    policy_id: str,
    payload: PolicyUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ROLE_ADMIN)),
):
    """Update policy configuration, increment version, and log audit snapshot (Admin only)."""
    policy = db.query(Policy).filter(Policy.policy_id == policy_id).first()
    if not policy:
        raise ResourceNotFoundError(f"Policy '{policy_id}' not found.")

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return PolicyOut(
            id=policy.id,
            policy_id=policy.policy_id,
            name=policy.name,
            category=policy.category,
            description=policy.description,
            severity=policy.severity,
            detection_criteria=policy.detection_criteria,
            verification_criteria=policy.verification_criteria,
            enabled=policy.enabled,
            version=policy.version,
            created_at=policy.created_at,
            updated_at=policy.updated_at,
        )

    previous_snapshot = {
        "version": policy.version,
        "name": policy.name,
        "category": policy.category,
        "severity": policy.severity,
        "enabled": policy.enabled,
    }
    for field, value in updates.items():
        setattr(policy, field, value)
    policy.version += 1

    record_audit_event(
        db=db,
        action="POLICY_UPDATED",
        resource_type="policy",
        resource_id=policy.policy_id,
        details={
            "version": policy.version,
            "previous": previous_snapshot,
            "updated_fields": list(updates.keys()),
            "new_severity": policy.severity,
            "enabled": policy.enabled,
        },
        actor_id=current_user.id,
        actor_email=current_user.email,
        actor_role=current_user.role.name if current_user.role else ROLE_ADMIN,
    )
    db.commit()
    db.refresh(policy)
    return PolicyOut(
        id=policy.id,
        policy_id=policy.policy_id,
        name=policy.name,
        category=policy.category,
        description=policy.description,
        severity=policy.severity,
        detection_criteria=policy.detection_criteria,
        verification_criteria=policy.verification_criteria,
        enabled=policy.enabled,
        version=policy.version,
        created_at=policy.created_at,
        updated_at=policy.updated_at,
    )


@router.get("/{policy_id}/versions", response_model=list[PolicyVersionOut])
def get_policy_versions(
    policy_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(ROLE_ADMIN, ROLE_REVIEWER, ROLE_ANALYST, ROLE_VIEWER)),
):
    """Retrieve immutable version history for a policy from the audit log."""
    policy = db.query(Policy).filter(Policy.policy_id == policy_id).first()
    if not policy:
        raise ResourceNotFoundError(f"Policy '{policy_id}' not found.")

    logs = (
        db.query(AuditLog)
        .filter(AuditLog.resource_type == "policy", AuditLog.resource_id == policy_id)
        .order_by(desc(AuditLog.created_at))
        .all()
    )
    return [
        PolicyVersionOut(
            audit_id=log.id,
            version=log.details.get("version"),
            action=log.action,
            actor_email=log.actor_email,
            details=log.details,
            created_at=log.created_at,
        )
        for log in logs
    ]
