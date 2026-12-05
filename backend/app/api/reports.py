"""Compliance reports and CSV export endpoints."""

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.security import ROLE_ADMIN, ROLE_ANALYST, ROLE_REVIEWER, ROLE_VIEWER, require_roles
from app.database.session import get_db
from app.models.models import User
from app.services.report_service import export_conversations_csv, generate_summary_report

router = APIRouter(prefix="/api/v1/reports", tags=["Reports"])


@router.get("")
def get_compliance_report(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(ROLE_ADMIN, ROLE_REVIEWER, ROLE_ANALYST, ROLE_VIEWER)),
):
    """Generate structured safety and agent performance compliance report."""
    summary = generate_summary_report(db)
    return {
        "report_type": "TRUSTLAYER_COMPLIANCE_SUMMARY",
        "summary": summary,
    }


@router.get("/export")
def export_report_csv(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(ROLE_ADMIN, ROLE_REVIEWER, ROLE_ANALYST)),
):
    """Download compliance decisions and metrics as CSV."""
    csv_data = export_conversations_csv(db)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="trustlayer_compliance_report.csv"'},
    )
