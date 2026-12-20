import pytest


@pytest.fixture(autouse=True)
def clear_settings_cache():
    # Settings are cached per process; a test that sets environment variables must not leak
    # them into the next one, which is what made one run fail and the next pass.
    from app.core.settings import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
