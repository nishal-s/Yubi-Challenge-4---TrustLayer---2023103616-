"""Database initialization, schema creation, and idempotent baseline seeding."""

from sqlalchemy.orm import Session

from app.core.security import (
    ROLE_ADMIN,
    ROLE_ANALYST,
    ROLE_REVIEWER,
    ROLE_VIEWER,
    hash_password,
)
from app.database import session as db_session_mod
from app.database.base import Base
from app.models.models import Policy, Role, User
from app.safety.policy_engine import DEFAULT_POLICIES
from app.services.audit_service import record_audit_event


ROLE_DEFINITIONS = [
    (ROLE_ADMIN, "Platform administrator with policy and system management access", ["*"]),
    (ROLE_REVIEWER, "Compliance human reviewer authorized to adjudicate flagged cases", ["read", "review"]),
    (ROLE_ANALYST, "Safety analyst authorized to ingest conversations and generate reports", ["read", "ingest", "report"]),
    (ROLE_VIEWER, "Read-only dashboard observer", ["read"]),
]

DEFAULT_USERS = [
    ("admin@trustlayer.ai", "TrustLayer Admin", "TrustLayerAdmin!2026", ROLE_ADMIN),
    ("reviewer@trustlayer.ai", "Compliance Reviewer", "TrustLayerReview!2026", ROLE_REVIEWER),
    ("analyst@trustlayer.ai", "Safety Analyst", "TrustLayerAnalyst!2026", ROLE_ANALYST),
    ("viewer@trustlayer.ai", "Audit Viewer", "TrustLayerViewer!2026", ROLE_VIEWER),
]


def create_tables(target_engine=None) -> None:
    """Create all database tables if they do not exist."""
    Base.metadata.create_all(bind=target_engine or db_session_mod.engine)


def seed_roles_users_and_policies(db: Session) -> None:
    """Idempotently seed RBAC roles, demo accounts, and the 10 default compliance policies."""
    role_map: dict[str, Role] = {}
    for name, desc, perms in ROLE_DEFINITIONS:
        role = db.query(Role).filter(Role.name == name).first()
        if not role:
            role = Role(name=name, description=desc, permissions=perms)
            db.add(role)
            db.flush()
        role_map[name] = role

    admin_user = None
    for email, full_name, password, role_name in DEFAULT_USERS:
        user = db.query(User).filter(User.email == email).first()
        if not user:
            user = User(
                email=email,
                full_name=full_name,
                password_hash=hash_password(password),
                role_id=role_map[role_name].id,
                is_active=True,
            )
            db.add(user)
            db.flush()
        if role_name == ROLE_ADMIN:
            admin_user = user

    for spec in DEFAULT_POLICIES:
        policy = db.query(Policy).filter(Policy.policy_id == spec.policy_id).first()
        if not policy:
            policy = Policy(
                policy_id=spec.policy_id,
                name=spec.name,
                category=spec.category,
                description=spec.description,
                severity=spec.severity,
                detection_criteria=spec.detection_criteria,
                verification_criteria=spec.verification_criteria,
                enabled=True,
                version=1,
                created_by=admin_user.id if admin_user else None,
            )
            db.add(policy)
            db.flush()
            record_audit_event(
                db=db,
                action="POLICY_INITIALIZED",
                resource_type="policy",
                resource_id=policy.policy_id,
                details={
                    "version": 1,
                    "name": policy.name,
                    "severity": policy.severity,
                    "category": policy.category,
                    "enabled": True,
                },
                actor_id=admin_user.id if admin_user else None,
                actor_email="system@trustlayer.local",
                actor_role="system",
            )

    db.commit()


def init_database() -> None:
    """Create schema and seed baseline data."""
    create_tables()
    db = db_session_mod.SessionLocal()
    try:
        seed_roles_users_and_policies(db)
    finally:
        db.close()
