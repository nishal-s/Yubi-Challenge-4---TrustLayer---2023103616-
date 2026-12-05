"""Conversation, transcript segment, and batch ingestion schemas."""

from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator


class TranscriptTurnInput(BaseModel):
    speaker: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=10000)
    start_time_sec: float | None = Field(default=None, ge=0.0)
    end_time_sec: float | None = Field(default=None, ge=0.0)


class ConversationCreateRequest(BaseModel):
    external_id: str | None = Field(default=None, max_length=128)
    idempotency_key: str | None = Field(default=None, max_length=128)
    voice_agent_id: str = Field(min_length=1, max_length=120)
    language: str = Field(default="en", max_length=16)
    transcript: str | list[TranscriptTurnInput]
    metadata: dict[str, Any] = Field(default_factory=dict)
    analyze_immediately: bool = True

    @field_validator("transcript")
    @classmethod
    def validate_transcript(cls, v):
        if isinstance(v, str):
            if not v.strip():
                raise ValueError("Transcript text must not be empty.")
            if len(v) > 250_000:
                raise ValueError("Transcript exceeds maximum allowed length (250,000 chars).")
        elif isinstance(v, list):
            if not v:
                raise ValueError("Transcript turns list must not be empty.")
            if len(v) > 2000:
                raise ValueError("Transcript exceeds maximum 2,000 turns.")
        return v


class BatchConversationRequest(BaseModel):
    conversations: list[ConversationCreateRequest] = Field(min_length=1, max_length=200)


class TranscriptSegmentOut(BaseModel):
    id: str
    segment_index: int
    speaker: str
    raw_speaker: str
    text: str
    start_time_sec: float | None = None
    end_time_sec: float | None = None
    injection_flagged: bool


class ViolationFindingOut(BaseModel):
    id: str
    policy_id: str
    policy_name: str | None = None
    category: str | None = None
    segment_index: int | None = None
    evidence_text: str
    context_excerpt: str
    verification_status: str
    evidence_quality: float
    detection_confidence: float
    impact_score: float
    risk_score: float
    severity: str
    rationale: str
    detector_source: str


class AgentExecutionOut(BaseModel):
    id: str
    agent_name: str
    agent_order: int
    status: str
    output_payload: dict[str, Any]
    error_message: str | None = None
    retry_count: int
    duration_ms: float
    started_at: datetime
    completed_at: datetime


class SafetyDecisionOut(BaseModel):
    id: str
    final_status: str
    overall_risk_score: float
    max_severity: str
    uncertainty_score: float
    violation_count: int
    verified_violation_count: int
    inconclusive_count: int
    explanation: str
    invariant_checks: dict[str, bool]
    requires_human_review: bool
    review_status: str
    decided_at: datetime
    processing_duration_ms: float


class HumanReviewOut(BaseModel):
    id: str
    reviewer_id: str
    reviewer_email: str | None = None
    action: str
    resulting_status: str
    reason: str
    comments: str
    original_ai_status: str
    created_at: datetime


class ConversationSummaryOut(BaseModel):
    id: str
    external_id: str | None = None
    voice_agent_id: str
    channel: str
    language: str
    status: str
    safety_status: str | None = None
    violation_count: int = 0
    max_severity: str = "NONE"
    overall_risk_score: float = 0.0
    review_status: str = "NOT_REQUIRED"
    processing_duration_ms: float = 0.0
    created_at: datetime
    processed_at: datetime | None = None


class ConversationDetailOut(BaseModel):
    id: str
    external_id: str | None = None
    idempotency_key: str | None = None
    voice_agent_id: str
    channel: str
    language: str
    status: str
    safety_status: str | None = None
    audio_filename: str | None = None
    audio_duration_seconds: float | None = None
    metadata_json: dict[str, Any]
    created_at: datetime
    processed_at: datetime | None = None
    segments: list[TranscriptSegmentOut]
    agent_executions: list[AgentExecutionOut]
    findings: list[ViolationFindingOut]
    safety_decision: SafetyDecisionOut | None = None
    human_reviews: list[HumanReviewOut]


class ConversationListResponse(BaseModel):
    items: list[ConversationSummaryOut]
    total: int
    page: int
    page_size: int


class ConversationSubmitResponse(BaseModel):
    conversation_id: str
    job_id: str
    status: str
    safety_status: str | None = None
    deduplicated: bool = False
    message: str


class BatchSubmitResponse(BaseModel):
    accepted_count: int
    deduplicated_count: int
    items: list[ConversationSubmitResponse]


class AudioUploadResponse(ConversationSubmitResponse):
    audio_filename: str
    transcribed_segments: int
    stt_provider: str
