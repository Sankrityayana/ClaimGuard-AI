from app.core.errors import ApiError


def check_settings(settings):
    # Fail at boot rather than at the first request: a permissive CORS default or a one-word
    # token looks like protection and is not.
    if not settings.cors_origins:
        raise ApiError(500, "bad_config", "CORS_ORIGINS must list at least one origin")
    if len(settings.api_token) < 16:
        raise ApiError(500, "bad_config", "API_TOKEN must be at least 16 characters")
    return True
