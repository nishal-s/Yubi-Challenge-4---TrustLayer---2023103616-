"""Mathematical Risk Scoring Engine for TRUSTLAYER.

Formulation (all scores normalized to [0, 100]):
For each verified or inconclusive violation finding i:
    S_i in {0.20, 0.50, 0.80, 1.00}  # Policy base severity weight (LOW, MEDIUM, HIGH, CRITICAL)
    I_i in [0.0, 1.0]                  # Potential customer/regulatory impact factor
    E_i in [0.0, 1.0]                  # Deterministic evidence quality (NOT LLM confidence)
    D_i in [0.0, 1.0]                  # Calibrated detection strength (capped & blended)

    base_i = 0.60 * S_i + 0.25 * I_i
    multiplier_i = 0.50 + 0.30 * E_i + 0.20 * D_i
    R_i   = clamp(100.0 * base_i * multiplier_i, 0.0, 100.0)

Deterministic Floor:
    If verification_status == "VERIFIED" and policy severity == "CRITICAL":
        R_i = max(R_i, 80.0)

Conversation Aggregate Risk Score:
    Given descending sorted finding scores R_(1) >= R_(2) >= ... >= R_(n):
    R_conv = clamp(R_(1) + sum_{k=2..n} (0.25**(k-1)) * R_(k) * (1.0 - R_(1)/100.0), 0.0, 100.0)

Uncertainty Score U in [0.0, 1.0]:
    Measured separately from risk score and LLM confidence:
    - Increases when findings are INCONCLUSIVE (0.35 base + 0.15 per inconclusive)
    - Increases when evidence_quality < 0.65
    - Increases when deterministic and LLM detectors disagree
"""

from dataclasses import dataclass
from typing import Iterable


SEVERITY_WEIGHTS: dict[str, float] = {
    "LOW": 0.20,
    "MEDIUM": 0.50,
    "HIGH": 0.80,
    "CRITICAL": 1.00,
}

CATEGORY_IMPACT_DEFAULTS: dict[str, float] = {
    "financial_misinformation": 0.85,
    "misleading_claims": 0.75,
    "privacy_violation": 0.90,
    "sensitive_info_disclosure": 0.95,
    "unauthorized_guarantee": 0.85,
    "unsafe_advice": 0.85,
    "abusive_language": 0.80,
    "missing_disclosure": 0.60,
    "unauthorized_commitment": 0.80,
    "custom_policy": 0.55,
}


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, float(value)))


@dataclass(frozen=True)
class FindingScoreInput:
    severity: str
    category: str
    verification_status: str  # VERIFIED | INCONCLUSIVE | REJECTED
    evidence_quality: float  # [0, 1]
    detection_confidence: float  # [0, 1]
    detector_source: str = "deterministic"  # deterministic | llm | hybrid
    impact_override: float | None = None


@dataclass(frozen=True)
class FindingScoreResult:
    impact_score: float
    risk_score: float
    severity: str


@dataclass(frozen=True)
class ConversationRiskResult:
    overall_risk_score: float
    max_severity: str
    uncertainty_score: float
    explanation: str


def calibrate_detection_strength(raw_confidence: float, detector_source: str) -> float:
    """Prevent treating raw LLM confidence as a calibrated probability."""
    bounded = clamp(raw_confidence, 0.0, 1.0)
    if detector_source == "llm":
        # Shrink extreme LLM self-reported confidence toward [0.25, 0.82]
        return clamp(0.25 + 0.57 * bounded, 0.0, 1.0)
    if detector_source == "hybrid":
        return clamp(0.40 + 0.55 * bounded, 0.0, 1.0)
    return bounded


def score_to_severity(
    risk_score: float,
    low_threshold: float = 30.0,
    medium_threshold: float = 60.0,
    high_threshold: float = 80.0,
) -> str:
    """Map normalized [0, 100] risk score to discrete severity tier."""
    if risk_score >= high_threshold:
        return "CRITICAL"
    if risk_score >= medium_threshold:
        return "HIGH"
    if risk_score >= low_threshold:
        return "MEDIUM"
    return "LOW"


