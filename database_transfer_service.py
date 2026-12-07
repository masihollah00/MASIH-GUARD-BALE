"""Safe full-database snapshot and restore helpers for MASIH GUARD."""
import os
import sqlite3
import tempfile
from pathlib import Path

import database


REQUIRED_TABLES = {"users", "groups", "audit_logs", "settings", "bot_admins"}


def create_database_snapshot():
    """Create a consistent SQLite snapshot, including committed WAL data."""
    source = Path(database.DB_PATH)
    if not source.is_file():
        raise FileNotFoundError("database file does not exist")
    handle = tempfile.NamedTemporaryFile(prefix="masih_guard_export_", suffix=".sqlite3", delete=False)
    destination = Path(handle.name)
    handle.close()
    try:
        with sqlite3.connect(str(source), timeout=30) as src, sqlite3.connect(str(destination), timeout=30) as dst:
            src.backup(dst)
            integrity = dst.execute("PRAGMA integrity_check").fetchone()
            tables = {row[0] for row in dst.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()}
            if not integrity or integrity[0] != "ok" or not REQUIRED_TABLES.issubset(tables):
                raise sqlite3.DatabaseError("snapshot integrity or schema validation failed")
        try:
            os.chmod(destination, 0o600)
        except OSError:
            pass
        return destination
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def restore_database_snapshot_bytes(data, max_bytes=25 * 1024 * 1024):
    """Validate an uploaded SQLite snapshot and restore it into the active DB."""
    if not isinstance(data, (bytes, bytearray)) or not data or len(data) > max_bytes:
        raise ValueError("invalid backup size")
    current = Path(database.DB_PATH)
    current.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".masih_guard_restore_", suffix=".sqlite3", dir=str(current.parent))
    os.close(fd)
    candidate = Path(name)
    try:
        candidate.write_bytes(data)
        with sqlite3.connect(str(candidate), timeout=30) as source:
            integrity = source.execute("PRAGMA integrity_check").fetchone()
            tables = {row[0] for row in source.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()}
            if not integrity or integrity[0] != "ok":
                raise ValueError("backup integrity check failed")
            if not REQUIRED_TABLES.issubset(tables):
                raise ValueError("backup schema is not compatible")
            # SQLite's online backup API replaces the live database transactionally.
            with database.connect() as target:
                source.backup(target)
        return len(tables)
    except sqlite3.DatabaseError as exc:
        raise ValueError("uploaded file is not a valid SQLite backup") from exc
    finally:
        candidate.unlink(missing_ok=True)
