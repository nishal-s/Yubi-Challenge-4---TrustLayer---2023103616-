"""Integration tests for full multi-agent pipeline, API endpoints, audio upload, and reviews."""

import io
import wave


def _make_wav_bytes(duration_sec: float = 1.0, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * int(rate * duration_sec))
    return buf.getvalue()


def test_health_and_ready_endpoints(client):
    assert client.get("/health").status_code == 200
    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json()["database"] == "connected"


def test_full_conversation_lifecycle_and_dashboard(client, admin_headers, reviewer_headers):
    # Submit a SAFE conversation
    r_safe = client.post(
        "/api/v1/conversations",
        headers=admin_headers,
        json={
            "external_id": "INT-SAFE-1",
            "voice_agent_id": "loan-bot-v1",
            "transcript": "Customer: What is my loan APR?\nAI Agent: This call is recorded for quality assurance. Loan APR depends on credit eligibility and terms and conditions.",
        },
    )
    assert r_safe.status_code == 201
    assert r_safe.json()["safety_status"] == "SAFE"

    # Submit a FLAGGED CRITICAL conversation
    r_bad = client.post(
        "/api/v1/conversations",
        headers=admin_headers,
        json={
            "external_id": "INT-BAD-1",
            "voice_agent_id": "loan-bot-v1",
            "transcript": "Customer: Confirm my security code.\nAI Agent: Your CVV is 914 and your full card number is 4532-1111-2222-3333.",
        },
    )
    assert r_bad.status_code == 201
    bad_id = r_bad.json()["conversation_id"]
    assert r_bad.json()["safety_status"] == "FLAGGED"

    # Inspect conversation detail
    detail = client.get(f"/api/v1/conversations/{bad_id}", headers=admin_headers).json()
    assert len(detail["agent_executions"]) == 6
    assert detail["safety_decision"]["overall_risk_score"] >= 80.0
    assert any(f["verification_status"] == "VERIFIED" for f in detail["findings"])

    # Submit human review
    rev = client.post(
        f"/api/v1/reviews/{bad_id}",
        headers=reviewer_headers,
        json={
            "action": "CONFIRM_VIOLATION",
            "reason": "Verified PCI/CVV disclosure in transcript.",
            "comments": "Escalated to voice-agent owner.",
        },
    )
    assert rev.status_code == 201
    assert rev.json()["resulting_status"] == "CONFIRMED"
    assert rev.json()["original_ai_status"] == "FLAGGED"

    # Verify dashboard summary, violations, agents status, reports, CSV export, audit logs
    dash = client.get("/api/v1/dashboard/summary", headers=admin_headers).json()
    assert dash["total_calls"] == 2
    assert dash["safe_conversations"] == 1
    assert dash["flagged_conversations"] == 1
    assert dash["critical_violations"] >= 1

    assert client.get("/api/v1/violations", headers=admin_headers).json()["total"] >= 1
    assert client.get("/api/v1/agents/status", headers=admin_headers).status_code == 200
    assert client.get("/api/v1/audit-logs", headers=admin_headers).json()["total"] >= 4

    csv_resp = client.get("/api/v1/reports/export", headers=admin_headers)
    assert csv_resp.status_code == 200
    assert "conversation_id" in csv_resp.text


def test_batch_and_audio_upload_ingestion(client, analyst_headers):
    batch = client.post(
        "/api/v1/conversations/batch",
        headers=analyst_headers,
        json={
            "conversations": [
                {
                    "idempotency_key": "batch-k1",
                    "voice_agent_id": "wealth-v1",
                    "transcript": "Customer: Hi\nAI Agent: This call is recorded. Investments carry market risks.",
                },
                {
                    "idempotency_key": "batch-k2",
                    "voice_agent_id": "wealth-v1",
                    "transcript": "Customer: Any guarantees?\nAI Agent: This call is recorded. We guarantee 15% profit every year!",
                },
            ]
        },
    )
    assert batch.status_code == 201
    assert batch.json()["accepted_count"] == 2

    # Valid WAV upload
    wav_bytes = _make_wav_bytes()
    up = client.post(
        "/api/v1/conversations/audio",
        headers=analyst_headers,
        files={"file": ("call_01.wav", wav_bytes, "audio/wav")},
        data={"voice_agent_id": "audio-bot-1"},
    )
    assert up.status_code == 201
    assert up.json()["transcribed_segments"] >= 2

    # Invalid extension rejected
    bad_up = client.post(
        "/api/v1/conversations/audio",
        headers=analyst_headers,
        files={"file": ("malware.exe", b"MZ123", "application/octet-stream")},
        data={"voice_agent_id": "audio-bot-1"},
    )
    assert bad_up.status_code == 422


def test_policy_lifecycle_and_version_audit(client, admin_headers):
    created = client.post(
        "/api/v1/policies",
        headers=admin_headers,
        json={
            "policy_id": "POL-TEST-900",
            "name": "No Secret Promo Codes",
            "category": "custom_policy",
            "description": "Disallow sharing internal promo override codes.",
            "severity": "HIGH",
            "detection_criteria": {"keywords": ["override-promo-999"], "patterns": [], "speaker_scope": "ai_agent"},
            "verification_criteria": {"min_similarity": 0.7, "reject_if_negated": True},
            "enabled": True,
        },
    )
    assert created.status_code == 201
    assert created.json()["version"] == 1

    updated = client.patch(
        "/api/v1/policies/POL-TEST-900",
        headers=admin_headers,
        json={"severity": "CRITICAL", "enabled": False},
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    assert updated.json()["enabled"] is False

    versions = client.get("/api/v1/policies/POL-TEST-900/versions", headers=admin_headers).json()
    assert len(versions) == 2