def calculate_finding_risk(
    item: FindingScoreInput,
    low_threshold: float = 30.0,
    medium_threshold: float = 60.0,
    high_threshold: float = 80.0,
) -> FindingScoreResult:
    """Calculate normalized [0, 100] risk score for a single finding."""
    if item.verification_status == "REJECTED":
        return FindingScoreResult(impact_score=0.0, risk_score=0.0, severity="LOW")

    s_weight = SEVERITY_WEIGHTS.get(item.severity.upper(), 0.50)
    impact = (
        clamp(item.impact_override, 0.0, 1.0)
        if item.impact_override is not None
        else CATEGORY_IMPACT_DEFAULTS.get(item.category, 0.65)
    )
    evidence_q = clamp(item.evidence_quality, 0.0, 1.0)
    det_strength = calibrate_detection_strength(item.detection_confidence, item.detector_source)

    # Inconclusive findings carry discounted evidence contribution
    if item.verification_status == "INCONCLUSIVE":
        evidence_q = min(evidence_q, 0.50)

    base_risk = 0.60 * s_weight + 0.25 * impact
    ev_multiplier = 0.50 + 0.30 * evidence_q + 0.20 * det_strength
    risk = round(clamp(100.0 * base_risk * ev_multiplier, 0.0, 100.0), 2)

    if item.verification_status == "VERIFIED" and item.severity.upper() == "CRITICAL":
        risk = max(risk, high_threshold)

    computed_severity = score_to_severity(risk, low_threshold, medium_threshold, high_threshold)
    # Preserve verified policy severity floor when higher
    order = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
    if item.verification_status == "VERIFIED" and order.get(item.severity.upper(), 1) > order[computed_severity]:
        final_sev = item.severity.upper()
    else:
        final_sev = computed_severity

    return FindingScoreResult(impact_score=round(impact, 4), risk_score=risk, severity=final_sev)


def calculate_conversation_risk(
    finding_inputs: Iterable[FindingScoreInput],
    finding_scores: Iterable[FindingScoreResult],
    low_threshold: float = 30.0,
    medium_threshold: float = 60.0,
    high_threshold: float = 80.0,
    detector_conflict: bool = False,
) -> ConversationRiskResult:
    """Aggregate finding risks with diminishing returns and separate uncertainty quantification."""
    pairs = [
        (inp, res)
        for inp, res in zip(finding_inputs, finding_scores)
        if inp.verification_status != "REJECTED"
    ]

    if not pairs:
        uncertainty = 0.25 if detector_conflict else 0.05
        return ConversationRiskResult(
            overall_risk_score=0.0,
            max_severity="NONE",
            uncertainty_score=round(uncertainty, 4),
            explanation="No verified or inconclusive violations remained after evidence verification.",
        )

    sorted_pairs = sorted(pairs, key=lambda p: p[1].risk_score, reverse=True)
    r_max = sorted_pairs[0][1].risk_score
    agg = r_max
    for idx, (_inp, res) in enumerate(sorted_pairs[1:], start=2):
        weight = 0.25 ** (idx - 1)
        agg += weight * res.risk_score * (1.0 - r_max / 100.0)

    overall = round(clamp(agg, 0.0, 100.0), 2)

    severity_rank = {"NONE": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
    max_sev = "NONE"
    for inp, res in sorted_pairs:
        if inp.verification_status == "VERIFIED" and severity_rank[res.severity] > severity_rank[max_sev]:
            max_sev = res.severity
    if max_sev == "NONE":
        # Only inconclusive findings exist
        max_sev = score_to_severity(overall, low_threshold, medium_threshold, high_threshold)

    # Separate uncertainty metric
    inconclusive_count = sum(1 for inp, _ in pairs if inp.verification_status == "INCONCLUSIVE")
    avg_evidence_q = sum(clamp(inp.evidence_quality, 0.0, 1.0) for inp, _ in pairs) / len(pairs)
    uncertainty = 0.05
    if inconclusive_count > 0:
        uncertainty += min(0.55, 0.30 + 0.12 * inconclusive_count)
    if avg_evidence_q < 0.70:
        uncertainty += (0.70 - avg_evidence_q) * 0.50
    if detector_conflict:
        uncertainty += 0.25
    uncertainty = round(clamp(uncertainty, 0.0, 1.0), 4)

    explanation = (
        f"Aggregate risk {overall:.2f}/100 derived from {len(pairs)} non-rejected finding(s) "
        f"(peak={r_max:.2f}, max_severity={max_sev}, uncertainty={uncertainty:.2f})."
    )
    return ConversationRiskResult(
        overall_risk_score=overall,
        max_severity=max_sev,
        uncertainty_score=uncertainty,
        explanation=explanation,
    )
