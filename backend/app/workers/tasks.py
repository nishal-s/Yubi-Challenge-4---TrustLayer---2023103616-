"""Celery background tasks for asynchronous conversation safety evaluation."""

import logging
from app.core.logging import set_correlation_id
from app.database.session import SessionLocal
from app.services.analysis_service import run_conversation_analysis
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    name="trustlayer.analyze_conversation",
    bind=True,
    max_retries=3,
    default_retry_delay=5,
)
def analyze_conversation_task(self, conversation_id: str, force_reanalyze: bool = False, correlation_id: str | None = None):
    """Process a conversation asynchronously through the 6-agent safety pipeline."""
    set_correlation_id(correlation_id)
    db = SessionLocal()
    try:
        decision = run_conversation_analysis(
            db=db,
            conversation_id=conversation_id,
            force_reanalyze=force_reanalyze,
        )
        return {
            "conversation_id": conversation_id,
            "final_status": decision.final_status,
            "risk_score": decision.overall_risk_score,
        }
    except Exception as exc:
        logger.exception("Celery task failed for conversation %s: %s", conversation_id, exc)
        raise self.retry(exc=exc)
    finally:
        db.close()
