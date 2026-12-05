"""Human review, audit log, dashboard, violations, reports, and health schemas."""

from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field


class HumanReviewRequest(BaseModel):
    action: Literal["CONFIRM_VIOLATION", "REJECT_FINDING", "REQUEST_INVESTIGATION"]
    reason: str = Field(min_length=3, max_length=2000)
    comments: str = Field(default="", max_length=4000)


class HumanReviewResponse(BaseModel):
    review_id: str
    conversation_id: str
    action: str
    resulting_status: str
    original_ai_status: str
    created_at: datetime


class DashboardSummaryOut(BaseModel):
    total_calls: int
    safe_conversations: int
    flagged_conversations: int
    review_required_conversations: int
    critical_violations: int
    pending_reviews: int
    processing_failures: int
    violation_rate_pct: float
    avg_processing_latency_ms: float
    volume_over_time: list[dict[str, Any]]
    violations_by_category: list[dict[str, Any]]
    severity_distribution: list[dict[str, Any]]
    daily_safety_trends: list[dict[str, Any]]
    agent_performance: list[dict[str, Any]]


class AuditLogOut(BaseModel):
    id: str
    correlation_id: str
    actor_email: str
    actor_role: str
    action: str
    resource_type: str
    resource_id: str
    details: dict[str, Any]
    previous_hash: str
    record_hash: str
    created_at: datetime


class AgentHealthItem(BaseModel):
    agent_name: str
    total_executions: int
    success_count: int
    failure_count: int
    success_rate_pct: float
    avg_duration_ms: float
    p95_duration_ms: float
    last_status: str | None = None
    last_executed_at: datetime | None = None


class SystemHealthOut(BaseModel):
    status: str
    queue_mode: str
    queue_depth: int
    active_jobs: int
    failed_jobs: int
    avg_latency_ms: float
    p95_latency_ms: float
    agents: list[AgentHealthItem]
    recent_errors: list[dict[str, Any]]
