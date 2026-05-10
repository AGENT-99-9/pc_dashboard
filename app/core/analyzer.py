"""
DiskInsight AI - Analyzer Engine

Provides analytical queries over the scan database:
- Aggregated statistics
- Duplicate detection results
- File type distribution  
- AI-based cleanup suggestions (heuristic)
- Aging analysis
"""

import os
import time
from typing import List, Dict
from app.db.database import Database
from app.db.models import DuplicateGroup, CleanupSuggestion, format_size
from app.utils.file_utils import (
    CACHE_PATTERNS, TEMP_EXTENSIONS, is_cache_or_temp, is_temp_file
)
from app.utils.logger import log


class Analyzer:
    """Analytical engine that generates insights from scan data."""

    def __init__(self, db: Database):
        self.db = db

    # ─── Overview Stats ───────────────────────────────────────────────────

    def get_overview(self) -> dict:
        """
        Get high-level overview statistics.
        
        Returns dict with:
            total_files, total_folders, total_size, total_size_human,
            largest_file, oldest_file, type_count
        """
        stats = self.db.get_total_stats()

        largest = self.db.get_largest_files(limit=1)
        oldest = self.db.get_old_files(days=0, limit=1)  # all files sorted by date

        types = self.db.get_type_distribution()

        return {
            'total_files': stats['total_files'],
            'total_folders': stats['total_folders'],
            'total_size': stats['total_size'],
            'total_size_human': format_size(stats['total_size']),
            'largest_file': largest[0] if largest else None,
            'type_count': len(types),
            'type_distribution': types,
        }

    # ─── Largest Files ────────────────────────────────────────────────────

    def get_largest_files(self, limit: int = 100) -> List[dict]:
        """Get the N largest files with human-readable sizes."""
        files = self.db.get_largest_files(limit=limit)
        for f in files:
            f['size_human'] = format_size(f['size'])
        return files

    # ─── Duplicates ───────────────────────────────────────────────────────

    def get_duplicates(self) -> List[DuplicateGroup]:
        """Get all duplicate file groups."""
        return self.db.get_duplicates()

    def get_duplicate_stats(self) -> dict:
        """Get summary statistics about duplicates."""
        groups = self.get_duplicates()
        total_wasted = sum(g.wasted_space for g in groups)
        total_groups = len(groups)
        total_files = sum(len(g.files) for g in groups)

        return {
            'total_groups': total_groups,
            'total_duplicate_files': total_files,
            'total_wasted_space': total_wasted,
            'total_wasted_human': format_size(total_wasted),
            'groups': groups,
        }

    # ─── File Type Distribution ───────────────────────────────────────────

    def get_type_distribution(self) -> List[dict]:
        """Get file type distribution with human-readable sizes."""
        types = self.db.get_type_distribution()
        for t in types:
            t['total_size_human'] = format_size(t['total_size'])
        return types

    # ─── AI Cleanup Suggestions ───────────────────────────────────────────

    def get_cleanup_suggestions(self) -> List[CleanupSuggestion]:
        """
        Generate intelligent cleanup suggestions using heuristics.
        
        Detects:
        - node_modules directories
        - Cache folders (__pycache__, .cache, etc.)
        - Temporary files (.tmp, .bak, .old, etc.)
        - Very old unused files (>1 year)
        - Duplicate files (if hashing is complete)
        - Large log files
        """
        suggestions = []

        # 1. Detect node_modules
        suggestions.extend(self._detect_node_modules())

        # 2. Detect cache folders
        suggestions.extend(self._detect_cache_folders())

        # 3. Detect temp files
        suggestions.extend(self._detect_temp_files())

        # 4. Detect old unused files
        suggestions.extend(self._detect_old_files())

        # 5. Detect duplicates
        suggestions.extend(self._detect_duplicate_suggestions())

        # Sort by total_size descending (biggest savings first)
        suggestions.sort(key=lambda s: s.total_size, reverse=True)

        return suggestions

    def _detect_node_modules(self) -> List[CleanupSuggestion]:
        """Find node_modules directories."""
        results = self.db.search_files("node_modules", limit=500)
        if not results:
            return []

        # Group by node_modules root
        nm_roots = set()
        for f in results:
            path = f['path']
            idx = path.lower().find('node_modules')
            if idx >= 0:
                nm_root = path[:idx + len('node_modules')]
                nm_roots.add(nm_root)

        if not nm_roots:
            return []

        total_size = sum(f['size'] for f in results)

        return [CleanupSuggestion(
            category='node_modules',
            description=f'Found {len(nm_roots)} node_modules folder(s). '
                        f'These can be safely deleted and reinstalled with `npm install`.',
            paths=list(nm_roots),
            total_size=total_size,
            confidence=0.95,
        )]

    def _detect_cache_folders(self) -> List[CleanupSuggestion]:
        """Find cache and build artifact directories."""
        cache_patterns = ['__pycache__', '.cache', '.pytest_cache', '.mypy_cache',
                          '.tox', '.gradle', 'bower_components', '.sass-cache']

        all_paths = []
        total_size = 0

        for pattern in cache_patterns:
            results = self.db.search_files(pattern, limit=200)
            for f in results:
                basename = os.path.basename(os.path.dirname(f['path']))
                if basename.lower() in CACHE_PATTERNS or pattern in f['path'].lower():
                    all_paths.append(f['path'])
                    total_size += f['size']

        if not all_paths:
            return []

        # Deduplicate parent folders
        cache_roots = set()
        for p in all_paths:
            parts = p.replace('\\', '/').split('/')
            for i, part in enumerate(parts):
                if part.lower() in CACHE_PATTERNS:
                    cache_roots.add(os.sep.join(parts[:i + 1]))
                    break

        return [CleanupSuggestion(
            category='cache',
            description=f'Found {len(cache_roots)} cache/build artifact folder(s). '
                        f'These are typically safe to delete.',
            paths=list(cache_roots)[:50],  # Limit display
            total_size=total_size,
            confidence=0.85,
        )]

    def _detect_temp_files(self) -> List[CleanupSuggestion]:
        """Find temporary and backup files."""
        temp_paths = []
        total_size = 0

        for ext in ['tmp', 'temp', 'bak', 'old', 'swp']:
            results = self.db.search_files(f'.{ext}', limit=200)
            for f in results:
                if f['path'].lower().endswith(f'.{ext}'):
                    temp_paths.append(f['path'])
                    total_size += f['size']

        if not temp_paths:
            return []

        return [CleanupSuggestion(
            category='temp',
            description=f'Found {len(temp_paths)} temporary/backup file(s).',
            paths=temp_paths[:50],
            total_size=total_size,
            confidence=0.75,
        )]

    def _detect_old_files(self) -> List[CleanupSuggestion]:
        """Find files not modified in over a year."""
        old_files = self.db.get_old_files(days=365, limit=200)
        if not old_files:
            return []

        total_size = sum(f['size'] for f in old_files)
        paths = [f['path'] for f in old_files]

        return [CleanupSuggestion(
            category='old_files',
            description=f'Found {len(old_files)} file(s) not modified in over a year. '
                        f'Review these for potential cleanup.',
            paths=paths[:50],
            total_size=total_size,
            confidence=0.5,
        )]

    def _detect_duplicate_suggestions(self) -> List[CleanupSuggestion]:
        """Generate suggestions from detected duplicates."""
        dupes = self.get_duplicates()
        if not dupes:
            return []

        total_wasted = sum(g.wasted_space for g in dupes)
        all_dupe_paths = []
        for g in dupes:
            all_dupe_paths.extend(g.files[1:])  # Keep first, suggest removing rest

        return [CleanupSuggestion(
            category='duplicates',
            description=f'Found {len(dupes)} group(s) of duplicate files. '
                        f'{format_size(total_wasted)} can be recovered.',
            paths=all_dupe_paths[:50],
            total_size=total_wasted,
            confidence=0.9,
        )]

    # ─── Search ───────────────────────────────────────────────────────────

    def search(self, query: str, limit: int = 200) -> List[dict]:
        """Search files by path pattern."""
        results = self.db.search_files(query, limit=limit)
        for f in results:
            f['size_human'] = format_size(f['size'])
        return results
