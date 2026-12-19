"""Run pending Script signals whose binding the local user marked auto-run.

A signal only runs when its work key has both a local script binding and the
auto-run flag set in the Script signal inbox management screen. Everything
else stays pending for manual review. The script key always comes from the
local binding, never from the signal itself.
"""
from __future__ import annotations

from sqlite3 import Error as DatabaseError
from threading import Lock

from app.script_runner import resolve, run_script
from app.script_signals import binding_kind

_lock = Lock()


def run_pending_auto(store, runner=run_script) -> int:
    """Execute pending auto-run signals oldest first; return how many ran.

    One batch at a time: a concurrent call (the 4-second import timer can
    fire while a script is still running) returns immediately.
    """
    if not _lock.acquire(blocking=False):
        return 0
    ran = 0
    try:
        bindings = store.bindings()
        auto = store.auto_runs()
        for signal in store.pending():
            try:
                kind = binding_kind(signal['kind'])
            except ValueError:
                continue
            key = bindings.get(kind)
            if not key or not auto.get(kind):
                continue
            try:
                path = resolve(key)
            except ValueError:
                # Bound file is gone or unusable; leave the signal pending
                # so it can still be reviewed manually.
                continue
            try:
                store.claim(signal['id'], path.name)
            except (ValueError, DatabaseError):
                continue
            success, exit_code = False, None
            try:
                result = runner(key)
                exit_code = result.exit_code
                success = exit_code == 0
            except (OSError, ValueError):
                success, exit_code = False, None
            finally:
                store.finish(signal['id'], success, exit_code)
            ran += 1
    finally:
        _lock.release()
    return ran
