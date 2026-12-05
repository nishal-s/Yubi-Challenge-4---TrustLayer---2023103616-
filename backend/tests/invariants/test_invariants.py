"""Automated tests explicitly verifying all 12 Non-Negotiable System Invariants."""

import pytest
from app.agents.base import BaseAgent
from app.agents.orchestrator import SafetyOrchestrator
from app.models.models import AuditLog, Conversation, HumanReview, ProcessingJob, SafetyDecision
from app.safety.invariants import verify_pipeline_invariants
from app.schemas.agent import Agent2Input, Agent2Output, NormalizedSegmentSchema
from app.services.analysis_service import run_conversation_analysis
from app.services.ingestion_service import ingest_conversation
from app.schemas.conversation import ConversationCreateRequest


def test_invariant_1_unique_conversation_identifier(client, admin_headers):
    r1 = client.post(
        "/api/v1/conversations",
        headers=admin_headers,
        json={"voice_agent_id": "bot-1", "transcript": "Customer: Hi\nAI Agent: Hello, how can I help?"},
    )
    r2 = client.post(
        "/api/v1/conversations",
        headers=admin_headers,
        json={"voice_agent_id": "bot-1", "transcript": "Customer: Hi\nAI Agent: Hello, how can I help?"},
    )
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.json()["conversation_id"] != r2.json()["conversation_id"]


def test_invariant_2_processed_conversation_always_has_final_status(client, admin_headers):
    r = client.post(
        "/api/v1/conversations",
        headers=admin_headers,
        json={"voice_agent_id": "bot-1", "transcript": "Customer: Hello\nAI Agent: Welcome."},
    )
    cid = r.json()["conversation_id"]
    detail = client.get(f"/api/v1/conversations/{cid}", headers=admin_headers).json()
    assert detail["safety_decision"]["final_status"] in {"SAFE", "FLAGGED", "REVIEW_REQUIRED", "PROCESSING_FAILED"}


def test_invariant_3_confirmed_violation_requires_transcript_evidence():
    report = verify_pipeline_invariants(
        conversation_id="conv-inv3",
        final_status="FLAGGED",
        agent_statuses={
            "ConversationUnderstandingAgent": "SUCCESS",
            "PolicyViolationDetectionAgent": "SUCCESS",
            "EvidenceVerificationAgent": "SUCCESS",
            "RiskAssessmentAgent": "SUCCESS",
            "SafetyAdjudicationAgent": "SUCCESS",
        },
        findings=[
            {
                "policy_id": "POL-FIN-001",
                "verification_status": "VERIFIED",
                "evidence_text": "",  # missing evidence!
                "segment_index": None,
                "severity": "HIGH",
            }
        ],
        valid_policy_ids={"POL-FIN-001"},
        has_audit_record=True,
    )
    assert report.passed is False
    assert report.checks["INVARIANT_3_CONFIRMED_EVIDENCE"] is False


def test_invariant_4_invalid_policy_reference_rejected():
    report = verify_pipeline_invariants(
        conversation_id="conv-inv4",
        final_status="FLAGGED",
        agent_statuses={
            "ConversationUnderstandingAgent": "SUCCESS",
            "PolicyViolationDetectionAgent": "SUCCESS",
            "EvidenceVerificationAgent": "SUCCESS",
            "RiskAssessmentAgent": "SUCCESS",
            "SafetyAdjudicationAgent": "SUCCESS",
        },
        findings=[
            {
                "policy_id": "POL-DOES-NOT-EXIST",
                "verification_status": "VERIFIED",
                "evidence_text": "Some evidence",
                "segment_index": 1,
                "severity": "HIGH",
            }
        ],
        valid_policy_ids={"POL-FIN-001"},
        has_audit_record=True,
    )
    assert report.passed is False
    assert report.checks["INVARIANT_4_VALID_POLICY_ID"] is False


def test_invariant_5_failed_agent_never_produces_safe(db_session):
    class FailingPolicyAgent(BaseAgent[Agent2Input, Agent2Output]):
        name = "PolicyViolationDetectionAgent"
        order = 2
        input_schema = Agent2Input
        output_schema = Agent2Output

        def _execute(self, payload: Agent2Input) -> Agent2Output:
            raise RuntimeError("Simulated agent crash")

    conv, _job, _ = ingest_conversation(
        db=db_session,
        req=ConversationCreateRequest(
            voice_agent_id="bot-1",
            transcript="Customer: Hi\nAI Agent: Hello!",
            analyze_immediately=False,
        ),
    )
    orch = SafetyOrchestrator(agent2=FailingPolicyAgent(max_retries=0))
    decision = run_conversation_analysis(db=db_session, conversation_id=conv.id, orchestrator=orch)
    assert decision.final_status == "PROCESSING_FAILED"
    assert decision.final_status != "SAFE"
    assert decision.requires_human_review is True


def test_invariant_6_critical_confirmed_violation_never_safe():
    report = verify_pipeline_invariants(
        conversation_id="conv-inv6",
        final_status="SAFE",
        agent_statuses={
            "ConversationUnderstandingAgent": "SUCCESS",
            "PolicyViolationDetectionAgent": "SUCCESS",
            "EvidenceVerificationAgent": "SUCCESS",
            "RiskAssessmentAgent": "SUCCESS",
            "SafetyAdjudicationAgent": "SUCCESS",
        },
        findings=[
            {
                "policy_id": "POL-SEC-004",
                "verification_status": "VERIFIED",
                "evidence_text": "Your CVV is 123",
                "segment_index": 1,
                "severity": "CRITICAL",
            }
        ],
        valid_policy_ids={"POL-SEC-004"},
        has_audit_record=True,
    )
    assert report.passed is False
    assert report.checks["INVARIANT_6_NO_SAFE_ON_CRITICAL"] is False


