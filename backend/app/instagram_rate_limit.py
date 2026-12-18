"""Process-local cooldown for Instagram Reel anonymous rate limits.

This deliberately affects only the Reel download endpoint. It does not alter
photo/carousel downloads or attempt to bypass Instagram access restrictions.
"""
import math
import os
import threading
import time


DEFAULT_COOLDOWN_SECONDS = 10 * 60
_MIN_COOLDOWN_SECONDS = 60
_MAX_COOLDOWN_SECONDS = 60 * 60
_lock = threading.Lock()
_cooldown_until = 0.0


class InstagramRateLimitActive(Exception):
    """Raised while Fetchly is cooling down after an upstream rate limit."""


def _configured_cooldown_seconds() -> int:
    try:
        configured = int(os.getenv("INSTAGRAM_RATE_LIMIT_COOLDOWN_SECONDS", DEFAULT_COOLDOWN_SECONDS))
    except (TypeError, ValueError):
        configured = DEFAULT_COOLDOWN_SECONDS
    return max(_MIN_COOLDOWN_SECONDS, min(configured, _MAX_COOLDOWN_SECONDS))


def is_anonymous_rate_limit_error(error: Exception) -> bool:
    message = str(error).lower()
    return "temporarily limiting anonymous downloads" in message or (
        "rate limit" in message and "instagram" in message
    )


def start_instagram_reel_cooldown() -> None:
    """Start or extend the process-local Reel cooldown."""
    global _cooldown_until
    until = time.monotonic() + _configured_cooldown_seconds()
    with _lock:
        _cooldown_until = max(_cooldown_until, until)


def check_instagram_reel_cooldown() -> None:
    """Raise a safe 429-ready error while the Reel cooldown is active."""
    with _lock:
        remaining = _cooldown_until - time.monotonic()
    if remaining > 0:
        minutes = max(1, math.ceil(remaining / 60))
        raise InstagramRateLimitActive(
            "Instagram is temporarily limiting anonymous downloads from Fetchly's server. "
            f"Please try again in about {minutes} minute(s); Fetchly does not require or accept your Instagram login."
        )


def reset_instagram_reel_cooldown() -> None:
    """Reset cooldown state; intended for isolated tests."""
    global _cooldown_until
    with _lock:
        _cooldown_until = 0.0
