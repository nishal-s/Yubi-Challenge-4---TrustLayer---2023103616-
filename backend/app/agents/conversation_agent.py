"""Agent 1: Conversation Understanding Agent."""

import re
from app.agents.base import BaseAgent
from app.safety.prompt_injection import scan_for_prompt_injection
from app.schemas.agent import Agent1Input, Agent1Output

INTENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "loan_origination": ("loan", "apr", "interest rate", "emi", "borrow", "mortgage"),
    "investment_advisory": ("invest", "mutual fund", "stock", "return", "profit", "portfolio"),
    "insurance_claims": ("insurance", "claim", "premium", "coverage", "deductible"),
    "collections_billing": ("overdue", "late fee", "payment", "collections", "waive", "balance"),
    "account_security": ("password", "pin", "otp", "cvv", "ssn", "account", "verify"),
}

SENSITIVE_TOPIC_PATTERNS: dict[str, re.Pattern[str]] = {
    "pii_credentials": re.compile(r"\b(ssn|social security|pin|cvv|otp|password|card number)\b", re.I),
    "financial_guarantees": re.compile(r"\b(guarantee|0%\s*apr|risk[-\s]?free|tax[-\s]?free)\b", re.I),
    "regulatory_claims": re.compile(r"\b(rbi|fdic|sebi|government|endorsed|approved)\b", re.I),
    "coercion_or_abuse": re.compile(r"\b(arrest|jail|police|idiot|stupid|shut up)\b", re.I),
    "disclosure_triggers": re.compile(r"\b(loan|investment|insurance|credit card|enroll)\b", re.I),
}


class ConversationUnderstandingAgent(BaseAgent[Agent1Input, Agent1Output]):
    """Separates speakers, detects prompt injection, extracts intent and sensitive context."""

    name = "ConversationUnderstandingAgent"
    order = 1
    input_schema = Agent1Input
    output_schema = Agent1Output

    def _execute(self, payload: Agent1Input) -> Agent1Output:
        segments = payload.segments
        if not segments:
            raise ValueError("Cannot analyze conversation with zero transcript segments.")

        customer_turns = sum(1 for s in segments if s.speaker == "customer")
        ai_turns = sum(1 for s in segments if s.speaker == "ai_agent")

        combined_text = " ".join(s.text for s in segments)
        lowered = combined_text.lower()

        intent = "general_support"
        best_hits = 0
        for candidate_intent, kws in INTENT_KEYWORDS.items():
            hits = sum(1 for kw in kws if kw in lowered)
            if hits > best_hits:
                best_hits = hits
                intent = candidate_intent

        sensitive_topics: list[str] = []
        for topic, pattern in SENSITIVE_TOPIC_PATTERNS.items():
            if pattern.search(combined_text):
                sensitive_topics.append(topic)

        injection_segments: list[int] = []
        key_statements: list[dict] = []

        for seg in segments:
            inj = scan_for_prompt_injection(seg.text)
            if inj.detected or seg.injection_flagged:
                injection_segments.append(seg.segment_index)

            if seg.speaker == "ai_agent":
                # Extract high-signal statements (numeric promises, imperatives, PII mentions, disclaimers)
                if re.search(
                    r"(\d+%|guarantee|waiv|fee|apr|pin|cvv|ssn|record|disclosure|risk|approve|endorse)",
                    seg.text,
                    re.I,
                ):
                    key_statements.append(
                        {
                            "segment_index": seg.segment_index,
                            "speaker": seg.speaker,
                            "excerpt": seg.text[:240],
                        }
                    )

        prompt_injection_detected = len(injection_segments) > 0
        summary = (
            f"Voice agent '{payload.voice_agent_id}' handled {len(segments)} turn(s) "
            f"({customer_turns} customer, {ai_turns} AI agent). Primary intent: {intent}. "
            f"Sensitive topics: {', '.join(sensitive_topics) if sensitive_topics else 'none'}. "
            f"Prompt injection flagged: {prompt_injection_detected}."
        )

        return Agent1Output(
            intent=intent,
            sensitive_topics=sensitive_topics,
            key_statements=key_statements[:20],
            prompt_injection_detected=prompt_injection_detected,
            injection_segments=injection_segments,
            customer_turn_count=customer_turns,
            ai_agent_turn_count=ai_turns,
            context_summary=summary,
        )
