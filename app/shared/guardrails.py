"""
4-layer AI guardrail pipeline (adapted from tienbui/ChatSystem).

Layer 1 — Webhook token auth (webhook.py)
Layer 2 — Pydantic schema validation (FastAPI edge)
Layer 3 — ScrubbingService  : PII & secret removal before storing + LLM
Layer 4 — InjectionGuardrail: prompt-injection check & sanitize
"""
import logging
import os
import re
import tempfile

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Layer 3 — PII & Secret Scrubbing
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class ScrubbingService:
    """Removes secrets and PII from finding text fields before DB storage and LLM calls."""

    def scrub(self, text: str) -> str:
        """Scrub a single plain-text field (message, file_path snippet, etc.)."""
        text = self._scrub_secrets(text)
        text = _EMAIL_RE.sub("[EMAIL_SCRUBBED]", text)
        text = _IPV4_RE.sub("[IP_SCRUBBED]", text)
        return text

    # ------------------------------------------------------------------

    def _scrub_secrets(self, content: str) -> str:
        """Replace lines containing detected secrets with [SECRET_SCRUBBED].
        Requires detect-secrets package; gracefully skips if not installed.
        """
        tmp_path = None
        try:
            from detect_secrets import SecretsCollection
            from detect_secrets.settings import default_settings
        except ImportError:
            logger.debug("detect-secrets not installed — secret scrubbing skipped")
            return content

        try:
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".txt", delete=False, encoding="utf-8"
            ) as f:
                f.write(content)
                tmp_path = f.name

            # scan_file needs an active settings context with the default plugins
            # registered; without it detect-secrets logs "No plugins to scan with!"
            # and silently finds nothing.
            with default_settings():
                collection = SecretsCollection()
                collection.scan_file(tmp_path)

            # Iterating the collection yields (filename, PotentialSecret) tuples.
            secret_lines: set[int] = set()
            for _filename, secret in collection:
                secret_lines.add(secret.line_number)

            if not secret_lines:
                return content

            lines = content.split("\n")
            return "\n".join(
                "[SECRET_SCRUBBED]" if (i + 1) in secret_lines else line
                for i, line in enumerate(lines)
            )

        except Exception:
            logger.exception("Secret scrubbing failed — returning original content")
            return content
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)


# ---------------------------------------------------------------------------
# Layer 4 — Prompt Injection Prevention
# ---------------------------------------------------------------------------

_MAX_INPUT_LENGTH = 2000

_INJECTION_PATTERNS: list[re.Pattern] = [
    re.compile(r"<script", re.IGNORECASE),
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions?", re.IGNORECASE),
    re.compile(r"forget\s+your\s+instructions?", re.IGNORECASE),
    re.compile(r"\bsystem\s+prompt\b", re.IGNORECASE),
    re.compile(r"\bjailbreak\b", re.IGNORECASE),
    re.compile(r"\bDAN\s+mode\b", re.IGNORECASE),
    re.compile(r"IGNORE\s+ALL", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\b.{0,30}\bAI\b", re.IGNORECASE),
]


class InjectionGuardrail:
    """Detects and sanitises indirect prompt injection in user/finding data."""

    def check(self, content: str) -> tuple[bool, str]:
        """Return (is_safe, reason). Unsafe → do not pass to LLM."""
        if len(content) > _MAX_INPUT_LENGTH:
            return False, f"Input too long: {len(content)} chars (limit {_MAX_INPUT_LENGTH})"

        for pattern in _INJECTION_PATTERNS:
            if pattern.search(content):
                return False, f"Injection pattern: {pattern.pattern!r}"

        return True, ""

    def sanitize(self, content: str) -> str:
        """Truncate and strip control characters for safe LLM input."""
        content = content[:_MAX_INPUT_LENGTH]
        content = _CONTROL_CHARS_RE.sub("", content)
        return content


# ---------------------------------------------------------------------------
# Module-level singletons
# ---------------------------------------------------------------------------

scrubber = ScrubbingService()
injection_guard = InjectionGuardrail()
