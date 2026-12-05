# TRUSTLAYER Architecture Diagrams

## End-to-End Processing & Multi-Agent Safety Flow

```mermaid
flowchart LR
    U["Client / Voice Platform"] -->|"Transcript / Batch / Audio"| API["FastAPI Input Layer<br/>Auth + RateLimit + Validation"]
    API -->|"Audio (.wav/.mp3)"| STT["Speech-to-Text Service<br/>(Whisper / Local Fallback)"]
    STT --> NORM["Ingestion & Normalization<br/>Idempotency + SHA-256 Hash"]
    API --> NORM
    NORM -->|"Persist PENDING + Job"| DB[("PostgreSQL / SQLite")]
    NORM -->|"Dispatch Task"| Q["Redis + Celery Queue"]
    Q --> W["Worker Pool"]

    W --> A1["Agent 1: Conversation Understanding<br/>Speaker Split + Intent + Injection Scan"]
    A1 -->|"Success"| A2["Agent 2: Policy Violation Detection<br/>Deterministic Engine + Optional LLM JSON"]
    A2 -->|"Success"| A3["Agent 3: Evidence Verification<br/>Span Match + Negation + Context Check"]
    A3 -->|"Success"| A4["Agent 4: Risk Assessment<br/>Normalized 0-100 Score + Uncertainty"]
    A4 --> A5["Agent 5: Safety Adjudication<br/>Deterministic Invariant Gate"]

    A1 -.->|"Fail / Timeout"| A5
    A2 -.->|"Fail / Timeout"| A5
    A3 -.->|"Fail / Timeout"| A5

    A5 --> A6["Agent 6: Audit & Reporting<br/>Hash-Chained AuditLog + Metrics"]
    A6 --> DB
    DB --> UI["React + TypeScript Dashboard<br/>Explorer, Policy Mgmt, Human Review"]
```

## Database Entity-Relationship Overview

```mermaid
erDiagram
    ROLES ||--o{ USERS : assigns
    CONVERSATIONS ||--o{ TRANSCRIPT_SEGMENTS : contains
    CONVERSATIONS ||--o{ AGENT_EXECUTIONS : records
    CONVERSATIONS ||--o{ VIOLATION_FINDINGS : produces
    CONVERSATIONS ||--|| SAFETY_DECISIONS : finalizes
    CONVERSATIONS ||--o{ PROCESSING_JOBS : tracks
    POLICIES ||--o{ VIOLATION_FINDINGS : referenced_by
    SAFETY_DECISIONS ||--o{ HUMAN_REVIEWS : reviewed_via
    USERS ||--o{ HUMAN_REVIEWS : authored_by
```
