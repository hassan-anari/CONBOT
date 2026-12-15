from __future__ import annotations

import logging

import uvicorn

from sender.api.app import create_app
from sender.config import load_settings
from sender.errors import ConfigurationError
from sender.logging_setup import configure_logging

LOGGER = logging.getLogger("sender")


def serve() -> int:
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        print(f"configuration error: {exc}")
        return 2
    configure_logging(settings.log_level)
    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_config=None)
    return 0
