"""E01: cross-process exclusive session/spool ownership (runs on Linux and on the Windows CI job)."""
from __future__ import annotations

import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from sender.errors import ConfigurationError
from sender.runtime import acquire_locks, acquire_single_owner_lock

ROOT = Path(__file__).resolve().parent.parent
HOLDER = textwrap.dedent("""
    import sys, time
    sys.path.insert(0, sys.argv[1])
    from sender.runtime import acquire_single_owner_lock
    lock = acquire_single_owner_lock(__import__("pathlib").Path(sys.argv[2]))
    print("locked", flush=True)
    time.sleep(60)
""")


def _holder(target: Path) -> subprocess.Popen:
    proc = subprocess.Popen([sys.executable, "-c", HOLDER, str(ROOT), str(target)], stdout=subprocess.PIPE,
                            text=True)
    assert proc.stdout.readline().strip() == "locked"
    return proc


def test_second_process_is_refused_and_lock_released_when_owner_terminates(tmp_path):
    target = tmp_path / "account.session"
    proc = _holder(target)
    try:
        with pytest.raises(ConfigurationError, match="already owns"):
            acquire_single_owner_lock(target)
    finally:
        proc.kill()
        proc.wait(10)
    deadline = time.time() + 10
    while True:  # the OS releases the lock with the process (no stale-file locking)
        try:
            acquire_single_owner_lock(target).close()
            break
        except ConfigurationError:
            if time.time() > deadline:
                raise
            time.sleep(0.1)


def test_lock_file_left_behind_is_not_a_lock(tmp_path):
    target = tmp_path / "spool" / "sender"
    acquire_single_owner_lock(target).close()
    assert Path(str(target) + ".lock").exists()
    lock = acquire_single_owner_lock(target)  # existing file, no owner: acquired
    lock.close()
    lock.close()  # idempotent


def test_same_byte_range_conflicts_within_the_same_process(tmp_path):
    with acquire_single_owner_lock(tmp_path / "x"):
        with pytest.raises(ConfigurationError):
            acquire_single_owner_lock(tmp_path / "x")
    acquire_single_owner_lock(tmp_path / "x").close()


def test_partial_acquisition_releases_already_taken_locks(tmp_path):
    proc = _holder(tmp_path / "account.session")
    try:
        with pytest.raises(ConfigurationError):
            acquire_locks([tmp_path / "spool" / "sender", tmp_path / "account.session"])
        # the spool lock taken first was released again
        acquire_single_owner_lock(tmp_path / "spool" / "sender").close()
    finally:
        proc.kill()
        proc.wait(10)


def test_inaccessible_lock_location_is_a_clear_configuration_error(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(ConfigurationError, match="cannot open lock file"):
        acquire_single_owner_lock(blocker / "sub" / "account.session")
