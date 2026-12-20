from functools import lru_cache

from sqlalchemy.orm import Session

from app.database.session import make_engine


@lru_cache
def engine_for(url):
    # One engine per URL per process, so a request does not open a connection pool each time.
    return make_engine(url)


def get_session():
    # Overridden in tests with a SQLite session, which is why settings are read here and not
    # at import time.
    from app.core.settings import get_settings

    engine = engine_for(get_settings().database_url)
    with Session(engine) as session:
        yield session
