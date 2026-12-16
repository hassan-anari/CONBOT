from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from conbot.envfile import load_env_file

SERVICE_ROOT = Path(__file__).resolve().parent.parent
MIN_PYTHON = (3, 11, 9)


def check_python(version: tuple[int, int, int] | None = None) -> str | None:
    """E02: aiogram 3.34 (Bot API 9.x models) imports with pydantic's ``FailFast`` annotation inside Union
    types. CPython 3.11.0-3.11.8 hash ``Annotated`` metadata there and fail with
    ``TypeError: unhashable type: 'FailFast'``; 3.11.9+ and 3.12+ work. Verified per patch release."""
    v = tuple(version or sys.version_info[:3])
    if v < MIN_PYTHON:
        return (f"Python {'.'.join(map(str, v))} is not supported: CONBOT requires Python >= 3.11.9 "
                "(3.12 recommended). See docs/DEPLOYMENT.md.")
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m conbot", description="CONBOT content bot")
    parser.add_argument("--env-file", default=None, help="path to .env (default: content_bot/.env)")
    parser.add_argument("--check", action="store_true", help="check Python, dependencies and configuration only")
    args = parser.parse_args(argv)
    problem = check_python()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    load_env_file(args.env_file or SERVICE_ROOT / ".env")
    if args.check:
        return environment_check()
    from conbot.runtime import run

    return asyncio.run(run())


def environment_check() -> int:
    """Import every runtime dependency and load the configuration; no network, no Telegram."""
    import aiogram

    import conbot.runtime  # noqa: F401  (imports the dispatcher, handlers and services)
    from conbot.config import load_settings
    from conbot.errors import ConfigurationError

    print(f"python {sys.version.split()[0]}, aiogram {aiogram.__version__}")
    try:
        load_settings()
    except ConfigurationError as exc:
        print(f"configuration error: {exc}")
        return 2
    print("configuration ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
