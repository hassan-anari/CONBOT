from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from conbot.envfile import load_env_file

SERVICE_ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m conbot", description="CONBOT content bot")
    parser.add_argument("--env-file", default=None, help="path to .env (default: content_bot/.env)")
    args = parser.parse_args(argv)
    load_env_file(args.env_file or SERVICE_ROOT / ".env")
    from conbot.runtime import run

    return asyncio.run(run())


if __name__ == "__main__":
    raise SystemExit(main())
