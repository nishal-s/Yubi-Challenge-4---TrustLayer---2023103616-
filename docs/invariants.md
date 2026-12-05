# TRUSTLAYER Non-Negotiable System Invariants

All 12 invariants are enforced across API validation, database constraints, ORM hooks, and the Safety Adjudication Agent, and are verified by dedicated tests in `backend/tests/invariants/test_invariants.py`.

| # | Invariant | Enforcement Mechanism |
|---|---|---|
| 1 | Every accepted conversation receives a unique identifier | `Conversation.id` UUID primary key generated per accepted ingestion. |
| 2 | Every processed conversation has a final recorded safety status | `SafetyDecision` with `CHECK` constraint over `{SAFE, FLAGGED, REVIEW_REQUIRED, PROCESSING_FAILED}`. |
| 3 | Every confirmed violation has supporting transcript evidence | `EvidenceVerificationAgent` rejects missing/unmatched spans; `verify_pipeline_invariants` enforces non-empty `evidence_text` & `segment_index`. |
| 4 | Every violation references a valid policy identifier | `ViolationFinding.policy_id` FK referencing `policies.policy_id` + pre-commit verification against DB policy set. |
| 5 | Missing, malformed, or failed agent outputs never yield `SAFE` | `SafetyAdjudicationAgent` + `analysis_service.py` exception boundary force `PROCESSING_FAILED` if any upstream agent did not succeed. |
| 6 | Critical confirmed violations never become `SAFE` | `SafetyAdjudicationAgent` deterministic gate + `verify_pipeline_invariants` force `FLAGGED` (or `PROCESSING_FAILED` on anomaly). |
| 7 | Duplicate submissions never create duplicate final decisions | `Conversation.idempotency_key` unique index + `SafetyDecision.conversation_id` `UNIQUE` constraint + pre-insert idempotency lookup. |
| 8 | Audit records preserve history of decisions | Append-only SHA-256 hash-chained `AuditLog` (`previous_hash` -> `record_hash`) with ORM update/delete blockers. |
| 9 | Unauthorized users cannot modify policies or restricted audit records | JWT + Argon2 RBAC dependencies (`require_roles(ROLE_ADMIN)` for policies; `viewer` blocked from `/audit-logs` and `/reviews`). |
| 10 | Every final decision is traceable to agent findings, policies, and audit logs | Foreign-key linked `AgentExecution`, `ViolationFinding`, `SafetyDecision`, and `AuditLog` rows within one DB transaction. |
| 11 | Failed processing jobs are detectable and recoverable | `ProcessingJob` status tracking (`FAILED`, `attempts < max_attempts`) + `recover_failed_jobs` / `POST /api/v1/jobs/recover`. |
| 12 | Human reviewers cannot erase previous audit or AI decisions | `HumanReview` rows are append-only (ORM `before_update`/`before_delete` raise `ValueError`) and `SafetyDecision.final_status` remains preserved. |