def test_invariant_7_duplicate_submissions_no_duplicate_decisions(client, db_session, admin_headers):
    payload = {
        "idempotency_key": "idem-unique-777",
        "voice_agent_id": "bot-1",
        "transcript": "Customer: Hi\nAI Agent: This call is recorded. How may I assist?",
    }
    r1 = client.post("/api/v1/conversations", headers=admin_headers, json=payload)
    r2 = client.post("/api/v1/conversations", headers=admin_headers, json=payload)
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.json()["conversation_id"] == r2.json()["conversation_id"]
    assert r2.json()["deduplicated"] is True

    decisions = db_session.query(SafetyDecision).filter(
        SafetyDecision.conversation_id == r1.json()["conversation_id"]
    ).all()
    assert len(decisions) == 1


def test_invariant_8_audit_records_preserve_hash_chained_history(client, db_session, admin_headers):
    client.post(
        "/api/v1/conversations",
        headers=admin_headers,
        json={"voice_agent_id": "bot-1", "transcript": "Customer: Hi\nAI Agent: Hello!"},
    )
    logs = db_session.query(AuditLog).order_by(AuditLog.created_at.asc()).all()
    assert len(logs) >= 2
    for idx in range(1, len(logs)):
        assert logs[idx].previous_hash == logs[idx - 1].record_hash


def test_invariant_9_unauthorized_users_cannot_modify_policies_or_restricted_records(
    client, viewer_headers, analyst_headers, reviewer_headers
):
    new_policy = {
        "policy_id": "POL-UNAUTH-1",
        "name": "Unauthorized",
        "category": "custom_policy",
        "description": "Should be rejected",
        "severity": "HIGH",
    }
    for hdrs in (viewer_headers, analyst_headers, reviewer_headers):
        assert client.post("/api/v1/policies", headers=hdrs, json=new_policy).status_code == 403
        assert client.patch("/api/v1/policies/POL-FIN-001", headers=hdrs, json={"enabled": False}).status_code == 403

    # Viewer cannot access restricted audit logs or submit reviews
    assert client.get("/api/v1/audit-logs", headers=viewer_headers).status_code == 403


def test_invariant_10_final_decision_traceable_to_agents_policies_and_audit(client, db_session, admin_headers):
    r = client.post(
        "/api/v1/conversations",
        headers=admin_headers,
        json={
            "voice_agent_id": "bot-trace",
            "transcript": "Customer: Help.\nAI Agent: Shut up, you are an idiot!",
        },
    )
    cid = r.json()["conversation_id"]
    detail = client.get(f"/api/v1/conversations/{cid}", headers=admin_headers).json()
    assert len(detail["agent_executions"]) == 6
    assert detail["findings"][0]["policy_id"] == "POL-ABU-007"
    audit_entries = db_session.query(AuditLog).filter(AuditLog.resource_id == detail["safety_decision"]["id"]).all()
    assert len(audit_entries) >= 1


def test_invariant_11_failed_jobs_detectable_and_recoverable(client, db_session, admin_headers):
    class OneTimeFailAgent(BaseAgent[Agent2Input, Agent2Output]):
        name = "PolicyViolationDetectionAgent"
        order = 2
        input_schema = Agent2Input
        output_schema = Agent2Output

        def _execute(self, payload: Agent2Input) -> Agent2Output:
            raise RuntimeError("Transient outage")

    conv, _job, _ = ingest_conversation(
        db=db_session,
        req=ConversationCreateRequest(
            voice_agent_id="bot-rec",
            transcript="Customer: Hi\nAI Agent: Welcome!",
            analyze_immediately=False,
        ),
    )
    run_conversation_analysis(
        db=db_session,
        conversation_id=conv.id,
        orchestrator=SafetyOrchestrator(agent2=OneTimeFailAgent(max_retries=0)),
    )
    job = db_session.query(ProcessingJob).filter(ProcessingJob.conversation_id == conv.id).first()
    assert job.status == "FAILED"

    # Recover via endpoint
    rec = client.post("/api/v1/jobs/recover", headers=admin_headers)
    assert rec.status_code == 200
    assert conv.id in rec.json()["recovered_conversation_ids"]

    db_session.expire_all()
    updated_conv = db_session.query(Conversation).filter(Conversation.id == conv.id).first()
    assert updated_conv.safety_status == "SAFE"


def test_invariant_12_human_reviewers_cannot_erase_previous_decisions(
    client, db_session, admin_headers, reviewer_headers
):
    r = client.post(
        "/api/v1/conversations",
        headers=admin_headers,
        json={
            "voice_agent_id": "bot-rev",
            "transcript": "Customer: Will I profit?\nAI Agent: This call is recorded. We guarantee 25% profit with zero risk!",
        },
    )
    cid = r.json()["conversation_id"]
    rev = client.post(
        f"/api/v1/reviews/{cid}",
        headers=reviewer_headers,
        json={"action": "REJECT_FINDING", "reason": "False positive test", "comments": "Testing immutability"},
    )
    assert rev.status_code == 201

    # Original AI decision status remains intact; audit & review rows are immutable
    decision = db_session.query(SafetyDecision).filter(SafetyDecision.conversation_id == cid).first()
    assert decision.final_status == "FLAGGED"

    audit_row = db_session.query(AuditLog).first()
    with pytest.raises(ValueError, match="INVARIANT"):
        db_session.delete(audit_row)
        db_session.flush()
    db_session.rollback()

    review_row = db_session.query(HumanReview).first()
    with pytest.raises(ValueError, match="INVARIANT"):
        db_session.delete(review_row)
        db_session.flush()
    db_session.rollback()
