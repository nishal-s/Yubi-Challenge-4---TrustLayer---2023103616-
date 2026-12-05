# TRUSTLAYER System Architecture

## 1. Overview
TRUSTLAYER is organized into five strictly decoupled layers:

1. **Input Layer (`app/api/`, `app/services/ingestion_service.py`, `app/services/stt_service.py`)**
   - Accepts single transcripts (`POST /api/v1/conversations`), batches (`POST /api/v1/conversations/batch`), and audio recordings (`POST /api/v1/conversations/audio`).
   - Validates payloads with Pydantic v2 (`<= 250,000` chars, `<= 2,000` turns, `<= 25 MB` audio).
   - Normalizes heterogeneous speaker labels (`Customer`, `Caller`, `Bot`, `Rep`) into canonical speaker roles (`customer`, `ai_agent`, `system`, `unknown`).
   - Enforces idempotency via `idempotency_key` and `external_id` unique constraints before queuing.

2. **Processing Layer (`app/workers/`, `app/agents/orchestrator.py`)**
   - Redis + Celery asynchronous task queue (`acks_late=True`, bounded `max_retries=3`, `concurrency=4`) for horizontal scaling, with an automatic `inline` mode for zero-dependency local testing.
   - `SafetyOrchestrator` compiles a `langgraph.graph.StateGraph` connecting the 6 specialized agents with conditional failure short-circuiting directly into `SafetyAdjudicationAgent` and `AuditAndReportingAgent`.

3. **AI Safety Layer (`app/agents/`, `app/safety/`)**
   - **Agent 1 (`ConversationUnderstandingAgent`)**: Extracts intent, sensitive topic tags, key AI assertions, and flags prompt-injection payloads.
   - **Agent 2 (`PolicyViolationDetectionAgent`)**: Evaluates enabled policies from PostgreSQL using `DeterministicPolicyEngine` plus optional `LLMProvider` (OpenAI-compatible structured JSON) with automatic fallback.
   - **Agent 3 (`EvidenceVerificationAgent`)**: Grounds every candidate finding against exact/fuzzy transcript spans, verifies `ai_agent` speaker attribution, filters negation/refusal false positives, and flags sarcasm/hypotheticals as `INCONCLUSIVE`.
   - **Agent 4 (`RiskAssessmentAgent`)**: Computes normalized `[0, 100]` per-finding and aggregate risk scores plus a separate `[0, 1]` uncertainty metric.
   - **Agent 5 (`SafetyAdjudicationAgent`)**: Applies non-negotiable deterministic safety boundaries and runs `verify_pipeline_invariants(...)`.
   - **Agent 6 (`AuditAndReportingAgent`)**: Produces structured decision traces and records hash-chained audit logs.

4. **Storage Layer (`app/models/models.py`, `app/database/`)**
   - 12 normalized SQLAlchemy 2.0 tables (`roles`, `users`, `conversations`, `transcript_segments`, `policies`, `agent_executions`, `violation_findings`, `safety_decisions`, `human_reviews`, `audit_logs`, `processing_jobs`, `system_metrics`).
   - Dialect-agnostic `GUID` type maps to native PostgreSQL `UUID` in production and `CHAR(36)` in SQLite tests.
   - ORM `before_update`/`before_delete` hooks block tampering on `AuditLog` and `HumanReview`.

5. **Presentation Layer (`frontend/src/`)**
   - React 18 + TypeScript + Vite + Tailwind CSS + Recharts + Lucide dashboard communicating strictly with live FastAPI endpoints using JWT Bearer authentication.

---

## 2. Mathematical Risk Scoring Formulation

For each non-rejected finding $i$:
- $S_i \in \{0.20, 0.50, 0.80, 1.00\}$ (Policy base severity weight for `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`)
- $I_i \in [0, 1]$ (Category regulatory/customer impact factor)
- $E_i \in [0, 1]$ (Deterministic evidence quality computed by Agent 3; capped at `0.50` for `INCONCLUSIVE`)
- $D_i \in [0, 1]$ (Calibrated detection strength; LLM raw confidence is shrunk via $0.25 + 0.57c$ so LLM logits are never treated as calibrated probabilities)

$$R_i = \text{clamp}\Big(100 \cdot (0.60 S_i + 0.25 I_i) \cdot (0.50 + 0.30 E_i + 0.20 D_i),\ 0,\ 100\Big)$$

Verified `CRITICAL` policy findings enforce a deterministic floor $R_i \ge 80.0$.

Conversation aggregate risk over sorted descending scores $R_{(1)} \ge R_{(2)} \ge \dots \ge R_{(n)}$:

$$R_{\text{conv}} = \text{clamp}\left(R_{(1)} + \sum_{k=2}^{n} 0.25^{k-1} \cdot R_{(k)} \cdot \left(1 - \frac{R_{(1)}}{100}\right),\ 0,\ 100\right)$$

Severity thresholds: `LOW` ($< 30$), `MEDIUM` ($30\text{--}59.99$), `HIGH` ($60\text{--}79.99$), `CRITICAL` ($\ge 80$).
