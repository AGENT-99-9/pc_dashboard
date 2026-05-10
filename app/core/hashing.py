"""
DiskInsight AI - File Hashing Engine

Efficient SHA256 hashing with size-first grouping optimization:
1. Group files by size (files with unique sizes can't be duplicates)
2. Only hash files that share a size with at least one other file
3. Use partial hashing (first 4KB + last 4KB) as a fast pre-filter
4. Full hash only when partial hashes match

Uses ThreadPoolExecutor for parallel hashing to maximize I/O throughput.
"""

import hashlib
import os
from typing import List, Tuple, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from PyQt6.QtCore import QThread, pyqtSignal
from app.db.database import Database
from app.utils.file_utils import is_readable
from app.utils.logger import log


# Size of partial hash chunks (first + last)
PARTIAL_CHUNK_SIZE = 4096
# Full hash buffer size
FULL_HASH_BUFFER = 65536  # 64 KB


def compute_partial_hash(filepath: str) -> Optional[str]:
    """
    Compute a quick partial hash: SHA256 of the first and last 4KB.
    This serves as a fast pre-filter before full hashing.
    
    Returns None if the file cannot be read.
    """
    try:
        file_size = os.path.getsize(filepath)
        hasher = hashlib.sha256()

        with open(filepath, 'rb') as f:
            # Read first chunk
            hasher.update(f.read(PARTIAL_CHUNK_SIZE))

            # Read last chunk (if file is large enough)
            if file_size > PARTIAL_CHUNK_SIZE * 2:
                f.seek(-PARTIAL_CHUNK_SIZE, 2)
                hasher.update(f.read(PARTIAL_CHUNK_SIZE))

        return hasher.hexdigest()
    except (OSError, PermissionError, IOError) as e:
        log.debug(f"Cannot partial-hash {filepath}: {e}")
        return None


def compute_full_hash(filepath: str) -> Optional[str]:
    """
    Compute the full SHA256 hash of a file.
    
    Returns None if the file cannot be read.
    """
    try:
        hasher = hashlib.sha256()
        with open(filepath, 'rb') as f:
            while True:
                chunk = f.read(FULL_HASH_BUFFER)
                if not chunk:
                    break
                hasher.update(chunk)
        return hasher.hexdigest()
    except (OSError, PermissionError, IOError) as e:
        log.debug(f"Cannot hash {filepath}: {e}")
        return None


class HashingThread(QThread):
    """
    Background thread for computing file hashes.
    
    Uses the optimized size-first grouping approach:
    1. Query DB for sizes with multiple files
    2. Partial hash those candidates
    3. Full hash only where partial hashes match
    
    Signals:
        progress_updated(int, int): files_hashed, total_candidates
        hashing_complete(): when all hashing is done
        hashing_error(str): on failure
    """

    progress_updated = pyqtSignal(int, int)   # hashed, total
    hashing_complete = pyqtSignal()
    hashing_error = pyqtSignal(str)

    MAX_WORKERS = 4

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        """Execute the hashing pipeline."""
        try:
            log.info("Starting duplicate detection hashing...")

            # Step 1: Get size groups with multiple files
            candidates = self.db.get_duplicate_candidates()
            if not candidates:
                log.info("No duplicate candidates found (all files have unique sizes)")
                self.hashing_complete.emit()
                return

            total_candidate_files = sum(cnt for _, cnt in candidates)
            log.info(f"Found {len(candidates)} size groups, {total_candidate_files} candidate files")

            hashed_count = 0

            for file_size, count in candidates:
                if self._cancelled:
                    return

                files = self.db.get_files_by_size(file_size)
                file_paths = [f['path'] for f in files if is_readable(f['path'])]

                if len(file_paths) < 2:
                    hashed_count += len(file_paths)
                    continue

                # Step 2: Partial hash for fast pre-filtering
                partial_hashes = {}
                for fp in file_paths:
                    if self._cancelled:
                        return
                    ph = compute_partial_hash(fp)
                    if ph:
                        partial_hashes.setdefault(ph, []).append(fp)

                # Step 3: Full hash only where partial hashes match
                hash_updates = []
                for partial_hash, matching_files in partial_hashes.items():
                    if len(matching_files) < 2:
                        hashed_count += 1
                        continue

                    # Full hash these files
                    with ThreadPoolExecutor(max_workers=self.MAX_WORKERS) as executor:
                        futures = {
                            executor.submit(compute_full_hash, fp): fp
                            for fp in matching_files
                        }
                        for future in as_completed(futures):
                            if self._cancelled:
                                return
                            fp = futures[future]
                            full_hash = future.result()
                            if full_hash:
                                hash_updates.append((full_hash, fp))
                            hashed_count += 1
                            self.progress_updated.emit(hashed_count, total_candidate_files)

                # Batch update hashes in DB
                if hash_updates:
                    self.db.update_file_hashes_batch(hash_updates)

            log.info(f"Hashing complete: {hashed_count} files processed")
            self.hashing_complete.emit()

        except Exception as e:
            log.error(f"Hashing failed: {e}", exc_info=True)
            self.hashing_error.emit(str(e))
