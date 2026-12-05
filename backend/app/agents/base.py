"""Base Agent abstraction enforcing schemas, timeouts, retries, and structured telemetry."""

import concurrent.futures
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Generic, Type, TypeVar
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.database.base import utcnow

InputT = TypeVar("InputT", bound=BaseModel)
OutputT = TypeVar("OutputT", bound=BaseModel)


@dataclass
class AgentExecutionResult(Generic[OutputT]):
    agent_name: str
    agent_order: int
    status: str  # SUCCESS | FAILED | TIMEOUT | SKIPPED
    output: OutputT | None
    input_payload: dict
    output_payload: dict
    error_message: str | None
    retry_count: int
    duration_ms: float
    started_at: datetime
    completed_at: datetime


class BaseAgent(ABC, Generic[InputT, OutputT]):
    """Abstract base class for all six TRUSTLAYER safety agents."""

    name: str
    order: int
    input_schema: Type[InputT]
    output_schema: Type[OutputT]

    def __init__(
        self,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
    ):
        settings = get_settings()
        self.timeout_seconds = timeout_seconds or settings.AGENT_TIMEOUT_SECONDS
        self.max_retries = settings.AGENT_MAX_RETRIES if max_retries is None else max_retries
        self.logger = logging.getLogger(f"trustlayer.agents.{self.name}")

    @abstractmethod
    def _execute(self, payload: InputT) -> OutputT:
        """Agent-specific core logic. Must return a validated OutputT instance."""

    def run(self, raw_input: InputT | dict) -> AgentExecutionResult[OutputT]:
        """Validate input, execute with timeout and retries, and validate output schema."""
        started_at = utcnow()
        t0 = time.perf_counter()

        try:
            validated_input = (
                raw_input
                if isinstance(raw_input, self.input_schema)
                else self.input_schema.model_validate(raw_input)
            )
            input_dict = validated_input.model_dump(mode="json")
        except ValidationError as exc:
            completed_at = utcnow()
            duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self.logger.error("Agent %s input validation failed: %s", self.name, exc)
            return AgentExecutionResult(
                agent_name=self.name,
                agent_order=self.order,
                status="FAILED",
                output=None,
                input_payload=raw_input if isinstance(raw_input, dict) else {},
                output_payload={},
                error_message=f"Input schema validation error: {exc}",
                retry_count=0,
                duration_ms=duration_ms,
                started_at=started_at,
                completed_at=completed_at,
            )

        last_error: str | None = None
        last_status = "FAILED"
        retries_used = 0

        for attempt in range(self.max_retries + 1):
            retries_used = attempt
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(self._execute, validated_input)
                    raw_output = future.result(timeout=self.timeout_seconds)

                validated_output = (
                    raw_output
                    if isinstance(raw_output, self.output_schema)
                    else self.output_schema.model_validate(raw_output)
                )
                completed_at = utcnow()
                duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                self.logger.info(
                    "Agent %s succeeded in %.2fms (retries=%d)",
                    self.name,
                    duration_ms,
                    retries_used,
                )
                return AgentExecutionResult(
                    agent_name=self.name,
                    agent_order=self.order,
                    status="SUCCESS",
                    output=validated_output,
                    input_payload=input_dict,
                    output_payload=validated_output.model_dump(mode="json"),
                    error_message=None,
                    retry_count=retries_used,
                    duration_ms=duration_ms,
                    started_at=started_at,
                    completed_at=completed_at,
                )
            except concurrent.futures.TimeoutError:
                last_status = "TIMEOUT"
                last_error = f"Agent {self.name} exceeded timeout of {self.timeout_seconds}s"
                self.logger.warning("%s (attempt %d)", last_error, attempt + 1)
            except ValidationError as exc:
                last_status = "FAILED"
                last_error = f"Output schema validation error: {exc}"
                self.logger.warning("Agent %s output invalid (attempt %d): %s", self.name, attempt + 1, exc)
            except Exception as exc:
                last_status = "FAILED"
                last_error = f"{type(exc).__name__}: {exc}"
                self.logger.warning("Agent %s failed (attempt %d): %s", self.name, attempt + 1, exc)

        completed_at = utcnow()
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return AgentExecutionResult(
            agent_name=self.name,
            agent_order=self.order,
            status=last_status,
            output=None,
            input_payload=input_dict,
            output_payload={},
            error_message=last_error,
            retry_count=retries_used,
            duration_ms=duration_ms,
            started_at=started_at,
            completed_at=completed_at,
        )
