"""Frozen-app session ownership, crash evidence and diagnostic logging.

The operating-system lock is authoritative; the journal is evidence only.
A crashed process cannot leave a stale lock that requires manual deletion.
"""
from __future__ import annotations

from contextlib import contextmanager, redirect_stdout, redirect_stderr
from datetime import datetime, timezone
import errno
import faulthandler
import json
import os
from pathlib import Path
import re
import sys
import traceback
from typing import Callable
import uuid

from omega.app.state_io import atomic_write_json

ALREADY_RUNNING = 75
RESTORE_PENDING = 76
SESSION_STATES = {"active", "clean", "failed", "completed_with_errors"}


class InstanceBusy(RuntimeError):
    """Another cooperating Omega process holds this data-root lock."""


@contextmanager
def data_root_lock(root: Path):
    lock = root / "runtime" / "instance.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    # Never unlink or truncate: two processes must always lock the same inode/file.
    with lock.open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise InstanceBusy("Another Omega session is using this data directory.") from exc
                raise
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            # The frozen target is Windows; flock also permits real cross-process
            # testing of the same contract on a POSIX development machine.
            import fcntl
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise InstanceBusy("Another Omega session is using this data directory.") from exc
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_previous(journal: Path) -> tuple[str, str | None]:
    try:
        raw = json.loads(journal.read_text(encoding="utf-8"))
        if (not isinstance(raw, dict) or raw.get("schema") != 1 or
                raw.get("status") not in SESSION_STATES or
                not isinstance(raw.get("log"), str) or
                not re.fullmatch(r"startup-[a-f0-9]{32}\.log", raw["log"])):
            return "unknown", None
        return raw["status"], raw["log"]
    except FileNotFoundError:
        return "first_launch", None
    except (OSError, ValueError, TypeError):
        return "unknown", None


def pending_restore_path(root: Path) -> Path:
    return root / "runtime" / "restore-pending.json"


def run_guarded(root: Path, launch: Callable[[], int | None],
                notify: Callable[[str, str], None]) -> int:
    """Own the data root for the entire application invocation, including shutdown."""
    try:
        with data_root_lock(root):
            if pending_restore_path(root).exists():
                notify("Omega restore recovery required",
                       "An interrupted data restore is recorded. Open Omega Data Maintenance "
                       "and select Recover interrupted restore before starting Omega.")
                return RESTORE_PENDING
            return _run_owned(root, launch, notify)
    except InstanceBusy:
        notify("Omega is already running",
               "Close the existing Omega window before opening another release. "
               "No library or settings were changed by this launch.")
        return ALREADY_RUNNING


def _run_owned(root: Path, launch: Callable[[], int | None],
               notify: Callable[[str, str], None]) -> int:
    journal = root / "runtime" / "session.json"
    previous, previous_log = read_previous(journal)
    session_id = uuid.uuid4().hex
    log_name = f"startup-{session_id}.log"
    log_path = root / "logs" / log_name
    log_path.parent.mkdir(parents=True, exist_ok=True)
    state = {"schema": 1, "session_id": session_id, "pid": os.getpid(),
             "started_utc": utc_now(), "status": "active", "log": log_name,
             "previous_status": previous, "previous_log": previous_log}
    with log_path.open("x", encoding="utf-8", buffering=1) as log:
        # Do not start any application code until the active-session record is durable.
        atomic_write_json(journal, state)
        print(f"[OMEGA][SESSION] active session={session_id} previous={previous}", file=log, flush=True)
        if previous in {"active", "failed", "completed_with_errors", "unknown"}:
            detail = ("The previous session may not have ended normally. Omega will start "
                      "without automatically restoring or deleting your data.")
            if previous_log:
                detail += f"\n\nPrevious log: {root / 'logs' / previous_log}"
            notify("Omega recovery notice", detail)
        callback_errors = 0
        prior_hook = sys.excepthook
        enabled_here = False

        def log_callback_error(kind, value, tb):
            nonlocal callback_errors
            callback_errors += 1
            print("[OMEGA][SESSION] uncaught callback exception", file=log, flush=True)
            traceback.print_exception(kind, value, tb, file=log)
            log.flush()

        status = "failed"
        code = 1
        try:
            with redirect_stdout(log), redirect_stderr(log):
                sys.excepthook = log_callback_error
                if not faulthandler.is_enabled():
                    faulthandler.enable(file=log, all_threads=True)
                    enabled_here = True
                try:
                    code = launch()
                    code = 0 if code is None else int(code)
                except SystemExit as exc:
                    code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
                    if code:
                        print(f"[OMEGA][SESSION] nonzero exit: {exc.code}", file=log, flush=True)
                except KeyboardInterrupt:
                    code = 130
                    traceback.print_exc(file=log)
                except Exception:
                    code = 1
                    traceback.print_exc(file=log)
                status = "failed" if code else ("completed_with_errors" if callback_errors else "clean")
        finally:
            sys.excepthook = prior_hook
            if enabled_here:
                faulthandler.disable()
            state.update(status=status, exit_code=code, callback_errors=callback_errors,
                         finished_utc=utc_now())
            print(f"[OMEGA][SESSION] {status} exit={code} callback_errors={callback_errors}",
                  file=log, flush=True)
            atomic_write_json(journal, state)
        if code:
            notify("Omega session failed", f"Omega exited with code {code}.\n\nLog: {log_path}")
        return code
