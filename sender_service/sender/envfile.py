from __future__ import annotations

import os
from pathlib import Path


def load_env_file(path: str | os.PathLike[str] | None, environ: dict[str, str] | None = None) -> None:
    """Load KEY=VALUE lines without overriding variables already present.

    No third-party dependency; supports comments, blank lines and quoted values.
    """
    if path is None:
        return
    target = os.environ if environ is None else environ
    file = Path(path)
    if not file.is_file():
        return
    for raw in file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        target.setdefault(key, value)
