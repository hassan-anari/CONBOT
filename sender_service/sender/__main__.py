from __future__ import annotations

import argparse
import hashlib
import secrets
import sys
from pathlib import Path

from sender.envfile import load_env_file

SERVICE_ROOT = Path(__file__).resolve().parent.parent


def _cmd_new_client_key(args: argparse.Namespace) -> int:
    key = secrets.token_urlsafe(32)
    digest = hashlib.sha256(key.encode()).hexdigest()
    print("API key (give to the client, store only in its .env):")
    print(key)
    print("Add to SENDER_CLIENTS in the Sender .env:")
    print(f"{args.client_id}:{digest}")
    return 0


def _cmd_hash_key(_args: argparse.Namespace) -> int:
    key = sys.stdin.readline().strip()
    if not key:
        print("no key on stdin", file=sys.stderr)
        return 2
    print(hashlib.sha256(key.encode()).hexdigest())
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    load_env_file(args.env_file or SERVICE_ROOT / ".env")
    from sender.runtime import serve

    return serve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m sender", description="CONBOT Sender Service")
    parser.add_argument("--env-file", default=None, help="path to .env (default: sender_service/.env)")
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="run the HTTP API and delivery worker (default)")
    serve.set_defaults(func=_cmd_serve)
    new_key = sub.add_parser("new-client-key", help="generate a client API key and its SENDER_CLIENTS entry")
    new_key.add_argument("client_id")
    new_key.set_defaults(func=_cmd_new_client_key)
    hash_key = sub.add_parser("hash-key", help="print sha256 of an API key read from stdin")
    hash_key.set_defaults(func=_cmd_hash_key)
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        args.func = _cmd_serve
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
