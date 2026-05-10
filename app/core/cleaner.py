"""
DiskInsight AI - Cleaner Engine (Safety-Critical)

Implements safe file cleanup with:
- Internal trash system (files are MOVED, never permanently deleted)
- Full restore capability
- JSON action logs for audit trail
- Confirmation requirements
- Protected path enforcement

SAFETY RULES:
1. NEVER permanently delete files
2. Always move to internal .diskinsight_trash folder
3. Always log every action
4. Always check for protected paths before any operation
5. Always verify file permissions before operations
"""

import os
import shutil
import json
import time
import uuid
from typing import List, Optional, Dict
from datetime import datetime
from app.utils.file_utils import (
    is_protected_path_strict, is_writable, is_readable, is_symlink
)
from app.utils.logger import log
from app.db.models import TrashEntry


class Cleaner:
    """
    Safe file cleanup engine with internal trash and restore capability.
    
    All 'deleted' files are moved to .diskinsight_trash/ with metadata
    preserved in a JSON manifest for easy restoration.
    """

    def __init__(self, trash_dir: str = None):
        """
        Args:
            trash_dir: Path for the internal trash. 
                       Defaults to ~/.diskinsight/.diskinsight_trash/
        """
        if trash_dir is None:
            trash_dir = os.path.join(
                os.path.expanduser("~"), ".diskinsight", ".diskinsight_trash"
            )

        self.trash_dir = trash_dir
        self.manifest_path = os.path.join(self.trash_dir, "manifest.json")
        self.action_log_path = os.path.join(self.trash_dir, "action_log.json")

        os.makedirs(self.trash_dir, exist_ok=True)
        self._manifest = self._load_manifest()
        log.info(f"Cleaner initialized. Trash: {self.trash_dir}")

    # ─── Manifest Management ─────────────────────────────────────────────

    def _load_manifest(self) -> Dict[str, dict]:
        """Load the trash manifest from disk."""
        if os.path.exists(self.manifest_path):
            try:
                with open(self.manifest_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError) as e:
                log.error(f"Failed to load manifest: {e}")
        return {}

    def _save_manifest(self):
        """Persist the manifest to disk."""
        try:
            with open(self.manifest_path, 'w', encoding='utf-8') as f:
                json.dump(self._manifest, f, indent=2, ensure_ascii=False)
        except IOError as e:
            log.error(f"Failed to save manifest: {e}")

    def _log_action(self, action: str, details: dict):
        """Append an action to the action log (JSON lines)."""
        entry = {
            'timestamp': datetime.now().isoformat(),
            'action': action,
            **details
        }

        try:
            actions = []
            if os.path.exists(self.action_log_path):
                with open(self.action_log_path, 'r', encoding='utf-8') as f:
                    actions = json.load(f)

            actions.append(entry)

            with open(self.action_log_path, 'w', encoding='utf-8') as f:
                json.dump(actions, f, indent=2, ensure_ascii=False)

        except (json.JSONDecodeError, IOError) as e:
            log.error(f"Failed to write action log: {e}")

    # ─── Safe Delete (Move to Trash) ─────────────────────────────────────

    def safe_delete(self, path: str) -> dict:
        """
        Safely 'delete' a file by moving it to the internal trash.
        
        Args:
            path: Absolute path to the file to delete.
        
        Returns:
            dict with 'success' (bool), 'message' (str), 'trash_id' (str or None)
        """
        path = os.path.abspath(path)

        # Safety checks
        if is_protected_path_strict(path):
            msg = f"BLOCKED: Cannot delete protected path: {path}"
            log.warning(msg)
            return {'success': False, 'message': msg, 'trash_id': None}

        if not os.path.exists(path):
            msg = f"File not found: {path}"
            return {'success': False, 'message': msg, 'trash_id': None}

        if is_symlink(path):
            msg = f"Skipping symlink for safety: {path}"
            log.warning(msg)
            return {'success': False, 'message': msg, 'trash_id': None}

        if not is_writable(os.path.dirname(path)):
            msg = f"No write permission for directory: {os.path.dirname(path)}"
            return {'success': False, 'message': msg, 'trash_id': None}

        try:
            # Generate unique trash ID
            trash_id = str(uuid.uuid4())[:12]
            file_size = os.path.getsize(path)
            filename = os.path.basename(path)

            # Create trash subdirectory with ID
            trash_subdir = os.path.join(self.trash_dir, trash_id)
            os.makedirs(trash_subdir, exist_ok=True)
            trash_path = os.path.join(trash_subdir, filename)

            # Move file to trash
            shutil.move(path, trash_path)

            # Record in manifest
            self._manifest[trash_id] = {
                'original_path': path,
                'trash_path': trash_path,
                'size': file_size,
                'deleted_at': datetime.now().isoformat(),
                'filename': filename,
            }
            self._save_manifest()

            # Log the action
            self._log_action('delete', {
                'trash_id': trash_id,
                'original_path': path,
                'size': file_size,
            })

            log.info(f"Moved to trash: {path} → {trash_path}")
            return {
                'success': True,
                'message': f'Moved to trash: {filename}',
                'trash_id': trash_id
            }

        except Exception as e:
            msg = f"Failed to delete {path}: {e}"
            log.error(msg, exc_info=True)
            return {'success': False, 'message': msg, 'trash_id': None}

    def safe_delete_batch(self, paths: List[str]) -> List[dict]:
        """Delete multiple files safely. Returns list of results."""
        results = []
        for path in paths:
            results.append(self.safe_delete(path))
        return results

    # ─── Restore ──────────────────────────────────────────────────────────

    def restore(self, trash_id: str) -> dict:
        """
        Restore a file from trash to its original location.
        
        Args:
            trash_id: The unique ID assigned when the file was trashed.
        
        Returns:
            dict with 'success' and 'message'
        """
        if trash_id not in self._manifest:
            return {'success': False, 'message': f'Trash ID not found: {trash_id}'}

        entry = self._manifest[trash_id]
        trash_path = entry['trash_path']
        original_path = entry['original_path']

        if not os.path.exists(trash_path):
            return {'success': False, 'message': f'Trash file missing: {trash_path}'}

        try:
            # Ensure original directory exists
            original_dir = os.path.dirname(original_path)
            os.makedirs(original_dir, exist_ok=True)

            # Handle name conflict
            restore_path = original_path
            if os.path.exists(restore_path):
                base, ext = os.path.splitext(restore_path)
                restore_path = f"{base}_restored_{trash_id[:6]}{ext}"

            shutil.move(trash_path, restore_path)

            # Clean up empty trash subdirectory
            trash_subdir = os.path.dirname(trash_path)
            if os.path.isdir(trash_subdir) and not os.listdir(trash_subdir):
                os.rmdir(trash_subdir)

            # Update manifest
            del self._manifest[trash_id]
            self._save_manifest()

            # Log the action
            self._log_action('restore', {
                'trash_id': trash_id,
                'original_path': original_path,
                'restored_to': restore_path,
            })

            log.info(f"Restored: {trash_path} → {restore_path}")
            return {
                'success': True,
                'message': f'Restored to: {restore_path}'
            }

        except Exception as e:
            msg = f"Failed to restore {trash_id}: {e}"
            log.error(msg, exc_info=True)
            return {'success': False, 'message': msg}

    # ─── Trash Management ─────────────────────────────────────────────────

    def get_trash_contents(self) -> List[TrashEntry]:
        """Get all items currently in trash."""
        entries = []
        for trash_id, info in self._manifest.items():
            entries.append(TrashEntry(
                original_path=info['original_path'],
                trash_path=info['trash_path'],
                size=info['size'],
                deleted_at=info['deleted_at'],
            ))
        return entries

    def get_trash_size(self) -> int:
        """Get total size of all trashed files."""
        return sum(info['size'] for info in self._manifest.values())

    def get_trash_count(self) -> int:
        """Get number of items in trash."""
        return len(self._manifest)

    def empty_trash(self) -> dict:
        """
        Permanently delete all items in the internal trash.
        This is the ONLY way to permanently delete files.
        """
        count = len(self._manifest)
        total_size = self.get_trash_size()

        try:
            for trash_id, info in list(self._manifest.items()):
                trash_path = info['trash_path']
                if os.path.exists(trash_path):
                    os.remove(trash_path)
                # Clean up subdirectory
                trash_subdir = os.path.dirname(trash_path)
                if os.path.isdir(trash_subdir) and not os.listdir(trash_subdir):
                    os.rmdir(trash_subdir)

            self._manifest.clear()
            self._save_manifest()

            self._log_action('empty_trash', {
                'count': count,
                'total_size': total_size,
            })

            log.info(f"Trash emptied: {count} files, {total_size} bytes")
            return {
                'success': True,
                'message': f'Permanently deleted {count} file(s)'
            }

        except Exception as e:
            msg = f"Failed to empty trash: {e}"
            log.error(msg, exc_info=True)
            return {'success': False, 'message': msg}

    def get_action_log(self) -> List[dict]:
        """Get the full action history."""
        if os.path.exists(self.action_log_path):
            try:
                with open(self.action_log_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError):
                return []
        return []
