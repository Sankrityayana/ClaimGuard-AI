from fastapi import Header

from app.core.errors import ApiError


def require_token(authorization: str | None = Header(default=None)):
    # A shared token is a gate, not an identity: it keeps anonymous writes out of the demo
    # and does nothing more. SECURITY.md says so plainly.
    from app.core.settings import get_settings

    expected = get_settings().api_token
    presented = (authorization or "").removeprefix("Bearer ").strip()
    if not presented or presented != expected:
        raise ApiError(401, "unauthorized", "a valid API token is required")
