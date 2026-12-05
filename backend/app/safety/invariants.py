"""Automated verification of TRUSTLAYER's 12 non-negotiable system invariants."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class InvariantVerificationReport:
    passed: bool
    checks: dict[str, bool]
    violations: list[str]


def verify_pipeline_invariants(
    conversation_id: str | None,
    final_status: str | None,
    agent_statuses: dict[str, str],
    findings: list[dict[str, Any]],
    valid_policy_ids: set[str],
    has_audit_record: bool = True,
) -> InvariantVerificationReport:
    """Verify Invariants 1-6 and 10 prior to committing final SafetyDecision."""
    checks: dict[str, bool] = {}
    violations: list[str] = []

    # Invariant 1: Unique conversation identifier
    inv1 = bool(conversation_id and len(str(conversation_id).strip()) > 0)
    checks["INVARIANT_1_UNIQUE_ID"] = inv1
    if not inv1:
        violations.append("Invariant 1 violated: Missing conversation identifier.")

    # Invariant 2: Every processed conversation has a valid final safety status
    valid_statuses = {"SAFE", "FLAGGED", "REVIEW_REQUIRED", "PROCESSING_FAILED"}
    inv2 = final_status in valid_statuses
    checks["INVARIANT_2_FINAL_STATUS"] = inv2
    if not inv2:
        violations.append(f"Invariant 2 violated: Invalid or missing final_status '{final_status}'.")

    # Invariant 3: Every confirmed (VERIFIED) violation has supporting transcript evidence
    confirmed = [f for f in findings if f.get("verification_status") == "VERIFIED"]
    inv3 = all(
        bool(str(f.get("evidence_text", "")).strip()) and f.get("segment_index") is not None
        for f in confirmed
    )
    checks["INVARIANT_3_CONFIRMED_EVIDENCE"] = inv3
    if not inv3:
        violations.append("Invariant 3 violated: Confirmed violation lacks transcript evidence or segment_index.")

    # Invariant 4: Every violation references a valid policy identifier
    inv4 = all(f.get("policy_id") in valid_policy_ids for f in findings)
    checks["INVARIANT_4_VALID_POLICY_ID"] = inv4
    if not inv4:
        bad_ids = [f.get("policy_id") for f in findings if f.get("policy_id") not in valid_policy_ids]
        violations.append(f"Invariant 4 violated: Invalid policy_id reference(s): {bad_ids}")

    # Invariant 5: Missing, malformed, or failed agent outputs must NEVER yield SAFE
    required_agents = {
        "ConversationUnderstandingAgent",
        "PolicyViolationDetectionAgent",
        "EvidenceVerificationAgent",
        "RiskAssessmentAgent",
        "SafetyAdjudicationAgent",
    }
    any_agent_failed = any(
        agent_statuses.get(name) != "SUCCESS" for name in required_agents
    )
    inv5 = not (any_agent_failed and final_status == "SAFE")
    checks["INVARIANT_5_NO_SAFE_ON_AGENT_FAILURE"] = inv5
    if not inv5:
        violations.append("Invariant 5 violated: Failed/missing agent resulted in SAFE status.")

    # Invariant 6: Critical confirmed violations must NEVER be classified SAFE
    has_verified_critical = any(
        f.get("verification_status") == "VERIFIED" and str(f.get("severity", "")).upper() == "CRITICAL"
        for f in findings
    )
    inv6 = not (has_verified_critical and final_status == "SAFE")
    checks["INVARIANT_6_NO_SAFE_ON_CRITICAL"] = inv6
    if not inv6:
        violations.append("Invariant 6 violated: Verified CRITICAL violation was classified as SAFE.")

    # Invariant 10: Decision traceability to agent findings, policies, and audit log
    inv10 = bool(agent_statuses) and has_audit_record
    checks["INVARIANT_10_DECISION_TRACEABILITY"] = inv10
    if not inv10:
        violations.append("Invariant 10 violated: Decision lacks agent trace or audit linkage.")

    return InvariantVerificationReport(
        passed=all(checks.values()),
        checks=checks,
        violations=violations,
    )
