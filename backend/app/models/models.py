"""Normalized SQLAlchemy ORM models for TRUSTLAYER."""

import uuid
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import relationship

from app.database.base import Base, GUID, utcnow


def _new_uuid() -> str:
    return str(uuid.uuid4())


class Role(Base):
    __tablename__ = "roles"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    name = Column(String(50), unique=True, nullable=False, index=True)
    description = Column(String(255), nullable=False, default="")
    permissions = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    users = relationship("User", back_populates="role")


class User(Base):
    __tablename__ = "users"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    email = Column(String(255), unique=True, nullable=False, index=True)
    full_name = Column(String(150), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role_id = Column(GUID(), ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    role = relationship("Role", back_populates="users")
    reviews = relationship("HumanReview", back_populates="reviewer")


class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    external_id = Column(String(128), unique=True, nullable=True, index=True)
    idempotency_key = Column(String(128), unique=True, nullable=True, index=True)
    content_hash = Column(String(64), nullable=False, index=True)
    voice_agent_id = Column(String(120), nullable=False, index=True)
    channel = Column(String(32), nullable=False, default="transcript")
    language = Column(String(16), nullable=False, default="en")
    status = Column(String(32), nullable=False, default="PENDING", index=True)
    safety_status = Column(String(32), nullable=True, index=True)
    audio_filename = Column(String(255), nullable=True)
    audio_duration_seconds = Column(Float, nullable=True)
    metadata_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    processed_at = Column(DateTime(timezone=True), nullable=True)

    segments = relationship(
        "TranscriptSegment",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="TranscriptSegment.segment_index",
    )
    agent_executions = relationship(
        "AgentExecution",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="AgentExecution.agent_order",
    )
    findings = relationship(
        "ViolationFinding",
        back_populates="conversation",
        cascade="all, delete-orphan",
    )
    safety_decision = relationship(
        "SafetyDecision",
        back_populates="conversation",
        uselist=False,
        cascade="all, delete-orphan",
    )
    human_reviews = relationship(
        "HumanReview",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="HumanReview.created_at",
    )
    processing_jobs = relationship(
        "ProcessingJob",
        back_populates="conversation",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')",
            name="ck_conversation_status",
        ),
        CheckConstraint(
            "safety_status IS NULL OR safety_status IN ('SAFE', 'FLAGGED', 'REVIEW_REQUIRED', 'PROCESSING_FAILED')",
            name="ck_conversation_safety_status",
        ),
    )


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    conversation_id = Column(
        GUID(), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    segment_index = Column(Integer, nullable=False)
    speaker = Column(String(32), nullable=False)
    raw_speaker = Column(String(64), nullable=False, default="")
    text = Column(Text, nullable=False)
    normalized_text = Column(Text, nullable=False)
    start_time_sec = Column(Float, nullable=True)
    end_time_sec = Column(Float, nullable=True)
    injection_flagged = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    conversation = relationship("Conversation", back_populates="segments")

    __table_args__ = (
        UniqueConstraint("conversation_id", "segment_index", name="uq_segment_conv_idx"),
        Index("ix_segment_conv_speaker", "conversation_id", "speaker"),
    )


class Policy(Base):
    __tablename__ = "policies"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    policy_id = Column(String(64), unique=True, nullable=False, index=True)
    name = Column(String(180), nullable=False)
    category = Column(String(80), nullable=False, index=True)
    description = Column(Text, nullable=False)
    severity = Column(String(16), nullable=False)
    detection_criteria = Column(JSON, nullable=False, default=dict)
    verification_criteria = Column(JSON, nullable=False, default=dict)
    enabled = Column(Boolean, nullable=False, default=True, index=True)
    version = Column(Integer, nullable=False, default=1)
    created_by = Column(GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        CheckConstraint("severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')", name="ck_policy_severity"),
        CheckConstraint("version >= 1", name="ck_policy_version_positive"),
    )


class AgentExecution(Base):
    __tablename__ = "agent_executions"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    conversation_id = Column(
        GUID(), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_name = Column(String(80), nullable=False, index=True)
    agent_order = Column(Integer, nullable=False)
    status = Column(String(24), nullable=False, index=True)
    input_payload = Column(JSON, nullable=False, default=dict)
    output_payload = Column(JSON, nullable=False, default=dict)
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, nullable=False, default=0)
    duration_ms = Column(Float, nullable=False, default=0.0)
    started_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    conversation = relationship("Conversation", back_populates="agent_executions")

    __table_args__ = (
        CheckConstraint(
            "status IN ('SUCCESS', 'FAILED', 'TIMEOUT', 'SKIPPED')",
            name="ck_agent_execution_status",
        ),
        Index("ix_agent_exec_conv_order", "conversation_id", "agent_order"),
    )


class ViolationFinding(Base):
    __tablename__ = "violation_findings"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    conversation_id = Column(
        GUID(), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    policy_id = Column(
        String(64), ForeignKey("policies.policy_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    segment_id = Column(
        GUID(), ForeignKey("transcript_segments.id", ondelete="SET NULL"), nullable=True
    )
    segment_index = Column(Integer, nullable=True)
    evidence_text = Column(Text, nullable=False)
    context_excerpt = Column(Text, nullable=False, default="")
    verification_status = Column(String(24), nullable=False, index=True)
    evidence_quality = Column(Float, nullable=False, default=0.0)
    detection_confidence = Column(Float, nullable=False, default=0.0)
    impact_score = Column(Float, nullable=False, default=0.0)
    risk_score = Column(Float, nullable=False, default=0.0)
    severity = Column(String(16), nullable=False, index=True)
    rationale = Column(Text, nullable=False)
    detector_source = Column(String(32), nullable=False, default="deterministic")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    conversation = relationship("Conversation", back_populates="findings")
    policy = relationship("Policy")

    __table_args__ = (
        CheckConstraint(
            "verification_status IN ('VERIFIED', 'REJECTED', 'INCONCLUSIVE')",
            name="ck_finding_verification_status",
        ),
        CheckConstraint(
            "severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="ck_finding_severity",
        ),
        CheckConstraint(
            "risk_score >= 0.0 AND risk_score <= 100.0",
            name="ck_finding_risk_range",
        ),
    )


class SafetyDecision(Base):
    __tablename__ = "safety_decisions"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    conversation_id = Column(
        GUID(),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,  # Invariant 7: at most one canonical automated safety decision per conversation
        index=True,
    )
    final_status = Column(String(32), nullable=False, index=True)
    overall_risk_score = Column(Float, nullable=False, default=0.0)
    max_severity = Column(String(16), nullable=False, default="NONE")
    uncertainty_score = Column(Float, nullable=False, default=0.0)
    violation_count = Column(Integer, nullable=False, default=0)
    verified_violation_count = Column(Integer, nullable=False, default=0)
    inconclusive_count = Column(Integer, nullable=False, default=0)
    explanation = Column(Text, nullable=False)
    invariant_checks = Column(JSON, nullable=False, default=dict)
    requires_human_review = Column(Boolean, nullable=False, default=False)
    review_status = Column(String(32), nullable=False, default="NOT_REQUIRED", index=True)
    decided_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    processing_duration_ms = Column(Float, nullable=False, default=0.0)

    conversation = relationship("Conversation", back_populates="safety_decision")
    human_reviews = relationship("HumanReview", back_populates="safety_decision")

    __table_args__ = (
        CheckConstraint(
            "final_status IN ('SAFE', 'FLAGGED', 'REVIEW_REQUIRED', 'PROCESSING_FAILED')",
            name="ck_safety_decision_status",
        ),
        CheckConstraint(
            "max_severity IN ('NONE', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="ck_safety_decision_severity",
        ),
        CheckConstraint(
            "review_status IN ('NOT_REQUIRED', 'PENDING', 'CONFIRMED', 'REJECTED', 'INVESTIGATING')",
            name="ck_safety_decision_review_status",
        ),
        CheckConstraint(
            "overall_risk_score >= 0.0 AND overall_risk_score <= 100.0",
            name="ck_safety_decision_risk_range",
        ),
    )


class HumanReview(Base):
    __tablename__ = "human_reviews"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    conversation_id = Column(
        GUID(), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    safety_decision_id = Column(
        GUID(), ForeignKey("safety_decisions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reviewer_id = Column(GUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    action = Column(String(32), nullable=False)
    resulting_status = Column(String(32), nullable=False)
    reason = Column(Text, nullable=False)
    comments = Column(Text, nullable=False, default="")
    original_ai_status = Column(String(32), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    conversation = relationship("Conversation", back_populates="human_reviews")
    safety_decision = relationship("SafetyDecision", back_populates="human_reviews")
    reviewer = relationship("User", back_populates="reviews")

    __table_args__ = (
        CheckConstraint(
            "action IN ('CONFIRM_VIOLATION', 'REJECT_FINDING', 'REQUEST_INVESTIGATION')",
            name="ck_human_review_action",
        ),
    )


class AuditLog(Base):
    """Append-only hash-chained audit record (Invariants 8, 9, 10, 12)."""

    __tablename__ = "audit_logs"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    correlation_id = Column(String(64), nullable=False, index=True)
    actor_id = Column(GUID(), nullable=True)
    actor_email = Column(String(255), nullable=False, default="system@trustlayer.local")
    actor_role = Column(String(50), nullable=False, default="system")
    action = Column(String(80), nullable=False, index=True)
    resource_type = Column(String(64), nullable=False, index=True)
    resource_id = Column(String(128), nullable=False, index=True)
    details = Column(JSON, nullable=False, default=dict)
    previous_hash = Column(String(64), nullable=False)
    record_hash = Column(String(64), nullable=False, unique=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    conversation_id = Column(
        GUID(), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    idempotency_key = Column(String(128), unique=True, nullable=False, index=True)
    celery_task_id = Column(String(128), nullable=True)
    status = Column(String(24), nullable=False, default="QUEUED", index=True)
    attempts = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=3)
    last_error = Column(Text, nullable=True)
    queued_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    conversation = relationship("Conversation", back_populates="processing_jobs")

    __table_args__ = (
        CheckConstraint(
            "status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'FAILED', 'RETRYING')",
            name="ck_processing_job_status",
        ),
    )


class SystemMetric(Base):
    __tablename__ = "system_metrics"

    id = Column(GUID(), primary_key=True, default=_new_uuid)
    metric_name = Column(String(80), nullable=False, index=True)
    metric_value = Column(Float, nullable=False)
    labels_json = Column(JSON, nullable=False, default=dict)
    recorded_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)


# --- Append-only ORM enforcement (Invariants 8 & 12) ---


@event.listens_for(AuditLog, "before_update")
def _prevent_audit_log_update(_mapper, _connection, _target):
    raise ValueError("INVARIANT_8_12: AuditLog records are immutable and cannot be modified.")


@event.listens_for(AuditLog, "before_delete")
def _prevent_audit_log_delete(_mapper, _connection, _target):
    raise ValueError("INVARIANT_8_12: AuditLog records are append-only and cannot be deleted.")


@event.listens_for(HumanReview, "before_update")
def _prevent_human_review_update(_mapper, _connection, _target):
    raise ValueError("INVARIANT_12: HumanReview records are immutable and cannot be modified.")


@event.listens_for(HumanReview, "before_delete")
def _prevent_human_review_delete(_mapper, _connection, _target):
    raise ValueError("INVARIANT_12: HumanReview records cannot be erased.")

