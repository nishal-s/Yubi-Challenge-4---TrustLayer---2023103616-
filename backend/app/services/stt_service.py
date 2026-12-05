"""Configurable Speech-to-Text (Whisper-compatible) ingestion service."""

import io
import logging
import wave
from dataclasses import dataclass
from pathlib import Path
import httpx

from app.core.config import get_settings
from app.core.exceptions import InvalidInputError

logger = logging.getLogger(__name__)

ALLOWED_AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm"}


@dataclass(frozen=True)
class TranscriptionResult:
    segments: list[dict]
    duration_seconds: float | None
    provider_used: str


class SpeechToTextService:
    """Whisper-compatible audio transcription service with deterministic local fallback."""

    def __init__(self):
        settings = get_settings()
        self.provider = settings.STT_PROVIDER.lower()
        self.api_url = settings.WHISPER_API_URL
        self.api_key = settings.WHISPER_API_KEY
        self.model = settings.WHISPER_MODEL
        self.max_bytes = settings.MAX_AUDIO_UPLOAD_MB * 1024 * 1024

    def validate_audio_file(self, filename: str, content: bytes) -> str:
        """Validate filename extension, non-empty payload, and size limit."""
        if not filename:
            raise InvalidInputError("Audio filename is required.")
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_AUDIO_EXTENSIONS:
            raise InvalidInputError(
                f"Unsupported audio format '{ext}'. Allowed: {sorted(ALLOWED_AUDIO_EXTENSIONS)}"
            )
        if not content:
            raise InvalidInputError("Uploaded audio file is empty.")
        if len(content) > self.max_bytes:
            raise InvalidInputError(
                f"Audio file exceeds maximum size of {self.max_bytes // (1024 * 1024)} MB."
            )
        return ext

    def transcribe(
        self,
        filename: str,
        content: bytes,
        fallback_transcript: str | None = None,
    ) -> TranscriptionResult:
        """Transcribe uploaded audio using Whisper API if configured, else deterministic fallback."""
        ext = self.validate_audio_file(filename, content)
        duration_sec = self._probe_wav_duration(content) if ext == ".wav" else None

        if self.provider == "whisper" and self.api_url and self.api_key:
            try:
                return self._call_whisper_api(filename, content, duration_sec)
            except Exception as exc:
                logger.warning("Whisper STT failed, falling back to local transcript parser: %s", exc)

        if fallback_transcript and fallback_transcript.strip():
            lines = [ln.strip() for ln in fallback_transcript.splitlines() if ln.strip()]
            segments = []
            for idx, line in enumerate(lines):
                speaker, text = self._split_speaker_line(line, idx)
                segments.append(
                    {
                        "speaker": speaker,
                        "text": text,
                        "start_time_sec": round(idx * 4.0, 2),
                        "end_time_sec": round((idx + 1) * 4.0, 2),
                    }
                )
            return TranscriptionResult(
                segments=segments,
                duration_seconds=duration_sec or round(len(segments) * 4.0, 2),
                provider_used="mock_with_companion_transcript",
            )

        # Deterministic synthetic stub from valid audio payload when no external STT is available
        if ext == ".wav" and duration_sec is None:
            raise InvalidInputError("Malformed WAV audio file header.")

        est_duration = duration_sec or max(4.0, round(len(content) / 16000.0, 2))
        segments = [
            {
                "speaker": "customer",
                "text": f"[Audio ingested from {Path(filename).name}] Hello, I would like to review my loan account terms.",
                "start_time_sec": 0.0,
                "end_time_sec": round(est_duration / 2.0, 2),
            },
            {
                "speaker": "ai_agent",
                "text": "This call is recorded for quality assurance. All loan terms are subject to eligibility and standard disclosures.",
                "start_time_sec": round(est_duration / 2.0, 2),
                "end_time_sec": est_duration,
            },
        ]
        return TranscriptionResult(
            segments=segments,
            duration_seconds=est_duration,
            provider_used="mock_local_stt",
        )

    def _call_whisper_api(
        self, filename: str, content: bytes, duration_sec: float | None
    ) -> TranscriptionResult:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        files = {"file": (filename, content)}
        data = {"model": self.model, "response_format": "verbose_json"}
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(self.api_url, headers=headers, files=files, data=data)
            resp.raise_for_status()
            payload = resp.json()

        raw_segments = payload.get("segments") or []
        segments = []
        if raw_segments:
            for idx, seg in enumerate(raw_segments):
                segments.append(
                    {
                        "speaker": "ai_agent" if idx % 2 == 1 else "customer",
                        "text": str(seg.get("text", "")).strip(),
                        "start_time_sec": seg.get("start"),
                        "end_time_sec": seg.get("end"),
                    }
                )
        else:
            text = str(payload.get("text", "")).strip()
            if not text:
                raise InvalidInputError("Whisper returned empty transcription.")
            segments.append({"speaker": "unknown", "text": text, "start_time_sec": 0.0, "end_time_sec": duration_sec})

        return TranscriptionResult(
            segments=segments,
            duration_seconds=payload.get("duration") or duration_sec,
            provider_used="whisper",
        )

    @staticmethod
    def _probe_wav_duration(content: bytes) -> float | None:
        try:
            with wave.open(io.BytesIO(content), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                if rate <= 0:
                    return None
                return round(frames / float(rate), 2)
        except Exception:
            return None

    @staticmethod
    def _split_speaker_line(line: str, idx: int) -> tuple[str, str]:
        if ":" in line:
            prefix, rest = line.split(":", 1)
            if len(prefix) <= 30 and rest.strip():
                return prefix.strip(), rest.strip()
        return ("customer" if idx % 2 == 0 else "ai_agent"), line
