from __future__ import annotations

from fastapi import FastAPI

from sender import API_VERSION, __version__
from sender.config import Settings


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="CONBOT Sender Service", version=__version__)
    app.state.settings = settings

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "api_version": API_VERSION}

    return app
