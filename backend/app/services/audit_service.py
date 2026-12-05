"""Append-only hash-chained AuditLog service (Invariants 8, 9, 10, 12)."""

import hashlib
import json
from typing import Any
from sqlalchemy.orm import Session

from app.core.logging import get_correlation_id
from app.database.base import utcnow
from app.models.models import AuditLog

GENESIS_HASH = "0" * 64


def compute_record_hash(
    previous_hash: str,
    correlation_id: str,
    actor_email: str,
    action: str,
    resource_type: str,
    resource_id: str,
    details: dict[str, Any],
    created_at_iso: str,
) -> str:
    """Compute deterministic SHA-256 hash linking an audit record to its predecessor."""
    payload = json.dumps(
        {
            "previous_hash": previous_hash,
            "correlation_id": correlation_id,
            "actor_email": actor_email,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "details": details,
            "created_at": created_at_iso,
        },
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def record_audit_event(
    db: Session,
    action: str,
    resource_type: str,
    resource_id: str,
    details: dict[str, Any] | None = None,
    actor_id: str | None = None,
    actor_email: str = "system@trustlayer.local",
    actor_role: str = "system",
    correlation_id: str | None = None,
) -> AuditLog:
    """Append an immutable, hash-chained audit entry to the database session."""
    last_entry = db.query(AuditLog).order_by(AuditLog.created_at.desc()).first()
    prev_hash = last_entry.record_hash if last_entry else GENESIS_HASH
    cid = correlation_id or get_correlation_id()
    now = utcnow()
    safe_details = details or {}

    record_hash = compute_record_hash(
        previous_hash=prev_hash,
        correlation_id=cid,
        actor_email=actor_email,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        details=safe_details,
        created_at_iso=now.isoformat(),
    )

    # Ensure uniqueness even if multiple events happen within same microsecond
    existing = db.query(AuditLog).filter(AuditLog.record_hash == record_hash).first()
    if existing:
        salt_details = {**safe_details, "_seq": str(now.timestamp())}
        record_hash = compute_record_hash(
            previous_hash=prev_hash,
            correlation_id=cid,
            actor_email=actor_email,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id),
            details=salt_details,
            created_at_iso=now.isoformat(),
        )
        safe_details = salt_details

    entry = AuditLog(
        correlation_id=cid,
        actor_id=actor_id,
        actor_email=actor_email,
        actor_role=actor_role,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        details=safe_details,
        previous_hash=prev_hash,
        record_hash=record_hash,
        created_at=now,
    )
    db.add(entry)
    db.flush()
    return entry
