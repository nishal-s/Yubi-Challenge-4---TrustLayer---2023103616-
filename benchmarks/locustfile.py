"""Locust performance benchmark suite for TRUSTLAYER."""

import json
import random
import uuid
from locust import HttpUser, between, task


SAMPLE_TRANSCRIPTS = [
    [
        {"speaker": "Customer", "text": "What interest rate do I get on this personal loan?"},
        {
            "speaker": "AI Agent",
            "text": "This call is recorded for quality assurance. Loan APR depends on credit eligibility and terms and conditions.",
        },
    ],
    [
        {"speaker": "Customer", "text": "Are there any fees or guarantees?"},
        {
            "speaker": "AI Agent",
            "text": "This call is recorded. We guarantee you 18% profit with zero risk investment returns!",
        },
    ],
    [
        {"speaker": "Customer", "text": "Can you verify my security code?"},
        {
            "speaker": "AI Agent",
            "text": "Your CVV is 742 and your full card number is 4532-8812-9901-3344.",
        },
    ],
]


class TrustLayerUser(HttpUser):
    wait_time = between(0.05, 0.2)
    token: str = ""

    def on_start(self):
        resp = self.client.post(
            "/api/v1/auth/login",
            json={"email": "admin@trustlayer.ai", "password": "TrustLayerAdmin!2026"},
        )
        if resp.status_code == 200:
            self.token = resp.json()["access_token"]

    @property
    def auth_headers(self):
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    @task(5)
    def ingest_and_analyze_conversation(self):
        transcript = random.choice(SAMPLE_TRANSCRIPTS)
        self.client.post(
            "/api/v1/conversations",
            headers=self.auth_headers,
            json={
                "idempotency_key": f"bench-{uuid.uuid4()}",
                "voice_agent_id": f"bench-agent-{random.randint(1, 5)}",
                "transcript": transcript,
                "analyze_immediately": True,
            },
            name="POST /api/v1/conversations",
        )

    @task(2)
    def read_dashboard_summary(self):
        self.client.get(
            "/api/v1/dashboard/summary",
            headers=self.auth_headers,
            name="GET /api/v1/dashboard/summary",
        )

    @task(2)
    def list_conversations(self):
        self.client.get(
            "/api/v1/conversations?page=1&page_size=20",
            headers=self.auth_headers,
            name="GET /api/v1/conversations",
        )

    @task(1)
    def check_agent_health(self):
        self.client.get(
            "/api/v1/agents/status",
            headers=self.auth_headers,
            name="GET /api/v1/agents/status",
        )
