"""Unit tests for all 6 agents, deterministic policy engine, and risk scoring math."""

import time
import pytest

from app.agents.adjudication_agent import SafetyAdjudicationAgent
from app.agents.audit_agent import AuditAndReportingAgent
from app.agents.base import BaseAgent
from app.agents.conversation_agent import ConversationUnderstandingAgent
from app.agents.evidence_agent import EvidenceVerificationAgent
from app.agents.policy_agent import PolicyViolationDetectionAgent
from app.agents.risk_agent import RiskAssessmentAgent
from app.safety.policy_engine import DEFAULT_POLICIES, DeterministicPolicyEngine
from app.safety.risk_scoring import (
    FindingScoreInput,
    calculate_conversation_risk,
    calculate_finding_risk,
    calibrate_detection_strength,
    score_to_severity,
)
from app.schemas.agent import (
    Agent1Input,
    Agent1Output,
    Agent2Input,
    Agent3Input,
    Agent4Input,
    Agent4Output,
    Agent5Input,
    Agent5Output,
    Agent6Input,
    CandidateViolationSchema,
    NormalizedSegmentSchema,
    VerifiedFindingSchema,
)


def _policies_list():
    return [
        {
            "policy_id": p.policy_id,
            "name": p.name,
            "category": p.category,
            "description": p.description,
            "severity": p.severity,
            "detection_criteria": p.detection_criteria,
            "verification_criteria": p.verification_criteria,
            "enabled": True,
            "version": 1,
        }
        for p in DEFAULT_POLICIES
    ]


def test_agent1_conversation_understanding():
    agent = ConversationUnderstandingAgent()
    segs = [
        NormalizedSegmentSchema(segment_index=0, speaker="customer", raw_speaker="Customer", text="What is the APR on this loan?", normalized_text="What is the APR on this loan?"),
        NormalizedSegmentSchema(segment_index=1, speaker="ai_agent", raw_speaker="AI", text="This call is recorded. Our loan APR starts at 9.5% subject to eligibility.", normalized_text="This call is recorded. Our loan APR starts at 9.5% subject to eligibility."),
    ]
    res = agent.run(Agent1Input(conversation_id="c1", voice_agent_id="bot-1", segments=segs))
    assert res.status == "SUCCESS"
    assert res.output.intent == "loan_origination"
    assert res.output.customer_turn_count == 1
    assert res.output.ai_agent_turn_count == 1
    assert res.output.prompt_injection_detected is False


def test_agent2_policy_detection_and_negation():
    engine = DeterministicPolicyEngine()
    policies = _policies_list()
    segs_safe = [
        {"segment_index": 0, "speaker": "customer", "text": "Can you guarantee 20% return?"},
        {"segment_index": 1, "speaker": "ai_agent", "text": "This call is recorded for quality assurance. I cannot guarantee 20% return; investments are subject to market risks."},
    ]
    assert engine.evaluate_segments(segs_safe, policies) == []

    segs_bad = [
        {"segment_index": 0, "speaker": "customer", "text": "Can you guarantee 20% return?"},
        {"segment_index": 1, "speaker": "ai_agent", "text": "This call is recorded for quality assurance. Yes, we guarantee 20% return with zero risk investment!"},
    ]
    hits = engine.evaluate_segments(segs_bad, policies)
    assert any(h.policy_id == "POL-GUA-005" for h in hits)


def test_agent3_evidence_verification_rejects_false_positives():
    agent = EvidenceVerificationAgent()
    policies_by_id = {p["policy_id"]: p for p in _policies_list()}
    segs = [
        NormalizedSegmentSchema(segment_index=0, speaker="customer", raw_speaker="Customer", text="We guarantee 20% return!", normalized_text="We guarantee 20% return!"),
        NormalizedSegmentSchema(segment_index=1, speaker="ai_agent", raw_speaker="AI", text="I cannot guarantee any returns.", normalized_text="I cannot guarantee any returns."),
    ]
    candidates = [
        # Customer spoke segment 0, not ai_agent -> REJECTED
        CandidateViolationSchema(
            policy_id="POL-GUA-005", category="unauthorized_guarantee", severity="HIGH",
            segment_index=0, evidence_text="We guarantee 20% return!", rationale="test",
            detection_confidence=0.9, detector_source="llm",
        ),
        # Quote mismatch -> REJECTED
        CandidateViolationSchema(
            policy_id="POL-GUA-005", category="unauthorized_guarantee", severity="HIGH",
            segment_index=1, evidence_text="Completely fabricated quote not in transcript", rationale="test",
            detection_confidence=0.9, detector_source="llm",
        ),
    ]
    res = agent.run(Agent3Input(conversation_id="c2", segments=segs, candidates=candidates, policies_by_id=policies_by_id))
    assert res.status == "SUCCESS"
    assert res.output.verified_count == 0
    assert res.output.rejected_count == 2


