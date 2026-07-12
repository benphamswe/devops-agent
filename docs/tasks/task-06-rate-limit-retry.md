# Task 6: Rate-Limit Retry

## Problem
`LLMManager.generate()` used a fixed exponential backoff (2^attempt seconds) for all provider errors. Rate-limit errors from LLM APIs require significantly longer waits because provider quota windows typically reset on a 60-second cycle. The short backoff caused the agent to hammer a rate-limited provider and exhaust all retry attempts within a few seconds, then fail over unnecessarily to a different provider.

## Solution
A `_is_rate_limit(exc)` helper was added that scans both the string representation of the exception and the exception class name for any of the known rate-limit markers: `"429"`, `"ResourceExhausted"` (Gemini), `"rate_limit_exceeded"` (OpenAI), `"Too Many Requests"` (HTTP), and `"RateLimitError"` (OpenAI SDK class name). Inside the retry loop in `generate()`, the wait time is branched: rate-limit errors wait `60 * (attempt + 1)` seconds (60s on the first retry, 120s on the second), while all other errors use the original exponential backoff `_RETRY_BACKOFF ** attempt`.

## Files Changed
- `app/infrastructure/llm/manager.py` — added `_RATE_LIMIT_MARKERS` frozenset; added `_is_rate_limit(exc: Exception) -> bool` pure function; modified the retry loop inside `generate()` to branch on `_is_rate_limit(e)` and apply a 60s / 120s wait instead of the standard backoff for rate-limit errors

## How It Works

```python
_RATE_LIMIT_MARKERS = frozenset({
    "429", "ResourceExhausted", "rate_limit_exceeded",
    "Too Many Requests", "RateLimitError",
})

def _is_rate_limit(exc: Exception) -> bool:
    text = str(exc) + type(exc).__name__
    return any(marker in text for marker in _RATE_LIMIT_MARKERS)

# Inside generate() retry loop:
for attempt in range(_RETRY_COUNT):   # _RETRY_COUNT = 3
    try:
        result = self._active_model.invoke(messages)
        return result.content
    except Exception as e:
        if _is_rate_limit(e):
            wait = 60 * (attempt + 1)   # 60s, 120s
        else:
            wait = _RETRY_BACKOFF ** attempt   # 1s, 2s, 4s
        if attempt < _RETRY_COUNT - 1:
            time.sleep(wait)
# After exhausted retries: failover to other providers
```

The check concatenates the exception message and class name into one string so it works uniformly across providers without needing provider-specific exception type imports.

## Tests
`tests/test_llm_manager_retry.py`:
- `test_is_rate_limit_detects_429` — HTTP 429 status string in message
- `test_is_rate_limit_detects_resource_exhausted` — Gemini's `ResourceExhausted` marker
- `test_is_rate_limit_detects_rate_limit_exceeded` — OpenAI's `rate_limit_exceeded` marker
- `test_is_rate_limit_detects_too_many_requests` — generic HTTP `Too Many Requests` message
- `test_is_rate_limit_detects_exception_class_name` — custom exception class named `RateLimitError` with no keyword in the message
- `test_is_rate_limit_negative` — a `ConnectionRefusedError` message returns False
- `test_is_rate_limit_negative_timeout` — a `TimeoutError` returns False
- `test_is_rate_limit_negative_value_error` — an invalid API key `ValueError` returns False

## References
- OpenAI rate limiting: https://platform.openai.com/docs/guides/rate-limits
- Google Gemini quota errors: https://cloud.google.com/vertex-ai/generative-ai/docs/quotas
- Python `time.sleep`: https://docs.python.org/3/library/time.html#time.sleep
