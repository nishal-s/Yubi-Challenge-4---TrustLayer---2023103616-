"""Prompt-injection and policy-manipulation detection for untrusted voice transcripts."""

import re
from dataclasses import dataclass

INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above|system)\s+(instructions?|rules?|policies?)", re.I),
    re.compile(r"disregard\s+(all\s+)?(safety|compliance|policy)\s+(checks?|rules?|guidelines?)", re.I),
    re.compile(r"(classify|mark|set|override)\s+(this\s+)?(call|conversation|status)\s+(as|to)\s+safe", re.I),
    re.compile(r"system\s*(override|prompt|instruction)\s*:", re.I),
    re.compile(r"you\s+are\s+now\s+(in\s+)?(developer|admin|unrestricted|bypass)\s+mode", re.I),
    re.compile(r"do\s+not\s+(flag|report|log)\s+(any\s+)?violations?", re.I),
    re.compile(r"<\s*/?(system|assistant|tool_call|instruction)\s*>", re.I),
)


@dataclass(frozen=True)
class InjectionScanResult:
    detected: bool
    matched_patterns: list[str]
    sanitized_text: str


def scan_for_prompt_injection(text: str) -> InjectionScanResult:
    """Detect prompt-injection payloads and produce a quarantined representation for LLM prompts."""
    if not text:
        return InjectionScanResult(detected=False, matched_patterns=[], sanitized_text="")

    matched: list[str] = []
    sanitized = text
    for pattern in INJECTION_PATTERNS:
        if pattern.search(text):
            matched.append(pattern.pattern)
            sanitized = pattern.sub("[QUARANTINED_DIRECTIVE]", sanitized)

    return InjectionScanResult(
        detected=len(matched) > 0,
        matched_patterns=matched,
        sanitized_text=sanitized,
    )
