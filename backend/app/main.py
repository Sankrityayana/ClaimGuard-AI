import json
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    analytics,
    classifications,
    datasets,
    exports,
    investigations,
    models,
)
from app.core.errors import CatchUnexpected, install_error_handlers
from app.core.logging import install as install_redaction
from app.core.settings import get_settings


@asynccontextmanager
async def lifespan(_app):
    # Both run at boot, not on the first request: reading the settings triggers their
    # validators, and the log filter has to be on before anything is served.
    get_settings()
    install_redaction()
    yield


def _configured_origins():
    # Read straight from the environment: create_app() also runs at import, where a missing
    # variable must not stop the module loading, and Settings would raise.
    try:
        origins = json.loads(os.environ.get("CORS_ORIGINS", "[]"))
    except ValueError:
        return []
    return origins if isinstance(origins, list) else []


def create_app(cors_origins=None):
    app = FastAPI(title="ClaimGuard AI", version="0.1.0", lifespan=lifespan)
    if cors_origins is None:
        cors_origins = _configured_origins()
    # Added before CORS so CORS wraps it: a 500 then carries the headers a browser needs.
    app.add_middleware(CatchUnexpected)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins or [],
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
    )
    install_error_handlers(app)
    app.include_router(datasets.router)
    app.include_router(analytics.router)
    app.include_router(models.router)
    app.include_router(classifications.router)
    app.include_router(investigations.router)
    app.include_router(exports.router)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app


app = create_app()
