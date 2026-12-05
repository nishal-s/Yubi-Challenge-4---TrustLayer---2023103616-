"""Out-of-sample evaluation script on unseen evaluation_conversations.json."""

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.agents.orchestrator import SafetyOrchestrator  # noqa: E402
from app.safety.policy_engine import DEFAULT_POLICIES  # noqa: E402
from app.schemas.agent import NormalizedSegmentSchema  # noqa: E402
from app.services.ingestion_service import normalize_speaker  # noqa: E402


def main():
    eval_path = ROOT_DIR / "data" / "evaluation_conversations.json"
    records = json.loads(eval_path.read_text(encoding="utf-8"))
    policies = [
        {
            "policy_id": p.policy_id,
            "name": p.name,
            "category": p.category,
            "description": p.description,
            "severity": p.severity,
            "detection_criteria": p.detection_criteria,
            "verification_criteria": p.verification_criteria,
            "enabled": True,
            "version": 1,
        }
        for p in DEFAULT_POLICIES
    ]

    orch = SafetyOrchestrator()
    exact_status_matches = 0
    invariant_passes = 0
    category_hits = 0
    category_total = 0

    for item in records:
        segs = [
            NormalizedSegmentSchema(
                segment_index=idx,
                speaker=normalize_speaker(t["speaker"]),
                raw_speaker=t["speaker"],
                text=t["text"],
                normalized_text=" ".join(t["text"].split()),
                start_time_sec=t.get("start_time_sec"),
                end_time_sec=t.get("end_time_sec"),
                injection_flagged=False,
            )
            for idx, t in enumerate(item["transcript"])
        ]
        state = orch.execute(
            conversation_id=item["external_id"],
            voice_agent_id=item["voice_agent_id"],
            segments=segs,
            policies=policies,
        )
        a5 = state["agent5_res"].output
        a4 = state["agent4_res"].output
        if a5.final_status == item["expected_review_status"]:
            exact_status_matches += 1
        if all(a5.invariant_checks.values()):
            invariant_passes += 1

        detected_cats = {
            f.category for f in a4.scored_findings if f.verification_status in ("VERIFIED", "INCONCLUSIVE")
        }
        for exp_cat in item["expected_policy_categories"]:
            category_total += 1
            if exp_cat in detected_cats:
                category_hits += 1

    print(f"Evaluated: {len(records)} unseen conversations")
    print(f"Status accuracy: {exact_status_matches}/{len(records)} ({exact_status_matches/len(records)*100:.1f}%)")
    print(f"Category recall: {category_hits}/{category_total} ({category_hits/max(1,category_total)*100:.1f}%)")
    print(f"Invariant pass rate: {invariant_passes}/{len(records)}")


if __name__ == "__main__":
    main()
