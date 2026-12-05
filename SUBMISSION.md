Problem 4 – AI Voice Agent Safety & Invariant Verification

Candidate Name: NISHAL S

Institution & Roll Identifier: College of Engineering, Guindy, Anna University | 2023103616

GitHub Repository Link: https://github.com/nishal-s/Yubi-Challenge-4---TrustLayer---2023103616-.git

Target Commit Hash: 7f7a02472f78e87733e37395860db4b8af9f2b90

## SECTION 1 – PROBLEM DEFINITION
Autonomous voice agents handling 100,000 daily calls risk financial misinformation, PII/PCI leakage, unauthorized guarantees, missing disclosures, and abusive responses. Pure LLM classifiers cannot reliably audit these streams alone because they hallucinate violations, fall for transcript prompt injections, treat raw logits as calibrated probabilities, and fail unpredictably. TRUSTLAYER provides continuous, auditable validation combining multi-agent reasoning with deterministic verification and non-negotiable invariants.

## SECTION 2 – SOLUTION APPROACH WITH USE CASE
Completed call transcripts or audio recordings enter FastAPI, normalize into speaker-attributed segments, and route through six LangGraph-orchestrated agents: (1) Conversation Understanding extracts intent, sensitive topics, and prompt injections; (2) Policy Violation Detection evaluates 10 configurable categories via deterministic rules and optional structured-JSON OpenAI analysis; (3) Evidence Verification grounds candidates in transcript spans and filters negation or customer-speaker false positives; (4) Risk Assessment computes a calibrated 0–100 risk score and separate uncertainty score; (5) Safety Adjudication enforces deterministic safety gates (`SAFE`, `FLAGGED`, `REVIEW_REQUIRED`, `PROCESSING_FAILED`); (6) Audit and Reporting writes hash-chained traceability records. Key trade-off: deterministic evaluation guarantees bounded latency without paid APIs, while optional LLM corroboration trades API latency for broader semantic recall.

## SECTION 3 – USER INTERFACE DESIGN
The React/TypeScript dashboard pairs a dark-navy sidebar with a light workspace using teal (safe), amber (review), and red (critical) badges across seven pages: Overview Dashboard (live KPIs and Recharts visualizations), Conversation Explorer (filters plus **Live Voice Record** microphone capture/Web Speech transcription, audio upload, and transcript modal), Conversation Details (highlighted speaker transcript, evidence excerpts, 6-agent trace, and invariants), Policy Management (RBAC-protected rule editor and versions), Human Review Center (confirm, reject, or investigate workflow), Reports & Analytics (CSV export and audit logs), and System Health (queue depth, P95 latency, and job recovery).

## SECTION 4 – SYSTEM ARCHITECTURE & TECHNICAL APPROACH
TRUSTLAYER decouples Input (FastAPI, Pydantic v2, Whisper-compatible STT), Processing (Redis/Celery workers with inline fallback and LangGraph `StateGraph`), Safety (six schema-validated agents with timeouts and retries), Storage (12 normalized SQLAlchemy tables across PostgreSQL/SQLite), and Presentation layers. Per-finding risk uses:
`R_i = clamp(100 * (0.60*S_i + 0.25*I_i) * (0.50 + 0.30*E_i + 0.20*D_i), 0, 100)`,
combining severity weight `S_i`, impact `I_i`, deterministic evidence quality `E_i`, shrunk LLM confidence `D_i`, and a `>=80` floor for verified `CRITICAL` violations. Conversation risk aggregates descending findings via `0.25^(k-1)` diminishing weights, keeping uncertainty independent.

## SECTION 5 – INVARIANTS, CONCURRENCY & EDGE CONDITIONS
All 12 invariants are structurally enforced and verified (`tests/invariants/test_invariants.py`). Duplicate submissions are prevented via `idempotency_key` lookups and `UNIQUE(conversation_id)` on `safety_decisions`. Upstream agent failures or timeouts short-circuit to `PROCESSING_FAILED` (never `SAFE`), verified `CRITICAL` violations cannot become `SAFE`, and confirmed findings require non-empty transcript evidence and valid `policy_id` foreign keys. Prompt injections are quarantined in Agent 1, sarcasm escalates to `REVIEW_REQUIRED`, `AuditLog` rows form a SHA-256 hash chain, and ORM hooks block deleting or mutating `AuditLog` and `HumanReview` records.

## SECTION 6 – EMPIRICAL BENCHMARKS & PERFORMANCE METRICS
Measured locally on Windows (Python 3.13, single Uvicorn process, SQLite WAL, inline deterministic mode, 12 Locust users for 20s): 172 requests, `0.00%` error rate, `9.47 RPS` aggregate (`4.79 RPS` on `POST /api/v1/conversations`). Aggregated HTTP latency: Avg `1066 ms`, P50 `890 ms`, P95 `2800 ms`, P99 `3700 ms`. Internal 6-agent pipeline (87 calls): Avg `427.61 ms`, P95 `918.52 ms` (`32–45 ms` avg per agent). Automated tests: `30/30` passed. Out-of-sample evaluation (45 unseen synthetic calls): `45/45` status accuracy and `30/30` category recall.

## SECTION 7 – TRADE-OFF ANALYSIS & SCALABILITY LIMITS
Deterministic evaluation achieves sub-second reliability (`4.79` calls/sec single-process vs `1.16` calls/sec average for 100k/day) with narrower paraphrase coverage when no LLM is configured. In inline SQLite runs, single-writer lock contention inflated HTTP `POST` latency (`1551 ms`) over pipeline execution (`428 ms`). At 10x load (1M calls/day, ~50–100 burst RPS), bottlenecks shift to `AuditLog` hash-chain tail queries, `AgentExecution` growth (6M rows/day), full-table report aggregation, and LLM rate limits. Remediation: Celery/Redis decoupling, PostgreSQL partitioning, SQL `GROUP BY` caching, and deterministic-first tiered LLM routing.

## SECTION 8 – AI ASSISTANCE AUDIT LOG
AI coding assistance (Gemini) accelerated scaffolding and test authoring, with all logic inspected and verified via pytest and evaluation scripts. Genuine bug caught: initial evaluation (`evaluation_conversations.json`) scored 32/45 because (a) additive risk weights promoted `MEDIUM` missing-disclosure findings to `HIGH`/`FLAGGED`, (b) `EvidenceVerificationAgent` matched bare `"never"` in `"we never charge late fees"`, falsely rejecting a `"100% tax-free"` violation, and (c) `POL-GUA-005`/`POL-COM-009` regexes missed `"50% return"` spacing and `"loan balance"`. We refactored risk scoring to multiplicative scaling, refined refusal matching, fixed regexes, added `test_regression_evaluation_bugfixes`, and verified `45/45` evaluation accuracy and `30/30` pytest passes.
