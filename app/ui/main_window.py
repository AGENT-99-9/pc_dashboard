"""
DiskInsight AI - Main Window

The primary application window containing:
- Toolbar with scan controls, search, and actions
- Left panel: Directory tree (lazy-loaded)
- Right panel: Tabbed dashboard
- Status bar with scan progress
- Splitter for resizable panels

All heavy operations run on background threads via QThread.
"""

import os
import sys
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QSplitter, QToolBar, QStatusBar, QProgressBar,
    QLabel, QPushButton, QFileDialog, QLineEdit,
    QMessageBox, QSizePolicy, QApplication
)
from PyQt6.QtCore import Qt, QSize, QTimer
from PyQt6.QtGui import QAction, QFont, QIcon, QColor

from app.db.database import Database
from app.core.scanner import ScannerThread
from app.core.hashing import HashingThread
from app.core.analyzer import Analyzer
from app.core.cleaner import Cleaner
from app.ui.tree_view import DirectoryTreeView
from app.ui.dashboard import DashboardWidget
from app.db.models import format_size
from app.utils.logger import log


class MainWindow(QMainWindow):
    """
    DiskInsight AI main application window.
    
    Layout:
    ┌─────────────────────────────────────────────────┐
    │  Toolbar: [Scan] [Duplicates] [Search...]       │
    ├──────────────┬──────────────────────────────────┤
    │              │                                    │
    │  Tree View   │  Dashboard Tabs                   │
    │  (left)      │  (right)                          │
    │              │                                    │
    ├──────────────┴──────────────────────────────────┤
    │  Status Bar: Progress | File count | Size        │
    └─────────────────────────────────────────────────┘
    """

    def __init__(self):
        super().__init__()

        # Initialize core components
        self.db = Database()
        self.analyzer = Analyzer(self.db)
        self.cleaner = Cleaner()

        # Thread references
        self._scanner_thread = None
        self._hashing_thread = None
        self._current_root = None

        self._setup_window()
        self._setup_toolbar()
        self._setup_central()
        self._setup_statusbar()
        self._connect_signals()

        log.info("Main window initialized")

    def _setup_window(self):
        """Configure the main window."""
        self.setWindowTitle("DiskInsight AI — Intelligent Storage Analyzer")
        self.setMinimumSize(1200, 700)
        self.resize(1400, 850)

        # Dark theme
        self.setStyleSheet("""
            QMainWindow {
                background-color: #0F172A;
            }
            QWidget {
                font-family: 'Segoe UI', 'Inter', sans-serif;
            }
            QToolTip {
                background-color: #1E293B;
                color: #E2E8F0;
                border: 1px solid #334155;
                padding: 6px;
                font-size: 12px;
            }
        """)

    def _setup_toolbar(self):
        """Create the main toolbar."""
        toolbar = QToolBar("Main Toolbar")
        toolbar.setMovable(False)
        toolbar.setIconSize(QSize(20, 20))
        toolbar.setStyleSheet("""
            QToolBar {
                background-color: #1E293B;
                border-bottom: 2px solid #334155;
                spacing: 8px;
                padding: 6px 12px;
            }
            QToolBar QToolButton {
                background-color: transparent;
                color: #E2E8F0;
                border: none;
                border-radius: 6px;
                padding: 8px 16px;
                font-size: 13px;
                font-weight: 600;
            }
            QToolBar QToolButton:hover {
                background-color: #334155;
            }
            QToolBar QToolButton:pressed {
                background-color: #475569;
            }
        """)
        self.addToolBar(toolbar)

        # Scan button
        self.scan_action = QAction("📂 Scan Folder", self)
        self.scan_action.setToolTip("Select a folder to scan")
        self.scan_action.triggered.connect(self._start_scan)
        toolbar.addAction(self.scan_action)

        # Stop scan button
        self.stop_action = QAction("⏹️ Stop", self)
        self.stop_action.setToolTip("Cancel running scan")
        self.stop_action.setEnabled(False)
        self.stop_action.triggered.connect(self._stop_scan)
        toolbar.addAction(self.stop_action)

        toolbar.addSeparator()

        # Find duplicates button
        self.dup_action = QAction("🔍 Find Duplicates", self)
        self.dup_action.setToolTip("Detect duplicate files using SHA256 hashing")
        self.dup_action.setEnabled(False)
        self.dup_action.triggered.connect(self._start_hashing)
        toolbar.addAction(self.dup_action)

        toolbar.addSeparator()

        # Refresh button
        self.refresh_action = QAction("🔄 Refresh", self)
        self.refresh_action.setToolTip("Refresh dashboard data")
        self.refresh_action.triggered.connect(self._refresh_dashboard)
        toolbar.addAction(self.refresh_action)

        toolbar.addSeparator()

        # Search bar
        search_container = QWidget()
        search_layout = QHBoxLayout(search_container)
        search_layout.setContentsMargins(0, 0, 0, 0)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔎 Search files...")
        self.search_input.setMinimumWidth(250)
        self.search_input.setStyleSheet("""
            QLineEdit {
                background-color: #0F172A;
                color: #E2E8F0;
                border: 2px solid #334155;
                border-radius: 8px;
                padding: 8px 14px;
                font-size: 13px;
            }
            QLineEdit:focus {
                border-color: #3B82F6;
            }
            QLineEdit::placeholder {
                color: #64748B;
            }
        """)
        self.search_input.returnPressed.connect(self._on_search)
        search_layout.addWidget(self.search_input)

        search_btn = QPushButton("Search")
        search_btn.setStyleSheet("""
            QPushButton {
                background-color: #2563EB;
                color: #F8FAFC;
                border: none;
                border-radius: 8px;
                padding: 8px 16px;
                font-size: 13px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #3B82F6; }
        """)
        search_btn.clicked.connect(self._on_search)
        search_layout.addWidget(search_btn)

        toolbar.addWidget(search_container)

        # Spacer
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)

        # App title
        app_title = QLabel("DiskInsight AI")
        app_title.setStyleSheet("""
            QLabel {
                color: #3B82F6;
                font-size: 16px;
                font-weight: 800;
                letter-spacing: 1px;
                padding-right: 12px;
            }
        """)
        toolbar.addWidget(app_title)

    def _setup_central(self):
        """Set up the main content area with splitter."""
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Splitter: Tree (left) | Dashboard (right)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setStyleSheet("""
            QSplitter::handle {
                background-color: #334155;
                width: 2px;
            }
            QSplitter::handle:hover {
                background-color: #3B82F6;
            }
        """)

        # Left panel: Directory tree
        self.tree_view = DirectoryTreeView(self.db)
        self.tree_view.setMinimumWidth(280)

        # Right panel: Dashboard
        self.dashboard = DashboardWidget(self.db, self.analyzer, self.cleaner)

        self.splitter.addWidget(self.tree_view)
        self.splitter.addWidget(self.dashboard)
        self.splitter.setSizes([350, 1050])

        layout.addWidget(self.splitter)

    def _setup_statusbar(self):
        """Set up the status bar with progress indicator."""
        statusbar = QStatusBar()
        statusbar.setStyleSheet("""
            QStatusBar {
                background-color: #1E293B;
                color: #94A3B8;
                border-top: 1px solid #334155;
                font-size: 12px;
                padding: 2px 8px;
            }
        """)
        self.setStatusBar(statusbar)

        # Status label
        self.status_label = QLabel("Ready — Select a folder to scan")
        self.status_label.setStyleSheet("color: #94A3B8; padding: 0 8px;")
        statusbar.addWidget(self.status_label, 1)

        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(200)
        self.progress_bar.setFixedHeight(12)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                background-color: #0F172A;
                border: 1px solid #334155;
                border-radius: 6px;
            }
            QProgressBar::chunk {
                background: qlineargradient(
                    x1:0, y1:0, x2:1, y2:0,
                    stop:0 #2563EB, stop:1 #8B5CF6
                );
                border-radius: 5px;
            }
        """)
        self.progress_bar.hide()
        statusbar.addPermanentWidget(self.progress_bar)

        # Stats labels
        self.files_label = QLabel("")
        self.files_label.setStyleSheet("color: #64748B; padding: 0 8px;")
        statusbar.addPermanentWidget(self.files_label)

        self.size_label = QLabel("")
        self.size_label.setStyleSheet("color: #64748B; padding: 0 8px;")
        statusbar.addPermanentWidget(self.size_label)

    def _connect_signals(self):
        """Connect inter-widget signals."""
        # Tree → Dashboard
        self.tree_view.path_selected.connect(self._on_path_selected)
        self.tree_view.delete_requested.connect(self._confirm_delete)

        # Dashboard → Cleaner
        self.dashboard.delete_file_requested.connect(self._confirm_delete)

    # ─── Scan Operations ──────────────────────────────────────────────────

    def _start_scan(self):
        """Open folder picker and start scanning."""
        folder = QFileDialog.getExistingDirectory(
            self, "Select Folder to Scan",
            os.path.expanduser("~"),
            QFileDialog.Option.ShowDirsOnly
        )

        if not folder:
            return

        self._current_root = folder
        log.info(f"User selected folder: {folder}")

        # Update UI state
        self.scan_action.setEnabled(False)
        self.stop_action.setEnabled(True)
        self.dup_action.setEnabled(False)
        self.progress_bar.show()
        self.progress_bar.setRange(0, 0)  # Indeterminate
        self.status_label.setText(f"Scanning: {folder}")

        # Start scanner thread
        self._scanner_thread = ScannerThread(folder, self.db)
        self._scanner_thread.progress_updated.connect(self._on_scan_progress)
        self._scanner_thread.stats_updated.connect(self._on_stats_updated)
        self._scanner_thread.scan_complete.connect(self._on_scan_complete)
        self._scanner_thread.scan_error.connect(self._on_scan_error)
        self._scanner_thread.start()

    def _stop_scan(self):
        """Cancel the running scan."""
        if self._scanner_thread and self._scanner_thread.isRunning():
            self._scanner_thread.cancel()
            self.status_label.setText("Cancelling scan...")

        if self._hashing_thread and self._hashing_thread.isRunning():
            self._hashing_thread.cancel()

    def _on_scan_progress(self, files: int, folders: int, current_path: str):
        """Update UI with scan progress."""
        # Truncate path for display
        display_path = current_path
        if len(display_path) > 80:
            display_path = "..." + display_path[-77:]

        self.status_label.setText(
            f"Scanning: {display_path}  |  {files:,} files, {folders:,} folders"
        )

    def _on_stats_updated(self, total_files: int, total_size: int):
        """Update stats in status bar."""
        self.files_label.setText(f"📄 {total_files:,} files")
        self.size_label.setText(f"💾 {format_size(total_size)}")

    def _on_scan_complete(self, scan_id: str):
        """Handle scan completion."""
        self.scan_action.setEnabled(True)
        self.stop_action.setEnabled(False)
        self.dup_action.setEnabled(True)
        self.progress_bar.hide()

        stats = self.db.get_total_stats()
        self.status_label.setText(
            f"✅ Scan complete: {stats['total_files']:,} files, "
            f"{stats['total_folders']:,} folders, "
            f"{format_size(stats['total_size'])}"
        )

        # Load tree view
        if self._current_root:
            self.tree_view.load_tree(self._current_root)

        # Refresh dashboard (trigger lazy load on active tab)
        self.dashboard.refresh_all()

        log.info(f"Scan complete. scan_id={scan_id}")

    def _on_scan_error(self, error_msg: str):
        """Handle scan error."""
        self.scan_action.setEnabled(True)
        self.stop_action.setEnabled(False)
        self.progress_bar.hide()
        self.status_label.setText(f"❌ Scan failed: {error_msg}")

        QMessageBox.critical(self, "Scan Error", f"Scan failed:\n\n{error_msg}")

    # ─── Hashing Operations ──────────────────────────────────────────────

    def _start_hashing(self):
        """Start duplicate detection hashing."""
        self.dup_action.setEnabled(False)
        self.progress_bar.show()
        self.progress_bar.setRange(0, 100)
        self.status_label.setText("🔍 Detecting duplicates...")

        self._hashing_thread = HashingThread(self.db)
        self._hashing_thread.progress_updated.connect(self._on_hash_progress)
        self._hashing_thread.hashing_complete.connect(self._on_hash_complete)
        self._hashing_thread.hashing_error.connect(self._on_hash_error)
        self._hashing_thread.start()

    def _on_hash_progress(self, hashed: int, total: int):
        """Update hashing progress."""
        if total > 0:
            pct = int((hashed / total) * 100)
            self.progress_bar.setValue(pct)
        self.status_label.setText(
            f"🔍 Hashing: {hashed:,} / {total:,} candidate files"
        )

    def _on_hash_complete(self):
        """Handle hashing completion."""
        self.dup_action.setEnabled(True)
        self.progress_bar.hide()
        self.status_label.setText("✅ Duplicate detection complete")

        # Refresh duplicates tab
        self.dashboard.refresh_all()

    def _on_hash_error(self, error_msg: str):
        """Handle hashing error."""
        self.dup_action.setEnabled(True)
        self.progress_bar.hide()
        self.status_label.setText(f"❌ Hashing failed: {error_msg}")

    # ─── Search ───────────────────────────────────────────────────────────

    def _on_search(self):
        """Handle search input."""
        query = self.search_input.text().strip()
        if not query:
            return

        results = self.analyzer.search(query, limit=200)
        if results:
            self.status_label.setText(f"🔎 Found {len(results)} results for '{query}'")
            # Switch to largest tab and show results there
            # We'll populate the largest table with search results
            self.dashboard.tabs.setCurrentIndex(1)  # Switch to largest tab
            self._show_search_results(results)
        else:
            self.status_label.setText(f"🔎 No results for '{query}'")

    def _show_search_results(self, results: list):
        """Display search results in the largest files table."""
        table = self.dashboard.largest_table
        table.setRowCount(len(results))

        from datetime import datetime

        for row, f in enumerate(results):
            name_item = __import__('PyQt6.QtWidgets', fromlist=['QTableWidgetItem']).QTableWidgetItem(
                os.path.basename(f['path'])
            )
            name_item.setToolTip(f['path'])
            name_item.setData(Qt.ItemDataRole.UserRole, f['path'])
            table.setItem(row, 0, name_item)

            from PyQt6.QtWidgets import QTableWidgetItem
            size_item = QTableWidgetItem(f.get('size_human', format_size(f.get('size', 0))))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            table.setItem(row, 1, size_item)

            table.setItem(row, 2, QTableWidgetItem(f.get('type', '')))

            mod = f.get('modified')
            if mod:
                mod_str = datetime.fromtimestamp(mod).strftime('%Y-%m-%d %H:%M')
            else:
                mod_str = "—"
            table.setItem(row, 3, QTableWidgetItem(mod_str))

    # ─── File Operations ──────────────────────────────────────────────────

    def _confirm_delete(self, path: str):
        """Show confirmation dialog before deleting a file."""
        filename = os.path.basename(path)

        reply = QMessageBox.warning(
            self,
            "⚠️ Move to Trash?",
            f"Move this file to internal trash?\n\n"
            f"📄 {filename}\n"
            f"📂 {path}\n\n"
            f"You can restore it later from the Cleanup tab.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            result = self.cleaner.safe_delete(path)
            if result['success']:
                self.status_label.setText(f"🗑️ {result['message']}")
            else:
                QMessageBox.warning(self, "Delete Failed", result['message'])

    def _on_path_selected(self, path: str):
        """Handle tree node selection."""
        self.status_label.setText(f"📂 {path}")

    def _refresh_dashboard(self):
        """Refresh all dashboard data."""
        self.dashboard.refresh_all()
        self.status_label.setText("🔄 Dashboard refreshed")

    # ─── Window Events ────────────────────────────────────────────────────

    def closeEvent(self, event):
        """Clean up on window close."""
        # Stop any running threads
        if self._scanner_thread and self._scanner_thread.isRunning():
            self._scanner_thread.cancel()
            self._scanner_thread.wait(3000)

        if self._hashing_thread and self._hashing_thread.isRunning():
            self._hashing_thread.cancel()
            self._hashing_thread.wait(3000)

        # Close database
        self.db.close()

        log.info("Application closed")
        event.accept()
