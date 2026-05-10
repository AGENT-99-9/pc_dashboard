"""
DiskInsight AI - File Scanner

Multi-threaded recursive directory scanner that walks the filesystem,
collects file metadata, and stores results in the database in batches.

Uses QThread for non-blocking UI integration and generator-based
traversal for memory efficiency with millions of files.
"""

import os
import time
import uuid
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from PyQt6.QtCore import QThread, pyqtSignal
from app.db.database import Database
from app.utils.file_utils import (
    is_symlink, is_readable, get_file_type, safe_stat,
    is_cache_or_temp
)
from app.utils.logger import log


class ScannerThread(QThread):
    """
    Background thread that recursively scans a directory tree.

    Signals:
        progress_updated(int, int, str): files_scanned, folders_scanned, current_path
        scan_complete(str): scan_id when finished
        scan_error(str): error message if scan fails
        stats_updated(int, int): total_files, total_size
    """

    progress_updated = pyqtSignal(int, int, str)   # files, folders, current_path
    scan_complete = pyqtSignal(str)                  # scan_id
    scan_error = pyqtSignal(str)                     # error message
    stats_updated = pyqtSignal(int, int)             # total_files, total_size (bytes)

    # Batch size for DB inserts
    BATCH_SIZE = 1000
    # Progress signal throttle (emit every N files)
    PROGRESS_INTERVAL = 50
    # Max worker threads for parallel stat calls
    MAX_WORKERS = 4

    def __init__(self, root_path: str, db: Database, parent=None):
        """
        Args:
            root_path: Directory to scan recursively.
            db: Database instance for storing results.
        """
        super().__init__(parent)
        self.root_path = os.path.abspath(root_path)
        self.db = db
        self.scan_id = str(uuid.uuid4())[:8]
        self._cancelled = False

        # Counters
        self._files_scanned = 0
        self._folders_scanned = 0
        self._total_size = 0

    def cancel(self):
        """Request cancellation of the scan."""
        self._cancelled = True
        log.info("Scan cancellation requested")

    def run(self):
        """Execute the scan in the background thread."""
        log.info(f"Starting scan: {self.root_path} (scan_id={self.scan_id})")
        start_time = time.time()

        try:
            # Clear previous data for fresh scan
            self.db.clear_all()

            file_batch = []
            folder_batch = []

            for root, dirs, files in self._walk_safe(self.root_path):
                if self._cancelled:
                    log.info("Scan cancelled by user")
                    return

                # Skip symlink directories to avoid infinite loops
                dirs[:] = [
                    d for d in dirs
                    if not is_symlink(os.path.join(root, d))
                    and is_readable(os.path.join(root, d))
                ]

                folder_size = 0
                file_count = 0

                for filename in files:
                    if self._cancelled:
                        return

                    filepath = os.path.join(root, filename)

                    # Skip symlinks
                    if is_symlink(filepath):
                        continue

                    st = safe_stat(filepath)
                    if st is None:
                        continue

                    file_size = st.st_size
                    folder_size += file_size
                    file_count += 1
                    self._total_size += file_size

                    file_batch.append({
                        'path': filepath,
                        'size': file_size,
                        'modified': st.st_mtime,
                        'type': get_file_type(filename),
                        'hash': None,
                        'parent_folder': root,
                    })

                    self._files_scanned += 1

                    # Flush batch
                    if len(file_batch) >= self.BATCH_SIZE:
                        self.db.insert_files_batch(file_batch, self.scan_id)
                        file_batch.clear()

                    # Emit progress
                    if self._files_scanned % self.PROGRESS_INTERVAL == 0:
                        self.progress_updated.emit(
                            self._files_scanned, self._folders_scanned, root
                        )
                        self.stats_updated.emit(self._files_scanned, self._total_size)

                # Record folder
                folder_batch.append({
                    'path': root,
                    'total_size': folder_size,
                    'file_count': file_count,
                    'subfolder_count': len(dirs),
                })
                self._folders_scanned += 1

                if len(folder_batch) >= self.BATCH_SIZE:
                    self.db.insert_folders_batch(folder_batch, self.scan_id)
                    folder_batch.clear()

            # Flush remaining
            if file_batch:
                self.db.insert_files_batch(file_batch, self.scan_id)
            if folder_batch:
                self.db.insert_folders_batch(folder_batch, self.scan_id)

            # Aggregate folder sizes (bottom-up)
            self._aggregate_folder_sizes()

            elapsed = time.time() - start_time
            log.info(
                f"Scan complete: {self._files_scanned} files, "
                f"{self._folders_scanned} folders in {elapsed:.1f}s"
            )
            self.stats_updated.emit(self._files_scanned, self._total_size)
            self.scan_complete.emit(self.scan_id)

        except Exception as e:
            log.error(f"Scan failed: {e}", exc_info=True)
            self.scan_error.emit(str(e))

    def _walk_safe(self, path: str):
        """
        Generator-based directory walker with error handling.
        Skips directories that can't be read.
        """
        try:
            for entry in os.walk(path, topdown=True, followlinks=False):
                yield entry
        except PermissionError as e:
            log.warning(f"Permission denied: {e}")
        except OSError as e:
            log.warning(f"OS error during walk: {e}")

    def _aggregate_folder_sizes(self):
        """
        Re-aggregate folder sizes bottom-up to include nested subfolder sizes.
        This ensures parent folders show the total size of all descendants.
        """
        try:
            conn = self.db._get_connection()
            cur = conn.cursor()

            # Get all folders ordered by path depth (deepest first)
            cur.execute(
                """SELECT path, total_size FROM folders ORDER BY LENGTH(path) DESC"""
            )
            folders = cur.fetchall()

            folder_sizes = {}
            for row in folders:
                folder_sizes[row['path']] = row['total_size']

            # Propagate sizes upward
            for folder_path, direct_size in list(folder_sizes.items()):
                parent = os.path.dirname(folder_path)
                if parent in folder_sizes and parent != folder_path:
                    folder_sizes[parent] += direct_size

            # Update database with aggregated sizes
            updates = [(size, path) for path, size in folder_sizes.items()]
            if updates:
                cur.executemany(
                    "UPDATE folders SET total_size = ? WHERE path = ?",
                    updates
                )
                conn.commit()

            log.debug("Folder sizes aggregated successfully")
        except Exception as e:
            log.error(f"Error aggregating folder sizes: {e}")
