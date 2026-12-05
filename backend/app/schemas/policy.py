"""Policy management schemas."""

from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field


SeverityLiteral = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class PolicyCreateRequest(BaseModel):
    policy_id: str = Field(min_length=3, max_length=64, pattern=r"^[A-Z0-9_-]+$")
    name: str = Field(min_length=3, max_length=180)
    category: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=5)
    severity: SeverityLiteral
    detection_criteria: dict[str, Any] = Field(default_factory=dict)
    verification_criteria: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class PolicyUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=180)
    category: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, min_length=5)
    severity: SeverityLiteral | None = None
    detection_criteria: dict[str, Any] | None = None
    verification_criteria: dict[str, Any] | None = None
    enabled: bool | None = None


class PolicyOut(BaseModel):
    id: str
    policy_id: str
    name: str
    category: str
    description: str
    severity: str
    detection_criteria: dict[str, Any]
    verification_criteria: dict[str, Any]
    enabled: bool
    version: int
    created_at: datetime
    updated_at: datetime


class PolicyVersionOut(BaseModel):
    audit_id: str
    version: int | None = None
    action: str
    actor_email: str
    details: dict[str, Any]
    created_at: datetime
