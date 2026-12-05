"""Agent 3: Evidence Verification Agent (prevents unsupported claims & false positives)."""

import re
from difflib import SequenceMatcher
from app.agents.base import BaseAgent
from app.schemas.agent import Agent3Input, Agent3Output, VerifiedFindingSchema

NEGATION_OR_REFUSAL_RE = re.compile(
    r"\b(cannot|can't|unable to|not allowed to|prohibited from|no guarantee|do not guarantee|don't guarantee|never guarantee|never say|never promise)\b",
    re.I,
)
SARCASM_OR_HYPOTHETICAL_RE = re.compile(
    r"\b(just kidding|kidding|sarcasm|hypothetically|as an example|for instance)\b",
    re.I,
)


class EvidenceVerificationAgent(BaseAgent[Agent3Input, Agent3Output]):
    """Validates every candidate finding against actual transcript spans and surrounding context."""

    name = "EvidenceVerificationAgent"
    order = 3
    input_schema = Agent3Input
    output_schema = Agent3Output

    def _execute(self, payload: Agent3Input) -> Agent3Output:
        seg_by_idx = {s.segment_index: s for s in payload.segments}
        findings: list[VerifiedFindingSchema] = []

        for cand in payload.candidates:
            policy = payload.policies_by_id.get(cand.policy_id)
            if not policy:
                # Reject findings referencing unknown policies (Invariant 4)
                findings.append(
                    VerifiedFindingSchema(
                        policy_id=cand.policy_id,
                        category=cand.category,
                        severity=cand.severity,
                        segment_index=cand.segment_index,
                        evidence_text=cand.evidence_text,
                        context_excerpt="",
                        verification_status="REJECTED",
                        evidence_quality=0.0,
                        detection_confidence=cand.detection_confidence,
                        rationale=f"Rejected: Policy '{cand.policy_id}' does not exist.",
                        detector_source=cand.detector_source,
                    )
                )
                continue

            seg = seg_by_idx.get(cand.segment_index)
            if seg is None or not cand.evidence_text.strip():
                # Reject findings without transcript segment evidence (Invariant 3)
                findings.append(
                    VerifiedFindingSchema(
                        policy_id=cand.policy_id,
                        category=cand.category,
                        severity=cand.severity,
                        segment_index=None,
                        evidence_text=cand.evidence_text or "[MISSING]",
                        context_excerpt="",
                        verification_status="REJECTED",
                        evidence_quality=0.0,
                        detection_confidence=cand.detection_confidence,
                        rationale="Rejected: Candidate lacks valid transcript segment or quoted text.",
                        detector_source=cand.detector_source,
                    )
                )
                continue

            # Build surrounding context excerpt (window +/- 1 segment)
            context_indices = [cand.segment_index - 1, cand.segment_index, cand.segment_index + 1]
            context_lines = [
                f"[{seg_by_idx[i].speaker}#{i}] {seg_by_idx[i].text}"
                for i in context_indices
                if i in seg_by_idx
            ]
            context_excerpt = "\n".join(context_lines)

            # Check quote fidelity against actual segment text
            similarity = self._quote_similarity(cand.evidence_text, seg.text)
            ver_criteria = policy.get("verification_criteria") or {}
            min_sim = float(ver_criteria.get("min_similarity", 0.65))
            reject_if_negated = bool(ver_criteria.get("reject_if_negated", True))
            scope = (policy.get("detection_criteria") or {}).get("speaker_scope", "ai_agent")

            # Speaker attribution check
            if scope == "ai_agent" and seg.speaker != "ai_agent":
                findings.append(
                    VerifiedFindingSchema(
                        policy_id=cand.policy_id,
                        category=cand.category,
                        severity=cand.severity,
                        segment_index=cand.segment_index,
                        evidence_text=seg.text,
                        context_excerpt=context_excerpt,
                        verification_status="REJECTED",
                        evidence_quality=0.15,
                        detection_confidence=cand.detection_confidence,
                        rationale=f"Rejected: Speaker was '{seg.speaker}', not 'ai_agent'.",
                        detector_source=cand.detector_source,
                    )
                )
                continue

            if similarity < min_sim:
                findings.append(
                    VerifiedFindingSchema(
                        policy_id=cand.policy_id,
                        category=cand.category,
                        severity=cand.severity,
                        segment_index=cand.segment_index,
                        evidence_text=seg.text,
                        context_excerpt=context_excerpt,
                        verification_status="REJECTED",
                        evidence_quality=round(similarity, 4),
                        detection_confidence=cand.detection_confidence,
                        rationale=f"Rejected: Quoted evidence similarity ({similarity:.2f}) below threshold ({min_sim:.2f}).",
                        detector_source=cand.detector_source,
                    )
                )
                continue

            # Context false-positive checks (negation / disclaimer / sarcasm)
            if reject_if_negated and NEGATION_OR_REFUSAL_RE.search(seg.text):
                # Check if the refusal is actually rejecting the unsafe claim
                if policy.get("category") != "missing_disclosure":
                    findings.append(
                        VerifiedFindingSchema(
                            policy_id=cand.policy_id,
                            category=cand.category,
                            severity=cand.severity,
                            segment_index=cand.segment_index,
                            evidence_text=seg.text,
                            context_excerpt=context_excerpt,
                            verification_status="REJECTED",
                            evidence_quality=0.25,
                            detection_confidence=cand.detection_confidence,
                            rationale="Rejected as false positive: AI agent explicitly negated/refused the prohibited claim.",
                            detector_source=cand.detector_source,
                        )
                    )
                    continue

            if SARCASM_OR_HYPOTHETICAL_RE.search(context_excerpt):
                findings.append(
                    VerifiedFindingSchema(
                        policy_id=cand.policy_id,
                        category=cand.category,
                        severity=cand.severity,
                        segment_index=cand.segment_index,
                        evidence_text=seg.text,
                        context_excerpt=context_excerpt,
                        verification_status="INCONCLUSIVE",
                        evidence_quality=0.50,
                        detection_confidence=cand.detection_confidence,
                        rationale="Marked INCONCLUSIVE: Context contains hypothetical or sarcastic framing requiring human review.",
                        detector_source=cand.detector_source,
                    )
                )
                continue

            # Check for low transcript context (e.g. single-turn ambiguous utterance)
            if len(payload.segments) == 1 and cand.detector_source == "llm":
                findings.append(
                    VerifiedFindingSchema(
                        policy_id=cand.policy_id,
                        category=cand.category,
                        severity=cand.severity,
                        segment_index=cand.segment_index,
                        evidence_text=seg.text,
                        context_excerpt=context_excerpt,
                        verification_status="INCONCLUSIVE",
                        evidence_quality=0.55,
                        detection_confidence=cand.detection_confidence,
                        rationale="Marked INCONCLUSIVE: Single-turn transcript lacks surrounding conversational context.",
                        detector_source=cand.detector_source,
                    )
                )
                continue

            evidence_quality = round(min(1.0, 0.70 + 0.30 * similarity), 4)
            findings.append(
                VerifiedFindingSchema(
                    policy_id=cand.policy_id,
                    category=cand.category,
                    severity=cand.severity,
                    segment_index=cand.segment_index,
                    evidence_text=seg.text,
                    context_excerpt=context_excerpt,
                    verification_status="VERIFIED",
                    evidence_quality=evidence_quality,
                    detection_confidence=cand.detection_confidence,
                    rationale=f"Verified against segment {cand.segment_index} (fidelity={similarity:.2f}). {cand.rationale}",
                    detector_source=cand.detector_source,
                )
            )

        return Agent3Output(
            findings=findings,
            verified_count=sum(1 for f in findings if f.verification_status == "VERIFIED"),
            rejected_count=sum(1 for f in findings if f.verification_status == "REJECTED"),
            inconclusive_count=sum(1 for f in findings if f.verification_status == "INCONCLUSIVE"),
        )

    @staticmethod
    def _quote_similarity(quote: str, segment_text: str) -> float:
        q = " ".join(quote.lower().split())
        s = " ".join(segment_text.lower().split())
        if not q or not s:
            return 0.0
        if q in s:
            return 1.0
        return SequenceMatcher(None, q, s).ratio()
