"""Private, atomic SQLite backups for MASIH GUARD.

Backups stay on the host's local disk. Hosts with ephemeral filesystems still
need a persistent volume or an external backup destination.
"""
import os
import sqlite3
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import database


BACKUP_PREFIX = "masih_guard_"
_LAST_SUCCESS_DAY = None
_LAST_ATTEMPT_MONOTONIC = 0.0


def backup_directory(db_path=None):
    source = Path(db_path or database.DB_PATH)
    configured = os.getenv("DATABASE_BACKUP_DIR", "").strip()
    return Path(configured) if configured else source.parent / "backups"


def _retention_days():
    try:
        value = int(os.getenv("DATABASE_BACKUP_RETENTION_DAYS", "7"))
    except (TypeError, ValueError):
        value = 7
    return max(3, min(value, 30))


def _integrity(path):
    with sqlite3.connect(str(path), timeout=30) as db:
        row = db.execute("PRAGMA integrity_check").fetchone()
        return bool(row and row[0] == "ok")


def run_database_maintenance(now=None):
    """Create at most one verified, atomic backup per UTC day and prune old copies."""
    global _LAST_SUCCESS_DAY, _LAST_ATTEMPT_MONOTONIC
    source = Path(database.DB_PATH)
    if not source.is_file():
        return {"created": False, "reason": "database_missing", "latest": None, "count": 0}
    stamp = now or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    day = stamp.astimezone(timezone.utc).strftime("%Y%m%d")
    if now is None and _LAST_SUCCESS_DAY == day:
        return get_backup_status()
    if now is None and time.monotonic() - _LAST_ATTEMPT_MONOTONIC < 300:
        status = get_backup_status()
        status["reason"] = "retry_throttled"
        return status
    _LAST_ATTEMPT_MONOTONIC = time.monotonic()
    folder = backup_directory(source)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    destination = folder / f"{BACKUP_PREFIX}{day}.sqlite3"
    temporary = folder / f".{BACKUP_PREFIX}{day}.tmp"
    if destination.exists() and destination.stat().st_size > 0:
        try:
            if _integrity(destination):
                _prune(folder, stamp)
                _LAST_SUCCESS_DAY = day
                return get_backup_status()
        except sqlite3.Error:
            pass
    if temporary.exists():
        temporary.unlink()
    source_db = sqlite3.connect(str(source), timeout=30)
    target_db = sqlite3.connect(str(temporary), timeout=30)
    try:
        source_db.backup(target_db)
        result = target_db.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise sqlite3.DatabaseError("backup integrity check failed")
        target_db.commit()
    finally:
        target_db.close()
        source_db.close()
    try:
        os.chmod(temporary, 0o600)
    except OSError:
        pass
    os.replace(temporary, destination)
    _prune(folder, stamp)
    _LAST_SUCCESS_DAY = day
    return get_backup_status()


def _prune(folder, now):
    cutoff = now.astimezone(timezone.utc).date() - timedelta(days=_retention_days() - 1)
    for path in folder.glob(f"{BACKUP_PREFIX}????????.sqlite3"):
        try:
            day = datetime.strptime(path.name[len(BACKUP_PREFIX):-8], "%Y%m%d").date()
            if day < cutoff:
                path.unlink()
        except (ValueError, OSError):
            continue


def get_latest_backup_path():
    """Return the newest verified-backup candidate path, if one exists."""
    folder = backup_directory()
    files = sorted(
        (p for p in folder.glob(f"{BACKUP_PREFIX}????????.sqlite3") if p.is_file()),
        key=lambda p: p.name,
    ) if folder.exists() else []
    for candidate in reversed(files):
        try:
            if candidate.stat().st_size > 0 and _integrity(candidate):
                return candidate
        except (OSError, sqlite3.Error):
            continue
    return None


def get_backup_status():
    folder = backup_directory()
    files = sorted(
        (p for p in folder.glob(f"{BACKUP_PREFIX}????????.sqlite3") if p.is_file()),
        key=lambda p: p.name,
    ) if folder.exists() else []
    latest = files[-1].name[len(BACKUP_PREFIX):-8] if files else None
    return {
        "directory_ready": folder.is_dir(),
        "count": len(files),
        "latest": latest,
        "latest_bytes": files[-1].stat().st_size if files else 0,
        "retention_days": _retention_days(),
    }
