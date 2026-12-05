"""Queue dispatcher & failure recovery manager supporting Celery/Redis and inline mode."""

import logging
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_correlation_id
from app.models.models import ProcessingJob
from app.services.analysis_service import run_conversation_analysis

logger = logging.getLogger(__name__)


def dispatch_analysis_job(
    db: Session,
    conversation_id: str,
    job: ProcessingJob,
    force_reanalyze: bool = False,
) -> str:
    """Dispatch conversation analysis to Celery or execute inline based on configuration."""
    settings = get_settings()
    if settings.ASYNC_QUEUE_MODE == "celery":
        try:
            from app.workers.tasks import analyze_conversation_task

            async_res = analyze_conversation_task.delay(
                conversation_id=conversation_id,
                force_reanalyze=force_reanalyze,
                correlation_id=get_correlation_id(),
            )
            job.celery_task_id = async_res.id
            job.status = "QUEUED"
            db.commit()
            return "queued"
        except Exception as exc:
            logger.warning("Celery broker unavailable (%s); executing inline fallback.", exc)

    run_conversation_analysis(
        db=db,
        conversation_id=conversation_id,
        force_reanalyze=force_reanalyze,
    )
    return "inline"


def recover_failed_jobs(db: Session, limit: int = 50) -> list[str]:
    """Detect and recover failed/stuck processing jobs (Invariant 11)."""
    failed_jobs = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.status == "FAILED", ProcessingJob.attempts < ProcessingJob.max_attempts)
        .order_by(ProcessingJob.queued_at.asc())
        .limit(limit)
        .all()
    )
    recovered_ids: list[str] = []
    for job in failed_jobs:
        job.status = "RETRYING"
        db.commit()
        run_conversation_analysis(db=db, conversation_id=job.conversation_id, force_reanalyze=True)
        recovered_ids.append(job.conversation_id)
    return recovered_ids
