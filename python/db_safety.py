"""Keep the meeting list through a damaged database: a copy a day beside it, on this Mac, readable by this
account only, and put back at start when the database can no longer be read. Imports nothing that opens it."""
from __future__ import annotations

import os
import sqlite3
import sys
import time
from pathlib import Path

KEEP = 2
DAY_S = 24 * 60 * 60


def copies(path: Path) -> list[Path]:
    """Newest first."""
    return sorted(path.parent.glob(f"{path.name}.copy-*"), key=lambda p: p.name, reverse=True)


def _damaged(path: Path) -> bool:
    """Not a database, or a broken one. Locked, missing or not permitted is something else."""
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            return conn.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok"
        finally:
            conn.close()
    except sqlite3.OperationalError:
        return False
    except sqlite3.DatabaseError:
        return True


def repair_at_start(path: Path) -> str | None:
    """None when all is well, else "restored" (from a copy) or "new" (there was no copy). The damaged
    file is moved aside, never deleted."""
    if not path.is_file() or not path.stat().st_size or not _damaged(path):
        return None
    aside = time.strftime("%Y%m%dT%H%M%S")
    for suffix in ("", "-wal", "-shm"):
        part = path.with_name(path.name + suffix)
        if part.exists():
            part.rename(path.with_name(f"{path.name}.damaged-{aside}{suffix}"))
    for copy in copies(path):
        if not _damaged(copy):
            _copy(copy, path)
            return "restored"
    return "new"


def _copy(source: Path, target: Path) -> None:
    partial = target.with_name(target.name + ".partial")
    partial.unlink(missing_ok=True)
    os.close(os.open(partial, os.O_CREAT | os.O_WRONLY, 0o600))
    src, dst = sqlite3.connect(source, timeout=30), sqlite3.connect(partial)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    partial.replace(target)


def copy_if_due(path: Path, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    if not path.is_file() or any(now - p.stat().st_mtime < DAY_S for p in copies(path)[:1]):
        return False
    _copy(path, path.with_name(time.strftime(f"{path.name}.copy-%Y%m%dT%H%M%S", time.localtime(now))))
    for old in copies(path)[KEEP:]:
        old.unlink(missing_ok=True)
    return True


def erase_leftovers(path: Path) -> bool:
    """SQLite keeps deleted text in the file's unused space, and in its -wal file, until something overwrites it.
    Rebuild the file without it. False when another process kept it busy or the disk is full: what was deleted
    is gone from the lists either way, and the next deletion tries again."""
    if not path.is_file():
        return True
    try:
        conn = sqlite3.connect(path, timeout=10)
        try:
            conn.execute("PRAGMA secure_delete=ON")
            conn.execute("VACUUM")
            busy = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as exc:
        print(f"[deletion] could not clear {path.name}: {exc}", file=sys.stderr)
        return False
    if busy:
        print(f"[deletion] {path.name} was busy; its log is cleared later", file=sys.stderr)
    return not busy


def forget_copies(path: Path) -> None:
    """The user deleted a meeting: no copy may keep it. A fresh one is made instead."""
    for copy in copies(path):
        copy.unlink(missing_ok=True)
    copy_if_due(path)
