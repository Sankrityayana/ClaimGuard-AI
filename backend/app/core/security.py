from fastapi import Header

from app.core.errors import ApiError
from app.core.limits import RateLimiter

# Per token, five writes a minute: enough for an analyst, not enough for a loop of uploads.
write_limiter = RateLimiter(limit=5, window_seconds=60)


def presented_token(authorization):
    return (authorization or "").removeprefix("Bearer ").strip()


def rate_limit(authorization: str | None = Header(default=None)):
    # Keyed on the normalised token: keying on the raw header lets "Bearer  <token>" with an
    # extra space pass the token check while landing in a fresh bucket.
    if not write_limiter.allow(presented_token(authorization) or "anonymous"):
        raise ApiError(429, "rate_limited", "at most 5 writes per minute")


def require_token(authorization: str | None = Header(default=None)):
    # A shared token is a gate, not an identity: it keeps anonymous writes out of the demo
    # and does nothing more. SECURITY.md says so plainly.
    from app.core.settings import get_settings

    expected = get_settings().api_token
    presented = presented_token(authorization)
    if not presented or presented != expected:
        raise ApiError(401, "unauthorized", "a valid API token is required")
