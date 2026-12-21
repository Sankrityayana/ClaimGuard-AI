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
from app.core.errors import install_error_handlers


def create_app(cors_origins=None):
    app = FastAPI(title="ClaimGuard AI", version="0.1.0")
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
