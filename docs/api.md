# TRUSTLAYER REST API Reference

Base URL: `http://localhost:8000`  
Interactive OpenAPI / Swagger UI: `http://localhost:8000/docs`

All `/api/v1/*` endpoints (except `/api/v1/auth/login`) require `Authorization: Bearer <jwt>` and return `X-Correlation-ID` and `X-RateLimit-Remaining` headers.

## Health & Auth
- `GET /health` — Application liveness check.
- `GET /ready` — Database connectivity readiness probe (`SELECT 1`).
- `POST /api/v1/auth/login` — Authenticate `{email, password}` -> JWT token + profile.
- `GET /api/v1/auth/me` — Current authenticated user profile.

## Conversation & Audio Ingestion
- `POST /api/v1/conversations` — Submit a single transcript (`string` or `TranscriptTurnInput[]`), optional `idempotency_key` & `external_id`. Roles: `admin`, `analyst`, `reviewer`.
- `POST /api/v1/conversations/batch` — Submit up to 200 conversations with per-item deduplication. Roles: `admin`, `analyst`.
- `POST /api/v1/conversations/audio` — Multipart upload (`.wav`, `.mp3`, `.m4a`, `.ogg`, `.flac`, `.webm`, max 25 MB) with Whisper-compatible STT transcription.
- `POST /api/v1/conversations/{id}/analyze?force=false` — Trigger or retry 6-agent pipeline analysis.
- `GET /api/v1/conversations` — Paginated list with filters: `safety_status`, `severity`, `category`, `voice_agent_id`, `date_from`, `date_to`, `search`.
- `GET /api/v1/conversations/{id}` — Full transcript, findings, 6 agent executions, safety decision, and human reviews.

## Monitoring, Policies, Reviews & Reports
- `GET /api/v1/dashboard/summary` — Live KPIs, volume trends, category/severity distributions, agent performance.
- `GET /api/v1/violations` — Filterable violation findings with transcript evidence & risk scores.
- `GET /api/v1/policies` — List all policies.
- `POST /api/v1/policies` — Create policy (`admin` only, audited).
- `PATCH /api/v1/policies/{policy_id}` — Update/enable/disable policy, increments version (`admin` only, audited).
- `GET /api/v1/policies/{policy_id}/versions` — Audit version history of a policy.
- `GET /api/v1/reviews/pending` — Flagged/escalated conversations awaiting or undergoing review.
- `POST /api/v1/reviews/{id}` — Append human review (`CONFIRM_VIOLATION`, `REJECT_FINDING`, `REQUEST_INVESTIGATION`) (`admin`, `reviewer` only).
- `GET /api/v1/agents/status` — Agent execution stats, queue depth, P95 latency, recent errors.
- `POST /api/v1/jobs/recover` — Retry failed processing jobs within attempt limits (`admin`, `analyst`).
- `GET /api/v1/audit-logs` — Paginated append-only hash-chained audit logs (`admin`, `reviewer`, `analyst`).
- `GET /api/v1/reports` — Structured compliance summary report.
- `GET /api/v1/reports/export` — Download CSV compliance report.
