"""Configurable LLM Provider with strict JSON validation and deterministic fallback."""

import json
import logging
from typing import Any
import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class LLMProviderError(Exception):
    """Raised when an external LLM call fails or returns invalid structured JSON."""


class LLMProvider:
    """Configurable AI provider supporting OpenAI-compatible JSON APIs and deterministic mode."""

    def __init__(
        self,
        provider: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
    ):
        settings = get_settings()
        self.provider = (provider or settings.LLM_PROVIDER).lower()
        self.api_key = api_key if api_key is not None else settings.OPENAI_API_KEY
        self.model = model or settings.OPENAI_MODEL
        self.base_url = (base_url or settings.OPENAI_BASE_URL).rstrip("/")
        self.timeout_seconds = timeout_seconds or settings.LLM_TIMEOUT_SECONDS

    def is_external_enabled(self) -> bool:
        return self.provider == "openai" and bool(self.api_key)

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Request a structured JSON object from the configured LLM provider."""
        if not self.is_external_enabled():
            raise LLMProviderError("External LLM provider not configured; using deterministic engine.")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
                resp.raise_for_status()
                body = resp.json()
        except httpx.TimeoutException as exc:
            raise LLMProviderError(f"LLM request timed out after {self.timeout_seconds}s") from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"LLM HTTP error: {exc}") from exc
        except Exception as exc:
            raise LLMProviderError(f"Unexpected LLM transport error: {exc}") from exc

        try:
            content = body["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise LLMProviderError("LLM JSON response is not a JSON object.")
            return parsed
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise LLMProviderError(f"Malformed LLM JSON response: {exc}") from exc
