"""
Unit tests for LLMManager rate-limit detection helper.

These tests cover only the _is_rate_limit() function — no real HTTP calls,
no LLM provider loaded, no database required.
"""
from app.infrastructure.llm.manager import _is_rate_limit


class TestIsRateLimit:
    def test_is_rate_limit_detects_429(self):
        exc = Exception("HTTP error 429: quota exceeded")
        assert _is_rate_limit(exc) is True

    def test_is_rate_limit_detects_resource_exhausted(self):
        exc = Exception("ResourceExhausted: quota limit reached for this model")
        assert _is_rate_limit(exc) is True

    def test_is_rate_limit_detects_rate_limit_exceeded(self):
        exc = Exception("rate_limit_exceeded for deployment gpt-4o")
        assert _is_rate_limit(exc) is True

    def test_is_rate_limit_detects_too_many_requests(self):
        exc = Exception("Too Many Requests — please slow down")
        assert _is_rate_limit(exc) is True

    def test_is_rate_limit_detects_exception_class_name(self):
        class RateLimitError(Exception):
            pass

        exc = RateLimitError("you are being throttled")
        assert _is_rate_limit(exc) is True

    def test_is_rate_limit_negative(self):
        exc = Exception("ConnectionRefusedError: no route to host")
        assert _is_rate_limit(exc) is False

    def test_is_rate_limit_negative_timeout(self):
        exc = TimeoutError("request timed out after 30s")
        assert _is_rate_limit(exc) is False

    def test_is_rate_limit_negative_value_error(self):
        exc = ValueError("invalid API key format")
        assert _is_rate_limit(exc) is False
