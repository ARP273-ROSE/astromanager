"""Persistent cache of file headers.

Analysing a library means reading the header of every file, and on a large
library on spinning disks that is the whole cost: one seek per file and per
pass.  This store keeps the header of each file the first time it is read,
keyed by path + size + modification time, so that

* the phases of one analysis share a single read of each file, including
  across worker processes;
* the next analysis of the same folder only reads the files that changed.

The cache lives in the user data folder, next to the main database, in its own
SQLite file: it can be deleted at any time, it only costs a re-read.
Every operation is best effort; on any error the store answers "not cached".
"""

import os
import sqlite3
import threading
import time
import zlib
from typing import Iterable, List, Optional, Tuple

_SCHEMA_VERSION = 1
_FILE_NAME = "header_cache.sqlite"
_FRESH_NS = 2_000_000_000
_MAX_ROWS = 250_000

Row = Tuple[str, int, int, str, bytes]


def _key(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


class HeaderStore:
    """One instance per process; connections are per thread."""

    def __init__(self, db_path: str):
        self.db_path = str(db_path)
        self._local = threading.local()
        self._pid = os.getpid()
        self._ok = True
        try:
            conn = self._conn()
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version != _SCHEMA_VERSION:
                conn.execute("DROP TABLE IF EXISTS headers")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS headers ("
                " path TEXT PRIMARY KEY, size INTEGER NOT NULL,"
                " mtime_ns INTEGER NOT NULL, fmt TEXT, data BLOB NOT NULL"
                ") WITHOUT ROWID")
            conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            # Files that no longer exist are never looked up again: start over
            # rather than let the cache grow without limit.
            if conn.execute("SELECT COUNT(*) FROM headers").fetchone()[0] > _MAX_ROWS:
                conn.execute("DELETE FROM headers")
            conn.commit()
        except sqlite3.Error:
            self._ok = False

    def _conn(self) -> sqlite3.Connection:
        # A connection must not cross a fork: reopen in the child.
        if self._pid != os.getpid():
            self._local = threading.local()
            self._pid = os.getpid()
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.db_path, timeout=30)
            try:
                conn.execute("PRAGMA journal_mode = WAL")
                conn.execute("PRAGMA synchronous = NORMAL")
            except sqlite3.Error:
                pass
            self._local.conn = conn
        return conn

    # -- reading -----------------------------------------------------------

    def get(self, path) -> Optional[Tuple[str, str]]:
        """Return (header_text, format) when the file is cached and unchanged."""
        if not self._ok:
            return None
        try:
            st = os.stat(path)
            row = self._conn().execute(
                "SELECT size, mtime_ns, fmt, data FROM headers WHERE path = ?",
                (_key(path),)).fetchone()
            if row is None or row[0] != st.st_size or row[1] != st.st_mtime_ns:
                return None
            return zlib.decompress(row[3]).decode("utf-8"), row[2] or ""
        except (OSError, sqlite3.Error, zlib.error, UnicodeError):
            return None

    def count_missing(self, paths: Iterable) -> int:
        """Number of files that would have to be read from disk."""
        if not self._ok:
            return -1
        missing = 0
        try:
            conn = self._conn()
            for path in paths:
                try:
                    st = os.stat(path)
                except OSError:
                    missing += 1
                    continue
                row = conn.execute(
                    "SELECT size, mtime_ns FROM headers WHERE path = ?",
                    (_key(path),)).fetchone()
                if row is None or row[0] != st.st_size or row[1] != st.st_mtime_ns:
                    missing += 1
        except sqlite3.Error:
            return -1
        return missing

    # -- writing -----------------------------------------------------------

    @staticmethod
    def make_row(path, header_text: str, fmt: str = "") -> Optional[Row]:
        """Build a row in any process; only the owner of the store writes it."""
        try:
            st = os.stat(path)
            # A file written an instant ago could be rewritten within the same
            # clock tick, with the same size: it is not cached yet.
            if abs(time.time_ns() - st.st_mtime_ns) < _FRESH_NS:
                return None
            return (_key(path), st.st_size, st.st_mtime_ns, fmt or "",
                    zlib.compress(header_text.encode("utf-8"), 3))
        except (OSError, UnicodeError):
            return None

    def put_many(self, rows: List[Row]) -> None:
        if not self._ok or not rows:
            return
        try:
            conn = self._conn()
            conn.executemany(
                "INSERT OR REPLACE INTO headers (path, size, mtime_ns, fmt, data)"
                " VALUES (?, ?, ?, ?, ?)", rows)
            conn.commit()
        except sqlite3.Error:
            pass

    def clear(self) -> None:
        if not self._ok:
            return
        try:
            conn = self._conn()
            conn.execute("DELETE FROM headers")
            conn.commit()
            conn.execute("VACUUM")
        except sqlite3.Error:
            pass

    def __len__(self) -> int:
        try:
            return self._conn().execute("SELECT COUNT(*) FROM headers").fetchone()[0]
        except sqlite3.Error:
            return 0


_store: Optional[HeaderStore] = None
_store_tried = False
_store_lock = threading.Lock()


def get_store() -> Optional[HeaderStore]:
    """The store of the user data folder, or None when it cannot be used.

    Set ASTROMANAGER_NO_HEADER_CACHE=1 to read every file every time.
    """
    global _store, _store_tried
    if _store_tried:
        return _store
    with _store_lock:
        if _store_tried:
            return _store
        store = None
        if not os.environ.get("ASTROMANAGER_NO_HEADER_CACHE"):
            try:
                from core.database import DB_DIR
                os.makedirs(DB_DIR, exist_ok=True)
                candidate = HeaderStore(os.path.join(str(DB_DIR), _FILE_NAME))
                if candidate._ok:
                    store = candidate
            except Exception:
                store = None
        _store = store
        _store_tried = True
    return _store


def reset_store() -> None:
    """Forget the opened store (tests, change of data folder)."""
    global _store, _store_tried
    with _store_lock:
        _store = None
        _store_tried = False
