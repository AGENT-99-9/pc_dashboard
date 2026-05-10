"""
DiskInsight AI - Database Layer

SQLite database for persisting scan results, enabling fast queries
across millions of file records without re-scanning.

Uses WAL mode for concurrent read/write and batch inserts for performance.
"""

import sqlite3
import os
import threading
from typing import List, Optional, Tuple, Dict
from contextlib import contextmanager
from app.utils.logger import log
from app.db.models import FileNode, FolderNode, DuplicateGroup


class Database:
    """Thread-safe SQLite database for DiskInsight scan data."""

    # Schema version for future migrations
    SCHEMA_VERSION = 1

    def __init__(self, db_path: str = None):
        """
        Initialize the database connection.

        Args:
            db_path: Path to the SQLite database file.
                     Defaults to ~/.diskinsight/diskinsight.db
        """
        if db_path is None:
            db_dir = os.path.join(os.path.expanduser("~"), ".diskinsight")
            os.makedirs(db_dir, exist_ok=True)
            db_path = os.path.join(db_dir, "diskinsight.db")

        self.db_path = db_path
        self._local = threading.local()
        self._init_db()
        log.info(f"Database initialized at {self.db_path}")

    def _get_connection(self) -> sqlite3.Connection:
        """Get a thread-local database connection."""
        if not hasattr(self._local, 'connection') or self._local.connection is None:
            conn = sqlite3.connect(self.db_path, timeout=30)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA cache_size=-64000")  # 64MB cache
            conn.execute("PRAGMA temp_store=MEMORY")
            conn.execute("PRAGMA mmap_size=268435456")  # 256MB mmap
            conn.row_factory = sqlite3.Row
            self._local.connection = conn
        return self._local.connection

    @contextmanager
    def _cursor(self):
        """Context manager for database cursor with auto-commit."""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            yield cursor
            conn.commit()
        except Exception as e:
            conn.rollback()
            log.error(f"Database error: {e}")
            raise

    def _init_db(self):
        """Create database tables if they don't exist."""
        with self._cursor() as cur:
            cur.executescript("""
                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT UNIQUE NOT NULL,
                    size INTEGER DEFAULT 0,
                    modified REAL,
                    type TEXT DEFAULT '',
                    hash TEXT,
                    parent_folder TEXT DEFAULT '',
                    scan_id TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS folders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT UNIQUE NOT NULL,
                    total_size INTEGER DEFAULT 0,
                    file_count INTEGER DEFAULT 0,
                    subfolder_count INTEGER DEFAULT 0,
                    scan_id TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS scan_meta (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scan_id TEXT UNIQUE NOT NULL,
                    root_path TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    total_files INTEGER DEFAULT 0,
                    total_folders INTEGER DEFAULT 0,
                    total_size INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'running'
                );

                CREATE INDEX IF NOT EXISTS idx_files_path ON files(path);
                CREATE INDEX IF NOT EXISTS idx_files_size ON files(size DESC);
                CREATE INDEX IF NOT EXISTS idx_files_type ON files(type);
                CREATE INDEX IF NOT EXISTS idx_files_hash ON files(hash);
                CREATE INDEX IF NOT EXISTS idx_files_parent ON files(parent_folder);
                CREATE INDEX IF NOT EXISTS idx_files_modified ON files(modified);
                CREATE INDEX IF NOT EXISTS idx_folders_path ON folders(path);
                CREATE INDEX IF NOT EXISTS idx_folders_size ON folders(total_size DESC);
            """)

    # ─── Bulk Operations ──────────────────────────────────────────────────

    def insert_files_batch(self, files: List[dict], scan_id: str = ""):
        """
        Insert a batch of file records efficiently.

        Args:
            files: List of dicts with keys: path, size, modified, type, hash, parent_folder
            scan_id: ID of the current scan session
        """
        if not files:
            return

        with self._cursor() as cur:
            cur.executemany(
                """INSERT OR REPLACE INTO files 
                   (path, size, modified, type, hash, parent_folder, scan_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                [(
                    f['path'], f.get('size', 0), f.get('modified'),
                    f.get('type', ''), f.get('hash'), f.get('parent_folder', ''),
                    scan_id
                ) for f in files]
            )
        log.debug(f"Inserted batch of {len(files)} files")

    def insert_folder(self, path: str, total_size: int, file_count: int = 0,
                      subfolder_count: int = 0, scan_id: str = ""):
        """Insert or update a folder record."""
        with self._cursor() as cur:
            cur.execute(
                """INSERT OR REPLACE INTO folders 
                   (path, total_size, file_count, subfolder_count, scan_id)
                   VALUES (?, ?, ?, ?, ?)""",
                (path, total_size, file_count, subfolder_count, scan_id)
            )

    def insert_folders_batch(self, folders: List[dict], scan_id: str = ""):
        """Insert a batch of folder records."""
        if not folders:
            return
        with self._cursor() as cur:
            cur.executemany(
                """INSERT OR REPLACE INTO folders 
                   (path, total_size, file_count, subfolder_count, scan_id)
                   VALUES (?, ?, ?, ?, ?)""",
                [(
                    f['path'], f.get('total_size', 0), f.get('file_count', 0),
                    f.get('subfolder_count', 0), scan_id
                ) for f in folders]
            )

    # ─── Query Operations ─────────────────────────────────────────────────

    def get_largest_files(self, limit: int = 100, min_size: int = 0) -> List[dict]:
        """Get the largest files, ordered by size descending."""
        with self._cursor() as cur:
            cur.execute(
                """SELECT path, size, modified, type, hash 
                   FROM files WHERE size >= ? 
                   ORDER BY size DESC LIMIT ?""",
                (min_size, limit)
            )
            return [dict(row) for row in cur.fetchall()]

    def get_files_by_type(self, file_type: str, limit: int = 100) -> List[dict]:
        """Get files of a specific type."""
        with self._cursor() as cur:
            cur.execute(
                """SELECT path, size, modified, type 
                   FROM files WHERE type = ? 
                   ORDER BY size DESC LIMIT ?""",
                (file_type, limit)
            )
            return [dict(row) for row in cur.fetchall()]

    def get_type_distribution(self) -> List[dict]:
        """Get file count and total size grouped by file type."""
        with self._cursor() as cur:
            cur.execute(
                """SELECT type, COUNT(*) as count, SUM(size) as total_size 
                   FROM files GROUP BY type 
                   ORDER BY total_size DESC"""
            )
            return [dict(row) for row in cur.fetchall()]

    def get_duplicate_candidates(self) -> List[Tuple[int, int]]:
        """Get file sizes that have more than one file (potential duplicates)."""
        with self._cursor() as cur:
            cur.execute(
                """SELECT size, COUNT(*) as cnt 
                   FROM files WHERE size > 0 
                   GROUP BY size HAVING cnt > 1 
                   ORDER BY size DESC"""
            )
            return [(row['size'], row['cnt']) for row in cur.fetchall()]

    def get_files_by_size(self, size: int) -> List[dict]:
        """Get all files with a specific size."""
        with self._cursor() as cur:
            cur.execute(
                "SELECT path, size, modified, type, hash FROM files WHERE size = ?",
                (size,)
            )
            return [dict(row) for row in cur.fetchall()]

    def get_duplicates(self) -> List[DuplicateGroup]:
        """Get all duplicate file groups (files with matching hashes)."""
        with self._cursor() as cur:
            cur.execute(
                """SELECT hash, size, COUNT(*) as cnt 
                   FROM files 
                   WHERE hash IS NOT NULL AND hash != '' 
                   GROUP BY hash HAVING cnt > 1 
                   ORDER BY (size * cnt) DESC"""
            )
            groups = []
            for row in cur.fetchall():
                cur2 = self._get_connection().cursor()
                cur2.execute(
                    "SELECT path FROM files WHERE hash = ?", (row['hash'],)
                )
                files = [r['path'] for r in cur2.fetchall()]
                groups.append(DuplicateGroup(
                    file_hash=row['hash'],
                    size=row['size'],
                    files=files
                ))
            return groups

    def update_file_hash(self, path: str, file_hash: str):
        """Update the hash for a specific file."""
        with self._cursor() as cur:
            cur.execute(
                "UPDATE files SET hash = ? WHERE path = ?",
                (file_hash, path)
            )

    def update_file_hashes_batch(self, updates: List[Tuple[str, str]]):
        """Batch update hashes. Each tuple is (hash, path)."""
        if not updates:
            return
        with self._cursor() as cur:
            cur.executemany(
                "UPDATE files SET hash = ? WHERE path = ?",
                updates
            )

    def get_folder_children(self, folder_path: str) -> Tuple[List[dict], List[dict]]:
        """
        Get immediate child folders and files for a given folder path.
        Used for lazy loading the tree view.
        """
        # Normalize the folder path
        if not folder_path.endswith(os.sep):
            folder_path_sep = folder_path + os.sep
        else:
            folder_path_sep = folder_path

        with self._cursor() as cur:
            # Child folders
            cur.execute(
                """SELECT path, total_size, file_count, subfolder_count 
                   FROM folders 
                   WHERE path LIKE ? AND path NOT LIKE ?
                   AND path != ?
                   ORDER BY path""",
                (folder_path_sep + '%', folder_path_sep + '%' + os.sep + '%', folder_path)
            )
            child_folders = [dict(row) for row in cur.fetchall()]

            # Child files
            cur.execute(
                """SELECT path, size, modified, type 
                   FROM files WHERE parent_folder = ?
                   ORDER BY size DESC""",
                (folder_path,)
            )
            child_files = [dict(row) for row in cur.fetchall()]

        return child_folders, child_files

    def get_total_stats(self) -> dict:
        """Get overall scan statistics."""
        with self._cursor() as cur:
            cur.execute("SELECT COUNT(*) as cnt, COALESCE(SUM(size), 0) as total FROM files")
            file_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) as cnt FROM folders")
            folder_row = cur.fetchone()

            return {
                'total_files': file_row['cnt'],
                'total_size': file_row['total'],
                'total_folders': folder_row['cnt'],
            }

    def search_files(self, query: str, limit: int = 200) -> List[dict]:
        """Search files by path pattern."""
        with self._cursor() as cur:
            cur.execute(
                """SELECT path, size, modified, type 
                   FROM files WHERE path LIKE ? 
                   ORDER BY size DESC LIMIT ?""",
                (f'%{query}%', limit)
            )
            return [dict(row) for row in cur.fetchall()]

    def get_old_files(self, days: int = 365, limit: int = 100) -> List[dict]:
        """Get files not modified in the given number of days."""
        import time
        cutoff = time.time() - (days * 86400)
        with self._cursor() as cur:
            cur.execute(
                """SELECT path, size, modified, type 
                   FROM files WHERE modified < ? AND modified IS NOT NULL
                   ORDER BY size DESC LIMIT ?""",
                (cutoff, limit)
            )
            return [dict(row) for row in cur.fetchall()]

    def get_files_by_extension(self, ext: str, limit: int = 100) -> List[dict]:
        """Get files with a specific extension."""
        with self._cursor() as cur:
            cur.execute(
                """SELECT path, size, modified, type 
                   FROM files WHERE path LIKE ? 
                   ORDER BY size DESC LIMIT ?""",
                (f'%.{ext}', limit)
            )
            return [dict(row) for row in cur.fetchall()]

    # ─── Maintenance ──────────────────────────────────────────────────────

    def clear_all(self):
        """Clear all scan data."""
        with self._cursor() as cur:
            cur.execute("DELETE FROM files")
            cur.execute("DELETE FROM folders")
            cur.execute("DELETE FROM scan_meta")
        log.info("Database cleared")

    def clear_scan(self, scan_id: str):
        """Clear data for a specific scan."""
        with self._cursor() as cur:
            cur.execute("DELETE FROM files WHERE scan_id = ?", (scan_id,))
            cur.execute("DELETE FROM folders WHERE scan_id = ?", (scan_id,))
            cur.execute("DELETE FROM scan_meta WHERE scan_id = ?", (scan_id,))

    def get_file_count(self) -> int:
        """Get total number of files in database."""
        with self._cursor() as cur:
            cur.execute("SELECT COUNT(*) as cnt FROM files")
            return cur.fetchone()['cnt']

    def close(self):
        """Close the thread-local connection."""
        if hasattr(self._local, 'connection') and self._local.connection:
            self._local.connection.close()
            self._local.connection = None