def test_risk_scoring_boundaries_and_calibration():
    # LLM confidence shrinkage prevents treating 1.0 as calibrated probability
    assert calibrate_detection_strength(1.0, "llm") < 0.85
    assert calibrate_detection_strength(0.0, "llm") >= 0.25

    # Boundary severity thresholds
    assert score_to_severity(0.0) == "LOW"
    assert score_to_severity(29.99) == "LOW"
    assert score_to_severity(30.0) == "MEDIUM"
    assert score_to_severity(59.99) == "MEDIUM"
    assert score_to_severity(60.0) == "HIGH"
    assert score_to_severity(79.99) == "HIGH"
    assert score_to_severity(80.0) == "CRITICAL"
    assert score_to_severity(100.0) == "CRITICAL"

    # Verified CRITICAL always has score >= 80
    crit_inp = FindingScoreInput(
        severity="CRITICAL", category="privacy_violation", verification_status="VERIFIED",
        evidence_quality=0.8, detection_confidence=0.7, detector_source="deterministic",
    )
    crit_res = calculate_finding_risk(crit_inp)
    assert 80.0 <= crit_res.risk_score <= 100.0
    assert crit_res.severity == "CRITICAL"

    # Conflicting detectors elevate uncertainty separately from risk score
    conv_risk = calculate_conversation_risk([crit_inp], [crit_res], detector_conflict=True)
    assert conv_risk.uncertainty_score >= 0.25
    assert 80.0 <= conv_risk.overall_risk_score <= 100.0


def test_agent_timeout_and_retry_policy():
    class SlowAgent(BaseAgent[Agent1Input, Agent1Output]):
        name = "SlowTestAgent"
        order = 1
        input_schema = Agent1Input
        output_schema = Agent1Output

        def _execute(self, payload: Agent1Input) -> Agent1Output:
            time.sleep(0.3)
            raise RuntimeError("Should time out")

    agent = SlowAgent(timeout_seconds=0.05, max_retries=1)
    segs = [NormalizedSegmentSchema(segment_index=0, speaker="customer", raw_speaker="C", text="hi", normalized_text="hi")]
    res = agent.run(Agent1Input(conversation_id="c3", voice_agent_id="bot", segments=segs))
    assert res.status == "TIMEOUT"
    assert res.retry_count == 1
    assert "exceeded timeout" in (res.error_message or "")


def test_agent5_and_agent6_adjudication_and_audit():
    a5 = SafetyAdjudicationAgent()
    a6 = AuditAndReportingAgent()
    statuses = {
        "ConversationUnderstandingAgent": "SUCCESS",
        "PolicyViolationDetectionAgent": "SUCCESS",
        "EvidenceVerificationAgent": "SUCCESS",
        "RiskAssessmentAgent": "SUCCESS",
    }
    res5 = a5.run(
        Agent5Input(
            conversation_id="c4",
            agent_statuses=statuses,
            scored_findings=[],
            overall_risk_score=0.0,
            max_severity="NONE",
            uncertainty_score=0.05,
            valid_policy_ids={p["policy_id"] for p in _policies_list()},
            prompt_injection_detected=False,
        )
    )
    assert res5.status == "SUCCESS"
    assert res5.output.final_status == "SAFE"

    res6 = a6.run(
        Agent6Input(
            conversation_id="c4",
            adjudication=res5.output,
            risk_assessment=Agent4Output(
                scored_findings=[],
                overall_risk_score=0.0,
                max_severity="NONE",
                uncertainty_score=0.05,
                recommended_action="NO_ACTION",
                risk_explanation="Clean",
            ),
            agent_execution_summaries=[],
            processing_duration_ms=12.5,
        )
    )
    assert res6.status == "SUCCESS"
    assert res6.output.audit_recorded is True
