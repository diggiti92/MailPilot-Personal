"""Bounded local cache keyed by content and component revision."""
import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from storage_maintenance import can_rewrite_database, sqlite_size


DEFAULT_CACHE_SIZE = 32 * 1024 * 1024

def fingerprint(path):
    try:
        p=Path(path);s=p.stat();return [str(p.resolve()),s.st_size,s.st_mtime_ns]
    except (OSError,TypeError):return [str(path),'missing']

def cache_key(*values):return hashlib.sha256(json.dumps(values,ensure_ascii=False,sort_keys=True).encode()).hexdigest()

class AnalysisCache:
    def __init__(self, path, max_bytes=DEFAULT_CACHE_SIZE):
        self.lock = threading.RLock()
        self.limit = max_bytes
        self.path = Path(path)
        # SQLite headers, indexes and partially used pages need some spare space.
        self.disk_limit = max_bytes + max(max_bytes // 8, 1024 * 1024)
        self.db = None
        try:
            self.db = sqlite3.connect(path, check_same_thread=False)
            with self.db:
                self.db.execute('CREATE TABLE IF NOT EXISTS cache (kind TEXT,key TEXT,value TEXT,size INTEGER,used REAL,PRIMARY KEY(kind,key))')
                self.db.execute('CREATE INDEX IF NOT EXISTS cache_used ON cache(used)')
                self._trim(self.limit)
            self._compact()
            self._limit_pages()
        except (sqlite3.Error, OSError):
            if self.db is not None:
                self.db.close()
                self.db = None

    def _trim(self, limit):
        total = self.db.execute('SELECT COALESCE(SUM(size),0) FROM cache').fetchone()[0]
        while total > limit:
            kind, key, size = self.db.execute(
                'SELECT kind,key,size FROM cache ORDER BY used,kind,key LIMIT 1'
            ).fetchone()
            self.db.execute('DELETE FROM cache WHERE kind=? AND key=?', (kind, key))
            total -= size

    def _compact(self):
        size = sqlite_size(self.path)
        if size <= self.disk_limit:
            return True
        if self.db.execute('PRAGMA journal_mode').fetchone()[0] == 'wal':
            self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        if sqlite_size(self.path) <= self.disk_limit:
            return True
        if not self.db.execute('PRAGMA freelist_count').fetchone()[0] or not can_rewrite_database(self.path):
            return False
        self.db.execute('VACUUM')
        if self.db.execute('PRAGMA journal_mode').fetchone()[0] == 'wal':
            self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        self._limit_pages()
        return sqlite_size(self.path) <= self.disk_limit

    def _limit_pages(self):
        page_size = self.db.execute('PRAGMA page_size').fetchone()[0]
        self.db.execute(f'PRAGMA max_page_count={self.disk_limit // page_size}')

    def get(self, kind, key):
        with self.lock:
            if self.db is None:
                return None
            try:
                row = self.db.execute('SELECT value FROM cache WHERE kind=? AND key=?', (kind, key)).fetchone()
            except sqlite3.Error:
                return None
            if row:
                try:
                    with self.db:
                        self.db.execute('UPDATE cache SET used=? WHERE kind=? AND key=?', (time.time(), kind, key))
                except sqlite3.Error:
                    pass
                return row[0]

    def put(self, kind, key, value):
        size = len(value.encode())
        if size > min(self.limit, 8 * 1024 * 1024):
            return
        with self.lock:
            if self.db is None:
                return
            try:
                if not self._compact():
                    return
                with self.db:
                    self.db.execute('DELETE FROM cache WHERE kind=? AND key=?', (kind, key))
                    self._trim(self.limit - size)
                    self.db.execute('INSERT INTO cache VALUES (?,?,?,?,?)', (kind, key, value, size, time.time()))
                self._compact()
            except (sqlite3.Error, OSError):
                # An unavailable cache must not prevent the actual analysis.
                return
