from sqlalchemy import create_engine, event

from app.database.models import Base


def make_engine(url):
    # check_same_thread is a SQLite-only need; Postgres ignores it, so it is passed only when
    # the URL says so rather than always.
    options = {"future": True}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **options)

    if url.startswith("sqlite"):
        # SQLite ignores foreign keys unless asked; without this the tests would pass on a
        # database that cannot enforce what Postgres enforces by default.
        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def create_all(url):
    # Used by tests and by the first local run; production schema changes go through Alembic.
    engine = make_engine(url)
    Base.metadata.create_all(engine)
    return engine
