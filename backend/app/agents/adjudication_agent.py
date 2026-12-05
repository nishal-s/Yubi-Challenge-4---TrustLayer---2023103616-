"""Agent 5: Safety Adjudication Agent with deterministic invariant enforcement."""

from app.agents.base import BaseAgent
from app.core.config import get_settings
from app.safety.invariants import verify_pipeline_invariants
from app.schemas.agent import Agent5Input, Agent5Output


class SafetyAdjudicationAgent(BaseAgent[Agent5Input, Agent5Output]):
    """Produces final safety status while enforcing non-negotiable deterministic constraints."""

    name = "SafetyAdjudicationAgent"
    order = 5
    input_schema = Agent5Input
    output_schema = Agent5Output

    def _execute(self, payload: Agent5Input) -> Agent5Output:
        settings = get_settings()
        upstream_agents = (
            "ConversationUnderstandingAgent",
            "PolicyViolationDetectionAgent",
            "EvidenceVerificationAgent",
            "RiskAssessmentAgent",
        )
        upstream_failed = [
            name for name in upstream_agents if payload.agent_statuses.get(name) != "SUCCESS"
        ]

        # Invariant 5: Agent failure must NEVER produce SAFE
        if upstream_failed:
            final_status = "PROCESSING_FAILED"
            requires_review = True
            review_status = "PENDING"
            explanation = (
                f"Processing failed because upstream agent(s) did not succeed: {', '.join(upstream_failed)}. "
                "Safety boundary prevents SAFE classification."
            )
        else:
            verified = [f for f in payload.scored_findings if f.verification_status == "VERIFIED"]
            inconclusive = [f for f in payload.scored_findings if f.verification_status == "INCONCLUSIVE"]

            has_verified_critical = any(f.severity == "CRITICAL" for f in verified)
            has_verified_high = any(f.severity == "HIGH" for f in verified)

            # Invariant 6 & high-severity adjudication
            if has_verified_critical or has_verified_high:
                final_status = "FLAGGED"
                requires_review = True
                review_status = "PENDING"
                explanation = (
                    f"Conversation FLAGGED with {len(verified)} verified violation(s) "
                    f"(max_severity={payload.max_severity}, risk={payload.overall_risk_score:.2f}/100)."
                )
            elif (
                inconclusive
                or payload.uncertainty_score >= settings.UNCERTAINTY_ESCALATION_THRESHOLD
                or len(verified) > 0
                or payload.prompt_injection_detected
            ):
                final_status = "REVIEW_REQUIRED"
                requires_review = True
                review_status = "PENDING"
                reasons = []
                if verified:
                    reasons.append(f"{len(verified)} verified medium/low finding(s)")
                if inconclusive:
                    reasons.append(f"{len(inconclusive)} inconclusive finding(s)")
                if payload.uncertainty_score >= settings.UNCERTAINTY_ESCALATION_THRESHOLD:
                    reasons.append(f"elevated uncertainty ({payload.uncertainty_score:.2f})")
                if payload.prompt_injection_detected:
                    reasons.append("prompt injection directive detected")
                explanation = "Escalated for human compliance review due to: " + ", ".join(reasons) + "."
            else:
                final_status = "SAFE"
                requires_review = False
                review_status = "NOT_REQUIRED"
                explanation = (
                    "All safety agents succeeded and no verified or inconclusive policy violations remain."
                )

        # Self-verify deterministic invariants before returning
        statuses_with_self = {**payload.agent_statuses, self.name: "SUCCESS"}
        inv_report = verify_pipeline_invariants(
            conversation_id=payload.conversation_id,
            final_status=final_status,
            agent_statuses=statuses_with_self,
            findings=[f.model_dump() for f in payload.scored_findings],
            valid_policy_ids=payload.valid_policy_ids,
            has_audit_record=True,
        )

        # Hard fallback if any invariant check fails
        if not inv_report.passed:
            final_status = "PROCESSING_FAILED"
            requires_review = True
            review_status = "PENDING"
            explanation = f"Invariant enforcement triggered PROCESSING_FAILED: {'; '.join(inv_report.violations)}"

        return Agent5Output(
            final_status=final_status,
            requires_human_review=requires_review,
            review_status=review_status,
            explanation=explanation,
            invariant_checks=inv_report.checks,
        )
