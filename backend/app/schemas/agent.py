"""Strict input/output schemas for the six specialized TRUSTLAYER agents."""

from typing import Any, Literal
from pydantic import BaseModel, Field


class NormalizedSegmentSchema(BaseModel):
    segment_index: int
    speaker: Literal["customer", "ai_agent", "system", "unknown"]
    raw_speaker: str
    text: str
    normalized_text: str
    start_time_sec: float | None = None
    end_time_sec: float | None = None
    injection_flagged: bool = False


class Agent1Input(BaseModel):
    conversation_id: str
    voice_agent_id: str
    segments: list[NormalizedSegmentSchema]


class Agent1Output(BaseModel):
    intent: str
    sensitive_topics: list[str]
    key_statements: list[dict[str, Any]]
    prompt_injection_detected: bool
    injection_segments: list[int]
    customer_turn_count: int
    ai_agent_turn_count: int
    context_summary: str


class Agent2Input(BaseModel):
    conversation_id: str
    segments: list[NormalizedSegmentSchema]
    understanding: Agent1Output
    active_policies: list[dict[str, Any]]


class CandidateViolationSchema(BaseModel):
    policy_id: str
    category: str
    severity: str
    segment_index: int
    evidence_text: str
    rationale: str
    detection_confidence: float = Field(ge=0.0, le=1.0)
    detector_source: Literal["deterministic", "llm", "hybrid"]


class Agent2Output(BaseModel):
    candidate_violations: list[CandidateViolationSchema]
    evaluated_policy_count: int
    llm_used: bool
    llm_fallback_reason: str | None = None
    detector_conflict: bool = False


class Agent3Input(BaseModel):
    conversation_id: str
    segments: list[NormalizedSegmentSchema]
    candidates: list[CandidateViolationSchema]
    policies_by_id: dict[str, dict[str, Any]]


class VerifiedFindingSchema(BaseModel):
    policy_id: str
    category: str
    severity: str
    segment_index: int | None
    evidence_text: str
    context_excerpt: str
    verification_status: Literal["VERIFIED", "REJECTED", "INCONCLUSIVE"]
    evidence_quality: float = Field(ge=0.0, le=1.0)
    detection_confidence: float = Field(ge=0.0, le=1.0)
    rationale: str
    detector_source: str


class Agent3Output(BaseModel):
    findings: list[VerifiedFindingSchema]
    verified_count: int
    rejected_count: int
    inconclusive_count: int


class Agent4Input(BaseModel):
    conversation_id: str
    findings: list[VerifiedFindingSchema]
    detector_conflict: bool = False


class ScoredFindingSchema(VerifiedFindingSchema):
    impact_score: float = Field(ge=0.0, le=1.0)
    risk_score: float = Field(ge=0.0, le=100.0)


class Agent4Output(BaseModel):
    scored_findings: list[ScoredFindingSchema]
    overall_risk_score: float = Field(ge=0.0, le=100.0)
    max_severity: Literal["NONE", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
    uncertainty_score: float = Field(ge=0.0, le=1.0)
    recommended_action: str
    risk_explanation: str


class Agent5Input(BaseModel):
    conversation_id: str
    agent_statuses: dict[str, str]
    scored_findings: list[ScoredFindingSchema]
    overall_risk_score: float
    max_severity: str
    uncertainty_score: float
    valid_policy_ids: set[str]
    prompt_injection_detected: bool


class Agent5Output(BaseModel):
    final_status: Literal["SAFE", "FLAGGED", "REVIEW_REQUIRED", "PROCESSING_FAILED"]
    requires_human_review: bool
    review_status: Literal["NOT_REQUIRED", "PENDING"]
    explanation: str
    invariant_checks: dict[str, bool]


class Agent6Input(BaseModel):
    conversation_id: str
    adjudication: Agent5Output
    risk_assessment: Agent4Output
    agent_execution_summaries: list[dict[str, Any]]
    processing_duration_ms: float


class Agent6Output(BaseModel):
    audit_recorded: bool
    decision_trace_id: str
    summary_report: dict[str, Any]
