"""
DiskInsight AI - Data Models

Defines data classes used throughout the application for
representing files, folders, scan results, and trash entries.
"""

from dataclasses import dataclass, field
from typing import Optional, List
from datetime import datetime


@dataclass
class FileNode:
    """Represents a single file in the scanned filesystem."""
    path: str
    size: int = 0
    modified: Optional[float] = None
    file_type: str = ""
    file_hash: Optional[str] = None
    parent_folder: str = ""

    @property
    def modified_datetime(self) -> Optional[datetime]:
        """Return modified time as datetime object."""
        if self.modified:
            return datetime.fromtimestamp(self.modified)
        return None

    @property
    def size_human(self) -> str:
        """Return human-readable size string."""
        return format_size(self.size)

    @property
    def extension(self) -> str:
        """Return file extension without dot."""
        if '.' in self.path.split('\\')[-1].split('/')[-1]:
            return self.path.rsplit('.', 1)[-1].lower()
        return ''


@dataclass
class FolderNode:
    """Represents a folder with aggregated size information."""
    path: str
    total_size: int = 0
    file_count: int = 0
    subfolder_count: int = 0

    @property
    def size_human(self) -> str:
        return format_size(self.total_size)


@dataclass
class DuplicateGroup:
    """A group of files that are exact duplicates (same hash)."""
    file_hash: str
    size: int
    files: List[str] = field(default_factory=list)

    @property
    def wasted_space(self) -> int:
        """Space that can be recovered by deleting all but one copy."""
        return self.size * (len(self.files) - 1)


@dataclass
class TrashEntry:
    """Metadata for a file moved to the internal trash."""
    original_path: str
    trash_path: str
    size: int
    deleted_at: str
    file_hash: Optional[str] = None


@dataclass
class CleanupSuggestion:
    """An AI-generated cleanup suggestion."""
    category: str          # e.g., 'cache', 'temp', 'node_modules', 'old_files'
    description: str
    paths: List[str] = field(default_factory=list)
    total_size: int = 0
    confidence: float = 0.0  # 0.0 to 1.0

    @property
    def size_human(self) -> str:
        return format_size(self.total_size)


def format_size(size_bytes: int) -> str:
    """Convert bytes to human-readable format."""
    if size_bytes < 0:
        return "0 B"
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if abs(size_bytes) < 1024.0:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024.0
    return f"{size_bytes:.1f} PB"
