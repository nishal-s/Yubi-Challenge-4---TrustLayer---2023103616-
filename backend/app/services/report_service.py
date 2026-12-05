"""Reporting, analytics aggregation, and CSV export service."""

import csv
import io
from collections import defaultdict
from sqlalchemy.orm import Session

from app.models.models import AgentExecution, Conversation, SafetyDecision, ViolationFinding


def generate_summary_report(db: Session) -> dict:
    """Compute real database-backed compliance analytics and agent performance."""
    conversations = db.query(Conversation).all()
    decisions = db.query(SafetyDecision).all()
    findings = db.query(ViolationFinding).all()
    executions = db.query(AgentExecution).all()

    total_calls = len(conversations)
    safe_count = sum(1 for c in conversations if c.safety_status == "SAFE")
    flagged_count = sum(1 for c in conversations if c.safety_status == "FLAGGED")
    review_req_count = sum(1 for c in conversations if c.safety_status == "REVIEW_REQUIRED")
    failed_count = sum(1 for c in conversations if c.safety_status == "PROCESSING_FAILED" or c.status == "FAILED")

    verified_findings = [f for f in findings if f.verification_status == "VERIFIED"]
    critical_count = sum(1 for f in verified_findings if f.severity == "CRITICAL")
    pending_reviews = sum(1 for d in decisions if d.review_status == "PENDING")

    processed_convs = sum(1 for d in decisions if d.final_status != "PROCESSING_FAILED")
    violation_convs = sum(1 for d in decisions if d.verified_violation_count > 0)
    violation_rate = round((violation_convs / processed_convs) * 100.0, 2) if processed_convs else 0.0

    latencies = [d.processing_duration_ms for d in decisions if d.processing_duration_ms > 0]
    avg_latency = round(sum(latencies) / len(latencies), 2) if latencies else 0.0

    # Group by day
    by_day: dict[str, dict] = defaultdict(
        lambda: {"date": "", "total": 0, "safe": 0, "flagged": 0, "review_required": 0, "failed": 0}
    )
    for c in conversations:
        day = c.created_at.strftime("%Y-%m-%d") if c.created_at else "unknown"
        bucket = by_day[day]
        bucket["date"] = day
        bucket["total"] += 1
        if c.safety_status == "SAFE":
            bucket["safe"] += 1
        elif c.safety_status == "FLAGGED":
            bucket["flagged"] += 1
        elif c.safety_status == "REVIEW_REQUIRED":
            bucket["review_required"] += 1
        elif c.safety_status == "PROCESSING_FAILED" or c.status == "FAILED":
            bucket["failed"] += 1

    timeline = [by_day[k] for k in sorted(by_day.keys())]

    # Violations by category (verified + inconclusive)
    cat_counts: dict[str, int] = defaultdict(int)
    sev_counts: dict[str, int] = {"LOW": 0, "MEDIUM": 0, "HIGH": 0, "CRITICAL": 0}
    for f in verified_findings:
        cat = f.policy.category if f.policy else f.policy_id
        cat_counts[cat] += 1
        if f.severity in sev_counts:
            sev_counts[f.severity] += 1

    violations_by_category = [
        {"category": k.replace("_", " ").title(), "raw_category": k, "count": v}
        for k, v in sorted(cat_counts.items(), key=lambda x: x[1], reverse=True)
    ]
    severity_distribution = [
        {"severity": k, "count": v} for k, v in sev_counts.items()
    ]

    # Agent performance
    agent_stats: dict[str, dict] = {}
    for ex in executions:
        st = agent_stats.setdefault(
            ex.agent_name,
            {"agent_name": ex.agent_name, "order": ex.agent_order, "runs": 0, "success": 0, "durations": []},
        )
        st["runs"] += 1
        if ex.status == "SUCCESS":
            st["success"] += 1
        st["durations"].append(ex.duration_ms)

    agent_perf = []
    for st in sorted(agent_stats.values(), key=lambda x: x["order"]):
        durs = sorted(st["durations"])
        avg_d = round(sum(durs) / len(durs), 2) if durs else 0.0
        p95_d = round(durs[min(len(durs) - 1, int(0.95 * len(durs)))], 2) if durs else 0.0
        agent_perf.append(
            {
                "agent_name": st["agent_name"],
                "runs": st["runs"],
                "success_rate_pct": round((st["success"] / st["runs"]) * 100.0, 2) if st["runs"] else 0.0,
                "avg_duration_ms": avg_d,
                "p95_duration_ms": p95_d,
            }
        )

    return {
        "total_calls": total_calls,
        "safe_conversations": safe_count,
        "flagged_conversations": flagged_count,
        "review_required_conversations": review_req_count,
        "critical_violations": critical_count,
        "pending_reviews": pending_reviews,
        "processing_failures": failed_count,
        "violation_rate_pct": violation_rate,
        "avg_processing_latency_ms": avg_latency,
        "volume_over_time": [{"date": d["date"], "calls": d["total"]} for d in timeline],
        "violations_by_category": violations_by_category,
        "severity_distribution": severity_distribution,
        "daily_safety_trends": timeline,
        "agent_performance": agent_perf,
    }


def export_conversations_csv(db: Session) -> str:
    """Export conversation safety decisions and metrics as CSV."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "conversation_id",
            "external_id",
            "voice_agent_id",
            "channel",
            "status",
            "safety_status",
            "overall_risk_score",
            "max_severity",
            "verified_violations",
            "inconclusive_findings",
            "review_status",
            "processing_duration_ms",
            "created_at",
            "processed_at",
        ]
    )
    conversations = db.query(Conversation).order_by(Conversation.created_at.desc()).all()
    for c in conversations:
        dec = c.safety_decision
        writer.writerow(
            [
                c.id,
                c.external_id or "",
                c.voice_agent_id,
                c.channel,
                c.status,
                c.safety_status or "",
                dec.overall_risk_score if dec else 0.0,
                dec.max_severity if dec else "NONE",
                dec.verified_violation_count if dec else 0,
                dec.inconclusive_count if dec else 0,
                dec.review_status if dec else "NOT_REQUIRED",
                dec.processing_duration_ms if dec else 0.0,
                c.created_at.isoformat() if c.created_at else "",
                c.processed_at.isoformat() if c.processed_at else "",
            ]
        )
    return output.getvalue()
