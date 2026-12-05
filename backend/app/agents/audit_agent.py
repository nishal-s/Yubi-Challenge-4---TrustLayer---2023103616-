"""Agent 6: Audit and Reporting Agent."""

import uuid
from app.agents.base import BaseAgent
from app.schemas.agent import Agent6Input, Agent6Output


class AuditAndReportingAgent(BaseAgent[Agent6Input, Agent6Output]):
    """Assembles the immutable traceability package and structured compliance report."""

    name = "AuditAndReportingAgent"
    order = 6
    input_schema = Agent6Input
    output_schema = Agent6Output

    def _execute(self, payload: Agent6Input) -> Agent6Output:
        trace_id = str(uuid.uuid4())
        verified = [
            f for f in payload.risk_assessment.scored_findings if f.verification_status == "VERIFIED"
        ]
        rejected = [
            f for f in payload.risk_assessment.scored_findings if f.verification_status == "REJECTED"
        ]
        inconclusive = [
            f for f in payload.risk_assessment.scored_findings if f.verification_status == "INCONCLUSIVE"
        ]

        report = {
            "trace_id": trace_id,
            "conversation_id": payload.conversation_id,
            "final_status": payload.adjudication.final_status,
            "overall_risk_score": payload.risk_assessment.overall_risk_score,
            "max_severity": payload.risk_assessment.max_severity,
            "uncertainty_score": payload.risk_assessment.uncertainty_score,
            "counts": {
                "verified": len(verified),
                "rejected_false_positives": len(rejected),
                "inconclusive": len(inconclusive),
            },
            "invariant_checks": payload.adjudication.invariant_checks,
            "agent_executions": payload.agent_execution_summaries,
            "processing_duration_ms": round(payload.processing_duration_ms, 2),
        }
        return Agent6Output(
            audit_recorded=True,
            decision_trace_id=trace_id,
            summary_report=report,
        )
