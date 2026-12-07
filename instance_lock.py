"""Prevent duplicate polling processes sharing the same bot data directory."""
import fcntl
import os
from pathlib import Path

import database


_LOCK_HANDLE = None


def acquire_instance_lock(db_path=None):
    """Acquire a non-blocking process lock; the OS releases it after a crash."""
    global _LOCK_HANDLE
    if _LOCK_HANDLE is not None:
        return True
    source = Path(db_path or database.DB_PATH)
    source.parent.mkdir(parents=True, exist_ok=True)
    lock_path = source.parent / ".masih_guard_instance.lock"
    handle = open(lock_path, "a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise RuntimeError(
            "Another MASIH GUARD process already holds the polling lock for this data directory."
        ) from exc
    handle.seek(0)
    handle.truncate()
    handle.write(f"pid={os.getpid()}\n")
    handle.flush()
    _LOCK_HANDLE = handle
    return True


def release_instance_lock():
    global _LOCK_HANDLE
    handle = _LOCK_HANDLE
    _LOCK_HANDLE = None
    if handle is None:
        return
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()
