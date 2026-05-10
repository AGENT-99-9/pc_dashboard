"""
DiskInsight AI - File Utilities

Provides safe file operations, path validation, permission checks,
symlink detection, and protected path enforcement.
"""

import os
import sys
import stat
from typing import List, Set
from app.utils.logger import log


# ─── Protected Paths ─────────────────────────────────────────────────────────
# These directories should NEVER be modified or deleted.

if sys.platform == 'win32':
    PROTECTED_PATHS: Set[str] = {
        os.path.normpath(p).lower() for p in [
            os.environ.get('SYSTEMROOT', r'C:\Windows'),
            os.path.join(os.environ.get('SYSTEMROOT', r'C:\Windows'), 'System32'),
            os.path.join(os.environ.get('SYSTEMROOT', r'C:\Windows'), 'SysWOW64'),
            r'C:\Program Files',
            r'C:\Program Files (x86)',
            os.environ.get('SYSTEMDRIVE', 'C:') + '\\',
            r'C:\ProgramData',
            r'C:\Recovery',
            r'C:\$Recycle.Bin',
        ]
    }
else:
    PROTECTED_PATHS: Set[str] = {
        '/', '/bin', '/sbin', '/usr', '/usr/bin', '/usr/sbin',
        '/lib', '/lib64', '/etc', '/boot', '/dev', '/proc', '/sys',
        '/var', '/run', '/snap',
    }

# Patterns that indicate cache / temp folders for AI suggestions
CACHE_PATTERNS = {
    'node_modules', '__pycache__', '.cache', '.tmp', 'temp', 'tmp',
    '.pytest_cache', '.mypy_cache', '.tox', '.nox',
    'bower_components', '.gradle', '.maven',
    'thumbs.db', 'desktop.ini',
}

LOG_PATTERNS = {'*.log', '*.log.*', '*.old', '*.bak', '*.swp'}

TEMP_EXTENSIONS = {
    'tmp', 'temp', 'bak', 'old', 'swp', 'swo',
    'pyc', 'pyo', 'class', 'o', 'obj',
}


def is_protected_path(path: str) -> bool:
    """
    Check if a path is in the protected list.

    Args:
        path: File or directory path to check.

    Returns:
        True if the path should be protected from modification.
    """
    normalized = os.path.normpath(os.path.abspath(path))
    if sys.platform == 'win32':
        normalized = normalized.lower()

    for protected in PROTECTED_PATHS:
        if normalized == protected or normalized.startswith(protected + os.sep):
            # Allow scanning inside protected paths, but not modifying them
            if normalized == protected:
                return True
    return False


def is_protected_path_strict(path: str) -> bool:
    """
    Strict check – returns True if the path IS or is INSIDE a system-critical directory.
    Used before any destructive operation.
    """
    normalized = os.path.normpath(os.path.abspath(path))
    if sys.platform == 'win32':
        normalized = normalized.lower()
    for protected in PROTECTED_PATHS:
        if normalized == protected or normalized.startswith(protected + os.sep):
            return True
    return False


def is_symlink(path: str) -> bool:
    """Check if a path is a symbolic link or junction point."""
    try:
        return os.path.islink(path)
    except (OSError, ValueError):
        return False


def is_readable(path: str) -> bool:
    """Check if the current user has read permission for a path."""
    try:
        return os.access(path, os.R_OK)
    except (OSError, ValueError):
        return False


def is_writable(path: str) -> bool:
    """Check if the current user has write permission for a path."""
    try:
        return os.access(path, os.W_OK)
    except (OSError, ValueError):
        return False


def get_file_type(filename: str) -> str:
    """
    Classify a file into a broad category based on its extension.
    
    Returns one of: 'image', 'video', 'audio', 'document', 'code',
                    'archive', 'executable', 'data', 'other'
    """
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''

    TYPE_MAP = {
        # Images
        'jpg': 'image', 'jpeg': 'image', 'png': 'image', 'gif': 'image',
        'bmp': 'image', 'svg': 'image', 'webp': 'image', 'ico': 'image',
        'tiff': 'image', 'tif': 'image', 'raw': 'image', 'psd': 'image',
        # Video
        'mp4': 'video', 'avi': 'video', 'mkv': 'video', 'mov': 'video',
        'wmv': 'video', 'flv': 'video', 'webm': 'video', 'm4v': 'video',
        # Audio
        'mp3': 'audio', 'wav': 'audio', 'flac': 'audio', 'aac': 'audio',
        'ogg': 'audio', 'wma': 'audio', 'm4a': 'audio',
        # Documents
        'pdf': 'document', 'doc': 'document', 'docx': 'document',
        'xls': 'document', 'xlsx': 'document', 'ppt': 'document',
        'pptx': 'document', 'txt': 'document', 'rtf': 'document',
        'csv': 'document', 'md': 'document', 'odt': 'document',
        # Code
        'py': 'code', 'js': 'code', 'ts': 'code', 'jsx': 'code',
        'tsx': 'code', 'java': 'code', 'c': 'code', 'cpp': 'code',
        'h': 'code', 'hpp': 'code', 'cs': 'code', 'go': 'code',
        'rs': 'code', 'rb': 'code', 'php': 'code', 'swift': 'code',
        'kt': 'code', 'scala': 'code', 'html': 'code', 'css': 'code',
        'scss': 'code', 'less': 'code', 'sql': 'code', 'sh': 'code',
        'bat': 'code', 'ps1': 'code', 'yaml': 'code', 'yml': 'code',
        'json': 'code', 'xml': 'code', 'toml': 'code', 'ini': 'code',
        'cfg': 'code', 'conf': 'code', 'r': 'code', 'rmd': 'code',
        # Archives
        'zip': 'archive', 'rar': 'archive', '7z': 'archive',
        'tar': 'archive', 'gz': 'archive', 'bz2': 'archive',
        'xz': 'archive', 'iso': 'archive', 'dmg': 'archive',
        # Executables
        'exe': 'executable', 'msi': 'executable', 'dll': 'executable',
        'so': 'executable', 'dylib': 'executable', 'apk': 'executable',
        'deb': 'executable', 'rpm': 'executable',
        # Data
        'db': 'data', 'sqlite': 'data', 'sqlite3': 'data',
        'mdb': 'data', 'accdb': 'data', 'pickle': 'data',
        'pkl': 'data', 'parquet': 'data', 'feather': 'data',
        'hdf5': 'data', 'h5': 'data',
    }

    return TYPE_MAP.get(ext, 'other')


def is_cache_or_temp(path: str) -> bool:
    """Detect if a path looks like a cache or temp directory."""
    basename = os.path.basename(path).lower()
    return basename in CACHE_PATTERNS


def is_temp_file(filename: str) -> bool:
    """Detect if a file looks like a temporary file."""
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    return ext in TEMP_EXTENSIONS


def safe_stat(path: str):
    """
    Safely get file stat, returning None on any error.
    Follows symlinks only if they are not circular.
    """
    try:
        if is_symlink(path):
            return os.lstat(path)
        return os.stat(path)
    except (OSError, ValueError, PermissionError) as e:
        log.debug(f"Cannot stat {path}: {e}")
        return None


def get_safe_file_info(path: str) -> dict:
    """
    Get file metadata safely, returning a dict with size, modified, type.
    Returns None if the file cannot be accessed.
    """
    st = safe_stat(path)
    if st is None:
        return None

    filename = os.path.basename(path)
    return {
        'path': path,
        'size': st.st_size if not is_symlink(path) else 0,
        'modified': st.st_mtime,
        'type': get_file_type(filename),
    }
