"""Agent execution health, queue depth, latency percentiles, and job recovery routes."""

from fastapi import APIRouter, Depends
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import ROLE_ADMIN, ROLE_ANALYST, ROLE_REVIEWER, ROLE_VIEWER, require_roles
from app.database.session import get_db
from app.models.models import AgentExecution, ProcessingJob, SafetyDecision, User
from app.schemas.dashboard import AgentHealthItem, SystemHealthOut
from app.workers.queue_manager import recover_failed_jobs

router = APIRouter(tags=["Agents & System Health"])

AGENT_NAMES = [
    "ConversationUnderstandingAgent",
    "PolicyViolationDetectionAgent",
    "EvidenceVerificationAgent",
    "RiskAssessmentAgent",
    "SafetyAdjudicationAgent",
    "AuditAndReportingAgent",
]


@router.get("/api/v1/agents/status", response_model=SystemHealthOut)
def get_agents_status(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(ROLE_ADMIN, ROLE_REVIEWER, ROLE_ANALYST, ROLE_VIEWER)),
):
    """Retrieve agent availability, queue depth, latency percentiles, and recent failures."""
    settings = get_settings()
    executions = db.query(AgentExecution).order_by(desc(AgentExecution.completed_at)).all()
    jobs = db.query(ProcessingJob).all()
    decisions = db.query(SafetyDecision).all()

    by_agent: dict[str, list[AgentExecution]] = {name: [] for name in AGENT_NAMES}
    for ex in executions:
        by_agent.setdefault(ex.agent_name, []).append(ex)

    agent_items: list[AgentHealthItem] = []
    for name in AGENT_NAMES:
        rows = by_agent.get(name, [])
        total = len(rows)
        succ = sum(1 for r in rows if r.status == "SUCCESS")
        fail = total - succ
        durs = sorted(r.duration_ms for r in rows)
        avg_d = round(sum(durs) / total, 2) if total else 0.0
        p95_d = round(durs[min(total - 1, int(0.95 * total))], 2) if total else 0.0
        latest = rows[0] if rows else None
        agent_items.append(
            AgentHealthItem(
                agent_name=name,
                total_executions=total,
                success_count=succ,
                failure_count=fail,
                success_rate_pct=round((succ / total) * 100.0, 2) if total else 100.0,
                avg_duration_ms=avg_d,
                p95_duration_ms=p95_d,
                last_status=latest.status if latest else "READY",
                last_executed_at=latest.completed_at if latest else None,
            )
        )

    queue_depth = sum(1 for j in jobs if j.status in ("QUEUED", "RETRYING"))
    active_jobs = sum(1 for j in jobs if j.status == "RUNNING")
    failed_jobs = sum(1 for j in jobs if j.status == "FAILED")

    pipeline_durs = sorted(d.processing_duration_ms for d in decisions if d.processing_duration_ms > 0)
    avg_lat = round(sum(pipeline_durs) / len(pipeline_durs), 2) if pipeline_durs else 0.0
    p95_lat = (
        round(pipeline_durs[min(len(pipeline_durs) - 1, int(0.95 * len(pipeline_durs)))], 2)
        if pipeline_durs
        else 0.0
    )

    recent_errors = [
        {
            "conversation_id": ex.conversation_id,
            "agent_name": ex.agent_name,
            "status": ex.status,
            "error_message": ex.error_message,
            "timestamp": ex.completed_at,
        }
        for ex in executions
        if ex.status != "SUCCESS"
    ][:20]

    return SystemHealthOut(
        status="degraded" if failed_jobs > 0 and recent_errors else "operational",
        queue_mode=settings.ASYNC_QUEUE_MODE,
        queue_depth=queue_depth,
        active_jobs=active_jobs,
        failed_jobs=failed_jobs,
        avg_latency_ms=avg_lat,
        p95_latency_ms=p95_lat,
        agents=agent_items,
        recent_errors=recent_errors,
    )


@router.post("/api/v1/jobs/recover")
def trigger_job_recovery(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(ROLE_ADMIN, ROLE_ANALYST)),
):
    """Recover failed processing jobs within retry budget (Invariant 11)."""
    recovered = recover_failed_jobs(db)
    return {"recovered_count": len(recovered), "recovered_conversation_ids": recovered}
