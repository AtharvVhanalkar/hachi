"""HTTP Retry-After parsing and jittered backoff helpers (BB-1435)."""

from __future__ import annotations

import random
from collections.abc import Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

MAX_RETRY_AFTER_S: float = 60.0


def extract_retry_after_seconds(
    exc: BaseException, *, max_wait_s: float = MAX_RETRY_AFTER_S
) -> float | None:
    """Parse HTTP ``Retry-After`` seconds or HTTP-date from *exc*, clamped to *max_wait_s*."""
    headers = getattr(exc, "headers", None) or getattr(
        getattr(exc, "response", None), "headers", None
    )
    if not isinstance(headers, Mapping):
        return None
    raw = headers.get("Retry-After") or headers.get("retry-after")
    if not raw:
        return None
    text = str(raw).strip()
    try:
        return max(0.0, min(max_wait_s, float(text)))
    except ValueError:
        try:
            dt = parsedate_to_datetime(text)
            dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt
            return max(0.0, min(max_wait_s, (dt - datetime.now(UTC)).total_seconds()))
        except (TypeError, ValueError):
            return None


def retry_sleep_seconds(exc: BaseException, backoff_base_s: float, attempt: int) -> float:
    """Return delay before next retry, honoring ``Retry-After`` when present (BB-1435)."""
    retry_after = extract_retry_after_seconds(exc)
    if retry_after is not None:
        return retry_after
    base_wait = backoff_base_s * (2 ** (attempt - 1))
    return base_wait * random.uniform(0.5, 1.5) if base_wait > 0.0 else 0.0  # noqa: S311 - retry jitter, not crypto
