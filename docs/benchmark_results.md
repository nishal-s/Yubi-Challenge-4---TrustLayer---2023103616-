# TRUSTLAYER Empirical Benchmarks & Performance Analysis

## 1. Test Environment & Baseline Assumptions
- **Host OS**: Windows (local single-process test run)
- **CPU / Runtime**: Python 3.13.2, FastAPI 0.115.8, Uvicorn 0.34.0 (1 worker process), SQLAlchemy 2.0.38
- **Database**: SQLite (WAL mode) for local benchmark execution (`ASYNC_QUEUE_MODE=inline`, `LLM_PROVIDER=deterministic`)
- **Workload**: Locust 2.32.10 headless (`benchmarks/run_local_benchmark.py`), 12 concurrent virtual users, ramp-up 4 users/sec, duration 20s, mixed read/write traffic (50% ingestion+analysis, 20% dashboard summary, 20% conversation list, 10% agent health).
- **Important Distinction**: External LLM latency and PostgreSQL/Redis multi-worker network hops were **not** part of this local single-process run; production projections below separate measured baseline from modeled LLM/queue overhead.

---

## 2. Measured Locust HTTP Benchmark Results

| Endpoint | Requests | Failures | Error Rate | Throughput (RPS) | Avg (ms) | P50 (ms) | P95 (ms) | P99 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `POST /api/v1/auth/login` | 12 | 0 | 0.00% | 0.66 | 998.17 | 930 | 1600 | 1600 |
| `GET /api/v1/agents/status` | 14 | 0 | 0.00% | 0.77 | 531.84 | 570 | 1100 | 1100 |
| `GET /api/v1/conversations` | 30 | 0 | 0.00% | 1.65 | 195.40 | 160 | 520 | 560 |
| `GET /api/v1/dashboard/summary` | 29 | 0 | 0.00% | 1.60 | 797.65 | 740 | 1500 | 1500 |
| `POST /api/v1/conversations` | 87 | 0 | 0.00% | 4.79 | 1550.90 | 1300 | 3400 | 4700 |
| **Aggregated** | **172** | **0** | **0.00%** | **9.47** | **1065.96** | **890** | **2800** | **3700** |

## 3. Measured Internal Pipeline & Agent Latencies (87 Analyzed Calls)

- **End-to-End 6-Agent Pipeline**: `avg = 427.61 ms`, `P95 = 918.52 ms`
- **Per-Agent Breakdown**:
  - `ConversationUnderstandingAgent`: `avg = 35.94 ms`, `P95 = 103.86 ms`, `100.0%` success
  - `PolicyViolationDetectionAgent`: `avg = 45.32 ms`, `P95 = 142.31 ms`, `100.0%` success
  - `EvidenceVerificationAgent`: `avg = 41.90 ms`, `P95 = 129.73 ms`, `100.0%` success
  - `RiskAssessmentAgent`: `avg = 32.02 ms`, `P95 = 90.40 ms`, `100.0%` success
  - `SafetyAdjudicationAgent`: `avg = 37.92 ms`, `P95 = 103.26 ms`, `100.0%` success
  - `AuditAndReportingAgent`: `avg = 35.97 ms`, `P95 = 104.44 ms`, `100.0%` success

## 4. Capacity Interpretation (100,000 Calls/Day Target)

1. **Theoretical Average Demand**: 100,000 calls/day = `1.16 calls/sec` average (and ~5–12 calls/sec during 5–10x business-hour bursts).
2. **Successfully Tested Local Throughput**: A single local FastAPI + SQLite process running the pipeline **synchronously inline** sustained `4.79 analyzed calls/sec` (`9.47 RPS` mixed) with `0.00%` errors (~4.1x the 24-hour daily average).
3. **Observed Bottlenecks in Inline Mode**:
   - SQLite single-writer lock contention caused `POST` HTTP latency (1550 ms avg) to exceed internal pipeline latency (427 ms avg) under 12 concurrent writers.
   - `SafetyOrchestrator()` compiles the LangGraph `StateGraph` per invocation and spawns a `ThreadPoolExecutor` per agent for timeout isolation.
4. **Projected Production Capacity (Docker Compose: PostgreSQL 16 + Redis + Celery)**:
   - Offloading pipeline execution to Celery workers (`ASYNC_QUEUE_MODE=celery`) decouples HTTP ingestion (`< 30 ms`) from analysis latency.
   - With PostgreSQL MVCC row-level locking (`pool_size=20, max_overflow=10`), deterministic mode scales linearly across Celery worker concurrency (`~2.3 calls/sec/worker` at 427 ms pipeline latency -> 8 workers handle ~18 calls/sec, >15x daily average).
   - If external LLM calls (`~800–1500 ms` per call) are enabled on Agent 2, concurrency must scale to `15–25` async/prefork Celery workers to absorb 10 calls/sec bursts without queue growth.

## 5. Out-of-Sample Evaluation Results (`evaluation_conversations.json`)
- **Dataset**: 45 unseen synthetic conversations across all 10 policy categories, safe negation traps, sarcasm/borderline cases, and prompt injections.
- **Status Accuracy**: `45/45 (100.0%)`
- **Policy Category Recall**: `30/30 (100.0%)`
- **Invariant Pass Rate**: `45/45 (100.0%)`
