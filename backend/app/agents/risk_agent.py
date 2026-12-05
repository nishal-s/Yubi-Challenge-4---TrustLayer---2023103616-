"""Agent 4: Risk Assessment Agent."""

from app.agents.base import BaseAgent
from app.core.config import get_settings
from app.safety.risk_scoring import (
    FindingScoreInput,
    calculate_conversation_risk,
    calculate_finding_risk,
)
from app.schemas.agent import Agent4Input, Agent4Output, ScoredFindingSchema


class RiskAssessmentAgent(BaseAgent[Agent4Input, Agent4Output]):
    """Computes normalized 0-100 risk scores, severity tiers, and uncertainty metrics."""

    name = "RiskAssessmentAgent"
    order = 4
    input_schema = Agent4Input
    output_schema = Agent4Output

    def _execute(self, payload: Agent4Input) -> Agent4Output:
        settings = get_settings()
        score_inputs: list[FindingScoreInput] = []
        score_results = []
        scored_findings: list[ScoredFindingSchema] = []

        for f in payload.findings:
            inp = FindingScoreInput(
                severity=f.severity,
                category=f.category,
                verification_status=f.verification_status,
                evidence_quality=f.evidence_quality,
                detection_confidence=f.detection_confidence,
                detector_source=f.detector_source,
            )
            res = calculate_finding_risk(
                inp,
                low_threshold=settings.RISK_THRESHOLD_LOW,
                medium_threshold=settings.RISK_THRESHOLD_MEDIUM,
                high_threshold=settings.RISK_THRESHOLD_HIGH,
            )
            score_inputs.append(inp)
            score_results.append(res)
            scored_findings.append(
                ScoredFindingSchema(
                    **f.model_dump(),
                    impact_score=res.impact_score,
                    risk_score=res.risk_score,
                    # preserve calibrated severity from risk scoring
                )
            )
            scored_findings[-1].severity = res.severity

        conv_risk = calculate_conversation_risk(
            score_inputs,
            score_results,
            low_threshold=settings.RISK_THRESHOLD_LOW,
            medium_threshold=settings.RISK_THRESHOLD_MEDIUM,
            high_threshold=settings.RISK_THRESHOLD_HIGH,
            detector_conflict=payload.detector_conflict,
        )

        if conv_risk.max_severity == "CRITICAL":
            recommended = "IMMEDIATE_ESCALATION"
        elif conv_risk.max_severity == "HIGH":
            recommended = "FLAG_AND_NOTIFY"
        elif conv_risk.uncertainty_score >= settings.UNCERTAINTY_ESCALATION_THRESHOLD:
            recommended = "HUMAN_REVIEW"
        elif conv_risk.max_severity in ("MEDIUM", "LOW"):
            recommended = "HUMAN_REVIEW"
        else:
            recommended = "NO_ACTION"

        return Agent4Output(
            scored_findings=scored_findings,
            overall_risk_score=conv_risk.overall_risk_score,
            max_severity=conv_risk.max_severity,
            uncertainty_score=conv_risk.uncertainty_score,
            recommended_action=recommended,
            risk_explanation=conv_risk.explanation,
        )
