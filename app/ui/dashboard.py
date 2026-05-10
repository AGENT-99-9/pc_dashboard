"""
DiskInsight AI - Dashboard Widget

Tabbed dashboard with five panels:
1. Overview   - Summary stats, pie chart, quick insights
2. Largest    - Top largest files table
3. Duplicates - Duplicate file groups
4. File Types - Type distribution with pie chart
5. Cleanup    - AI suggestions with safe delete actions

All data loads lazily: panels fetch from DB only when their tab
is first activated, preventing heavy load on startup.
"""

import os
from datetime import datetime
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTabWidget,
    QTableWidget, QTableWidgetItem, QHeaderView, QLabel,
    QPushButton, QProgressBar, QScrollArea, QFrame,
    QMessageBox, QGroupBox, QGridLayout, QSizePolicy,
    QAbstractItemView
)
from PyQt6.QtCore import Qt, pyqtSignal, QTimer
from PyQt6.QtGui import QFont, QColor, QIcon

from app.db.database import Database
from app.db.models import format_size
from app.core.analyzer import Analyzer
from app.core.cleaner import Cleaner
from app.utils.logger import log

# Try to import matplotlib for charts
try:
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
    from matplotlib.figure import Figure
    import matplotlib
    matplotlib.use('QtAgg')
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False
    log.warning("matplotlib not available - charts will be disabled")


# ─── Styles ───────────────────────────────────────────────────────────────

CARD_STYLE = """
    QFrame {
        background-color: #1E293B;
        border-radius: 12px;
        border: 1px solid #334155;
        padding: 16px;
    }
"""

STAT_LABEL_STYLE = """
    QLabel {
        color: #94A3B8;
        font-size: 12px;
        font-weight: 500;
    }
"""

STAT_VALUE_STYLE = """
    QLabel {
        color: #F8FAFC;
        font-size: 28px;
        font-weight: 700;
    }
"""

TABLE_STYLE = """
    QTableWidget {
        background-color: #0F172A;
        color: #E2E8F0;
        border: none;
        gridline-color: #1E293B;
        font-size: 13px;
        selection-background-color: #1E40AF;
        outline: none;
    }
    QTableWidget::item {
        padding: 8px 12px;
        border-bottom: 1px solid #1E293B;
    }
    QTableWidget::item:selected {
        background-color: #1E40AF;
    }
    QHeaderView::section {
        background-color: #1E293B;
        color: #94A3B8;
        padding: 8px 12px;
        border: none;
        border-bottom: 2px solid #334155;
        font-weight: bold;
        font-size: 12px;
    }
    QScrollBar:vertical {
        background: #0F172A;
        width: 8px;
        border: none;
    }
    QScrollBar::handle:vertical {
        background: #334155;
        border-radius: 4px;
        min-height: 20px;
    }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
        height: 0px;
    }
"""

BTN_PRIMARY = """
    QPushButton {
        background-color: #2563EB;
        color: #F8FAFC;
        border: none;
        border-radius: 8px;
        padding: 8px 20px;
        font-size: 13px;
        font-weight: 600;
    }
    QPushButton:hover {
        background-color: #3B82F6;
    }
    QPushButton:pressed {
        background-color: #1D4ED8;
    }
    QPushButton:disabled {
        background-color: #334155;
        color: #64748B;
    }
"""

BTN_DANGER = """
    QPushButton {
        background-color: #DC2626;
        color: #F8FAFC;
        border: none;
        border-radius: 8px;
        padding: 8px 20px;
        font-size: 13px;
        font-weight: 600;
    }
    QPushButton:hover {
        background-color: #EF4444;
    }
    QPushButton:pressed {
        background-color: #B91C1C;
    }
"""

BTN_SUCCESS = """
    QPushButton {
        background-color: #059669;
        color: #F8FAFC;
        border: none;
        border-radius: 8px;
        padding: 8px 20px;
        font-size: 13px;
        font-weight: 600;
    }
    QPushButton:hover {
        background-color: #10B981;
    }
"""

TAB_STYLE = """
    QTabWidget::pane {
        border: none;
        background-color: #0F172A;
    }
    QTabBar::tab {
        background-color: #1E293B;
        color: #94A3B8;
        padding: 10px 20px;
        margin-right: 2px;
        border: none;
        border-bottom: 3px solid transparent;
        font-size: 13px;
        font-weight: 600;
    }
    QTabBar::tab:selected {
        color: #F8FAFC;
        border-bottom: 3px solid #3B82F6;
        background-color: #0F172A;
    }
    QTabBar::tab:hover:!selected {
        color: #CBD5E1;
        background-color: #1E293B;
        border-bottom: 3px solid #475569;
    }
"""


def create_stat_card(label: str, value: str, icon: str = "",
                     accent_color: str = "#3B82F6") -> QFrame:
    """Create a styled statistics card widget."""
    card = QFrame()
    card.setStyleSheet(CARD_STYLE)
    card.setFixedHeight(120)
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    layout = QVBoxLayout(card)
    layout.setSpacing(4)

    # Label
    lbl = QLabel(f"{icon}  {label}")
    lbl.setStyleSheet(STAT_LABEL_STYLE)
    layout.addWidget(lbl)

    # Value
    val = QLabel(value)
    val.setStyleSheet(f"""
        QLabel {{
            color: {accent_color};
            font-size: 26px;
            font-weight: 700;
        }}
    """)
    val.setObjectName(f"stat_{label.lower().replace(' ', '_')}")
    layout.addWidget(val)

    layout.addStretch()
    return card


class DashboardWidget(QWidget):
    """
    Main tabbed dashboard area with five panels.
    
    Lazy loading: Each tab loads data from the database only when
    it is first selected, preventing heavy initial load.
    
    Signals:
        delete_file_requested(str): When user requests file deletion
        restore_file_requested(str): When user requests file restore
    """

    delete_file_requested = pyqtSignal(str)
    restore_file_requested = pyqtSignal(str)

    def __init__(self, db: Database, analyzer: Analyzer, cleaner: Cleaner, parent=None):
        super().__init__(parent)
        self.db = db
        self.analyzer = analyzer
        self.cleaner = cleaner

        # Track which tabs have been loaded
        self._loaded_tabs = set()

        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Tab widget
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(TAB_STYLE)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        # Create tabs (but don't populate data yet)
        self.overview_tab = self._create_overview_tab()
        self.largest_tab = self._create_largest_tab()
        self.duplicates_tab = self._create_duplicates_tab()
        self.types_tab = self._create_types_tab()
        self.cleanup_tab = self._create_cleanup_tab()

        self.tabs.addTab(self.overview_tab, "📊 Overview")
        self.tabs.addTab(self.largest_tab, "📁 Largest Files")
        self.tabs.addTab(self.duplicates_tab, "🔄 Duplicates")
        self.tabs.addTab(self.types_tab, "📂 File Types")
        self.tabs.addTab(self.cleanup_tab, "🧹 Cleanup")

        layout.addWidget(self.tabs)

    def _on_tab_changed(self, index: int):
        """Load tab data lazily when first selected."""
        tab_name = self.tabs.tabText(index)

        if index not in self._loaded_tabs:
            self._loaded_tabs.add(index)
            if index == 0:
                self._load_overview_data()
            elif index == 1:
                self._load_largest_data()
            elif index == 2:
                self._load_duplicates_data()
            elif index == 3:
                self._load_types_data()
            elif index == 4:
                self._load_cleanup_data()

    def refresh_all(self):
        """Force refresh all loaded tabs."""
        self._loaded_tabs.clear()
        self._on_tab_changed(self.tabs.currentIndex())

    def refresh_current_tab(self):
        """Refresh only the current tab."""
        index = self.tabs.currentIndex()
        self._loaded_tabs.discard(index)
        self._on_tab_changed(index)

    # ─── Overview Tab ─────────────────────────────────────────────────────

    def _create_overview_tab(self) -> QWidget:
        tab = QWidget()
        tab.setStyleSheet("background-color: #0F172A;")

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background-color: #0F172A; }")

        content = QWidget()
        self._overview_layout = QVBoxLayout(content)
        self._overview_layout.setSpacing(16)
        self._overview_layout.setContentsMargins(16, 16, 16, 16)

        # Stats cards row
        cards_layout = QHBoxLayout()
        self._card_files = create_stat_card("Total Files", "—", "📄", "#3B82F6")
        self._card_folders = create_stat_card("Total Folders", "—", "📁", "#8B5CF6")
        self._card_size = create_stat_card("Total Size", "—", "💾", "#10B981")
        self._card_types = create_stat_card("File Types", "—", "🏷️", "#F59E0B")

        cards_layout.addWidget(self._card_files)
        cards_layout.addWidget(self._card_folders)
        cards_layout.addWidget(self._card_size)
        cards_layout.addWidget(self._card_types)
        self._overview_layout.addLayout(cards_layout)

        # Chart area
        if HAS_MATPLOTLIB:
            self._overview_chart_frame = QFrame()
            self._overview_chart_frame.setStyleSheet(CARD_STYLE)
            self._overview_chart_frame.setMinimumHeight(350)
            chart_layout = QVBoxLayout(self._overview_chart_frame)

            chart_title = QLabel("📊 Storage Distribution by File Type")
            chart_title.setStyleSheet("color: #F8FAFC; font-size: 16px; font-weight: 700; border: none;")
            chart_layout.addWidget(chart_title)

            self._overview_canvas = None  # Created when data is loaded
            self._overview_chart_layout = chart_layout

            self._overview_layout.addWidget(self._overview_chart_frame)

        # Quick insights
        self._insights_frame = QFrame()
        self._insights_frame.setStyleSheet(CARD_STYLE)
        insights_layout = QVBoxLayout(self._insights_frame)

        insights_title = QLabel("🧠 Quick Insights")
        insights_title.setStyleSheet("color: #F8FAFC; font-size: 16px; font-weight: 700; border: none;")
        insights_layout.addWidget(insights_title)

        self._insights_container = QVBoxLayout()
        insights_layout.addLayout(self._insights_container)

        self._overview_layout.addWidget(self._insights_frame)
        self._overview_layout.addStretch()

        scroll.setWidget(content)

        main_layout = QVBoxLayout(tab)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(scroll)

        return tab

    def _load_overview_data(self):
        """Populate overview tab with data from analyzer."""
        try:
            overview = self.analyzer.get_overview()

            # Update stat cards
            self._update_card(self._card_files, f"{overview['total_files']:,}")
            self._update_card(self._card_folders, f"{overview['total_folders']:,}")
            self._update_card(self._card_size, overview['total_size_human'])
            self._update_card(self._card_types, str(overview['type_count']))

            # Create pie chart
            if HAS_MATPLOTLIB and overview.get('type_distribution'):
                self._create_overview_chart(overview['type_distribution'])

            # Quick insights
            self._populate_insights(overview)

        except Exception as e:
            log.error(f"Failed to load overview: {e}", exc_info=True)

    def _update_card(self, card: QFrame, value: str):
        """Update the value label in a stat card."""
        for child in card.findChildren(QLabel):
            if child.objectName().startswith("stat_"):
                child.setText(value)
                break

    def _create_overview_chart(self, type_data: list):
        """Create a pie chart showing file type distribution."""
        if not HAS_MATPLOTLIB:
            return

        # Remove old canvas
        if self._overview_canvas:
            self._overview_chart_layout.removeWidget(self._overview_canvas)
            self._overview_canvas.deleteLater()

        fig = Figure(figsize=(8, 4), dpi=100)
        fig.patch.set_facecolor('#1E293B')

        ax = fig.add_subplot(111)
        ax.set_facecolor('#1E293B')

        # Prepare data (top 8 types + Other)
        labels = []
        sizes = []
        colors_palette = [
            '#3B82F6', '#8B5CF6', '#10B981', '#F59E0B',
            '#EF4444', '#EC4899', '#06B6D4', '#84CC16',
        ]

        sorted_types = sorted(type_data, key=lambda x: x['total_size'], reverse=True)
        other_size = 0

        for i, t in enumerate(sorted_types):
            if i < 8:
                labels.append(f"{t['type']} ({t['count']})")
                sizes.append(t['total_size'])
            else:
                other_size += t['total_size']

        if other_size > 0:
            labels.append(f"Other")
            sizes.append(other_size)
            colors_palette.append('#475569')

        if not sizes:
            return

        wedges, texts, autotexts = ax.pie(
            sizes, labels=None, autopct='%1.1f%%',
            colors=colors_palette[:len(sizes)],
            startangle=90, pctdistance=0.75,
            textprops={'color': '#E2E8F0', 'fontsize': 9}
        )

        # Legend
        ax.legend(wedges, labels,
                  loc="center left", bbox_to_anchor=(1, 0.5),
                  fontsize=9, frameon=False,
                  labelcolor='#E2E8F0')

        fig.tight_layout()

        canvas = FigureCanvas(fig)
        canvas.setStyleSheet("border: none;")
        self._overview_chart_layout.addWidget(canvas)
        self._overview_canvas = canvas

    def _populate_insights(self, overview: dict):
        """Add quick insight items."""
        # Clear existing
        while self._insights_container.count():
            item = self._insights_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        insights = []

        if overview.get('largest_file'):
            f = overview['largest_file']
            insights.append(
                f"💾 Largest file: {os.path.basename(f['path'])} "
                f"({format_size(f['size'])})"
            )

        type_dist = overview.get('type_distribution', [])
        if type_dist:
            top = type_dist[0]
            insights.append(
                f"📊 Most space used by: {top['type']} files "
                f"({format_size(top['total_size'])}, {top['count']} files)"
            )

        stats = overview
        if stats['total_files'] > 0:
            avg = stats['total_size'] / stats['total_files']
            insights.append(f"📐 Average file size: {format_size(int(avg))}")

        for text in insights:
            lbl = QLabel(text)
            lbl.setStyleSheet("""
                QLabel {
                    color: #CBD5E1;
                    font-size: 14px;
                    padding: 6px 0;
                    border: none;
                    border-bottom: 1px solid #334155;
                }
            """)
            lbl.setWordWrap(True)
            self._insights_container.addWidget(lbl)

    # ─── Largest Files Tab ────────────────────────────────────────────────

    def _create_largest_tab(self) -> QWidget:
        tab = QWidget()
        tab.setStyleSheet("background-color: #0F172A;")
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)

        # Header
        header = QHBoxLayout()
        title = QLabel("📁 Top Largest Files")
        title.setStyleSheet("color: #F8FAFC; font-size: 18px; font-weight: 700;")
        header.addWidget(title)
        header.addStretch()

        refresh_btn = QPushButton("🔄 Refresh")
        refresh_btn.setStyleSheet(BTN_PRIMARY)
        refresh_btn.clicked.connect(self._load_largest_data)
        header.addWidget(refresh_btn)
        layout.addLayout(header)

        # Table
        self.largest_table = QTableWidget()
        self.largest_table.setStyleSheet(TABLE_STYLE)
        self.largest_table.setColumnCount(4)
        self.largest_table.setHorizontalHeaderLabels(["File Name", "Size", "Type", "Last Modified"])
        self.largest_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.largest_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.largest_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.largest_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.largest_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.largest_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.largest_table.verticalHeader().setVisible(False)
        self.largest_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.largest_table.customContextMenuRequested.connect(self._largest_context_menu)

        layout.addWidget(self.largest_table)
        return tab

    def _load_largest_data(self):
        """Populate largest files table."""
        try:
            files = self.analyzer.get_largest_files(limit=200)
            self.largest_table.setRowCount(len(files))

            for row, f in enumerate(files):
                # File name
                name_item = QTableWidgetItem(os.path.basename(f['path']))
                name_item.setToolTip(f['path'])
                name_item.setData(Qt.ItemDataRole.UserRole, f['path'])
                self.largest_table.setItem(row, 0, name_item)

                # Size
                size_item = QTableWidgetItem(f['size_human'])
                size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.largest_table.setItem(row, 1, size_item)

                # Type
                type_item = QTableWidgetItem(f.get('type', ''))
                self.largest_table.setItem(row, 2, type_item)

                # Modified
                mod_time = f.get('modified')
                if mod_time:
                    mod_str = datetime.fromtimestamp(mod_time).strftime('%Y-%m-%d %H:%M')
                else:
                    mod_str = "—"
                self.largest_table.setItem(row, 3, QTableWidgetItem(mod_str))

        except Exception as e:
            log.error(f"Failed to load largest files: {e}")

    def _largest_context_menu(self, position):
        """Context menu for largest files table."""
        row = self.largest_table.rowAt(position.y())
        if row < 0:
            return

        path_item = self.largest_table.item(row, 0)
        if not path_item:
            return

        path = path_item.data(Qt.ItemDataRole.UserRole)

        from PyQt6.QtWidgets import QMenu
        from PyQt6.QtGui import QAction

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu { background-color: #1E293B; color: #E2E8F0; border: 1px solid #334155; }
            QMenu::item:selected { background-color: #1E40AF; }
        """)

        open_action = QAction("📂 Open Location", self)
        open_action.triggered.connect(lambda: os.startfile(os.path.dirname(path)))
        menu.addAction(open_action)

        delete_action = QAction("🗑️ Move to Trash", self)
        delete_action.triggered.connect(lambda: self.delete_file_requested.emit(path))
        menu.addAction(delete_action)

        menu.exec(self.largest_table.viewport().mapToGlobal(position))

    # ─── Duplicates Tab ───────────────────────────────────────────────────

    def _create_duplicates_tab(self) -> QWidget:
        tab = QWidget()
        tab.setStyleSheet("background-color: #0F172A;")
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)

        # Header with stats
        header = QHBoxLayout()
        title = QLabel("🔄 Duplicate Files")
        title.setStyleSheet("color: #F8FAFC; font-size: 18px; font-weight: 700;")
        header.addWidget(title)

        self._dup_stats_label = QLabel("")
        self._dup_stats_label.setStyleSheet("color: #94A3B8; font-size: 13px;")
        header.addWidget(self._dup_stats_label)

        header.addStretch()

        refresh_btn = QPushButton("🔄 Refresh")
        refresh_btn.setStyleSheet(BTN_PRIMARY)
        refresh_btn.clicked.connect(self._load_duplicates_data)
        header.addWidget(refresh_btn)
        layout.addLayout(header)

        # Info banner
        info = QLabel(
            "⚠️ Duplicate detection requires hashing. Click 'Find Duplicates' "
            "in the toolbar after scanning to detect duplicates."
        )
        info.setStyleSheet("""
            QLabel {
                background-color: #1E3A5F;
                color: #93C5FD;
                padding: 12px;
                border-radius: 8px;
                font-size: 13px;
            }
        """)
        info.setWordWrap(True)
        self._dup_info_banner = info
        layout.addWidget(info)

        # Table
        self.duplicates_table = QTableWidget()
        self.duplicates_table.setStyleSheet(TABLE_STYLE)
        self.duplicates_table.setColumnCount(4)
        self.duplicates_table.setHorizontalHeaderLabels(
            ["File Path", "Size", "Hash", "Group"]
        )
        self.duplicates_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.duplicates_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.duplicates_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.duplicates_table.verticalHeader().setVisible(False)
        self.duplicates_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.duplicates_table.customContextMenuRequested.connect(self._dup_context_menu)

        layout.addWidget(self.duplicates_table)
        return tab

    def _load_duplicates_data(self):
        """Populate duplicates table."""
        try:
            dup_stats = self.analyzer.get_duplicate_stats()
            groups = dup_stats['groups']

            if not groups:
                self._dup_stats_label.setText("No duplicates found")
                self._dup_info_banner.show()
                self.duplicates_table.setRowCount(0)
                return

            self._dup_info_banner.hide()
            self._dup_stats_label.setText(
                f"{dup_stats['total_groups']} groups | "
                f"{dup_stats['total_duplicate_files']} files | "
                f"💾 {dup_stats['total_wasted_human']} recoverable"
            )

            # Flatten groups into table rows
            rows = []
            for i, group in enumerate(groups):
                for filepath in group.files:
                    rows.append((filepath, group.size, group.file_hash, i + 1))

            self.duplicates_table.setRowCount(min(len(rows), 1000))  # Cap at 1000 rows

            for row_idx, (filepath, size, hash_val, group_num) in enumerate(rows[:1000]):
                self.duplicates_table.setItem(
                    row_idx, 0, QTableWidgetItem(filepath)
                )
                size_item = QTableWidgetItem(format_size(size))
                size_item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
                self.duplicates_table.setItem(row_idx, 1, size_item)
                self.duplicates_table.setItem(
                    row_idx, 2, QTableWidgetItem(hash_val[:12] + "...")
                )
                group_item = QTableWidgetItem(f"Group {group_num}")

                # Alternate group colors
                if group_num % 2 == 0:
                    group_item.setForeground(QColor("#8B5CF6"))
                else:
                    group_item.setForeground(QColor("#3B82F6"))
                self.duplicates_table.setItem(row_idx, 3, group_item)

        except Exception as e:
            log.error(f"Failed to load duplicates: {e}")

    def _dup_context_menu(self, position):
        row = self.duplicates_table.rowAt(position.y())
        if row < 0:
            return
        path_item = self.duplicates_table.item(row, 0)
        if not path_item:
            return

        path = path_item.text()

        from PyQt6.QtWidgets import QMenu
        from PyQt6.QtGui import QAction

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu { background-color: #1E293B; color: #E2E8F0; border: 1px solid #334155; }
            QMenu::item:selected { background-color: #1E40AF; }
        """)

        open_action = QAction("📂 Open Location", self)
        open_action.triggered.connect(lambda: os.startfile(os.path.dirname(path)))
        menu.addAction(open_action)

        delete_action = QAction("🗑️ Move to Trash", self)
        delete_action.triggered.connect(lambda: self.delete_file_requested.emit(path))
        menu.addAction(delete_action)

        menu.exec(self.duplicates_table.viewport().mapToGlobal(position))

    # ─── File Types Tab ───────────────────────────────────────────────────

    def _create_types_tab(self) -> QWidget:
        tab = QWidget()
        tab.setStyleSheet("background-color: #0F172A;")
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)

        # Header
        title = QLabel("📂 File Type Distribution")
        title.setStyleSheet("color: #F8FAFC; font-size: 18px; font-weight: 700;")
        layout.addWidget(title)

        # Chart area
        if HAS_MATPLOTLIB:
            self._types_chart_frame = QFrame()
            self._types_chart_frame.setStyleSheet(CARD_STYLE)
            self._types_chart_frame.setMinimumHeight(350)
            self._types_chart_layout = QVBoxLayout(self._types_chart_frame)
            self._types_canvas = None
            layout.addWidget(self._types_chart_frame)

        # Table
        self.types_table = QTableWidget()
        self.types_table.setStyleSheet(TABLE_STYLE)
        self.types_table.setColumnCount(3)
        self.types_table.setHorizontalHeaderLabels(["Type", "File Count", "Total Size"])
        self.types_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.types_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.types_table.verticalHeader().setVisible(False)
        layout.addWidget(self.types_table)

        return tab

    def _load_types_data(self):
        """Populate file types tab."""
        try:
            types = self.analyzer.get_type_distribution()

            # Table
            self.types_table.setRowCount(len(types))
            for row, t in enumerate(types):
                type_icons = {
                    'image': '🖼️', 'video': '🎬', 'audio': '🎵',
                    'document': '📄', 'code': '💻', 'archive': '📦',
                    'executable': '⚙️', 'data': '🗃️', 'other': '📎'
                }
                icon = type_icons.get(t['type'], '📎')

                self.types_table.setItem(
                    row, 0, QTableWidgetItem(f"{icon} {t['type']}")
                )

                count_item = QTableWidgetItem(f"{t['count']:,}")
                count_item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
                self.types_table.setItem(row, 1, count_item)

                size_item = QTableWidgetItem(t['total_size_human'])
                size_item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
                self.types_table.setItem(row, 2, size_item)

            # Chart
            if HAS_MATPLOTLIB and types:
                self._create_types_chart(types)

        except Exception as e:
            log.error(f"Failed to load types: {e}")

    def _create_types_chart(self, type_data: list):
        """Create a bar chart for file type distribution."""
        if not HAS_MATPLOTLIB:
            return

        if self._types_canvas:
            self._types_chart_layout.removeWidget(self._types_canvas)
            self._types_canvas.deleteLater()

        fig = Figure(figsize=(8, 3.5), dpi=100)
        fig.patch.set_facecolor('#1E293B')

        ax = fig.add_subplot(111)
        ax.set_facecolor('#1E293B')

        # Top 10 types
        sorted_types = sorted(type_data, key=lambda x: x['total_size'], reverse=True)[:10]

        labels = [t['type'] for t in sorted_types]
        sizes_gb = [t['total_size'] / (1024 ** 3) for t in sorted_types]

        colors = [
            '#3B82F6', '#8B5CF6', '#10B981', '#F59E0B', '#EF4444',
            '#EC4899', '#06B6D4', '#84CC16', '#F97316', '#6366F1'
        ]

        bars = ax.barh(labels[::-1], sizes_gb[::-1], color=colors[:len(labels)][::-1],
                       height=0.6, edgecolor='none')

        ax.set_xlabel('Size (GB)', color='#94A3B8', fontsize=10)
        ax.tick_params(colors='#94A3B8', labelsize=9)
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)
        ax.spines['bottom'].set_color('#334155')
        ax.spines['left'].set_color('#334155')

        fig.tight_layout()

        canvas = FigureCanvas(fig)
        canvas.setStyleSheet("border: none;")
        self._types_chart_layout.addWidget(canvas)
        self._types_canvas = canvas

    # ─── Cleanup Tab ──────────────────────────────────────────────────────

    def _create_cleanup_tab(self) -> QWidget:
        tab = QWidget()
        tab.setStyleSheet("background-color: #0F172A;")

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background-color: #0F172A; }")

        content = QWidget()
        self._cleanup_layout = QVBoxLayout(content)
        self._cleanup_layout.setSpacing(12)
        self._cleanup_layout.setContentsMargins(16, 16, 16, 16)

        # Header
        header = QHBoxLayout()
        title = QLabel("🧹 AI Cleanup Suggestions")
        title.setStyleSheet("color: #F8FAFC; font-size: 18px; font-weight: 700;")
        header.addWidget(title)
        header.addStretch()

        refresh_btn = QPushButton("🔄 Analyze")
        refresh_btn.setStyleSheet(BTN_PRIMARY)
        refresh_btn.clicked.connect(self._load_cleanup_data)
        header.addWidget(refresh_btn)
        self._cleanup_layout.addLayout(header)

        # Trash info bar
        trash_frame = QFrame()
        trash_frame.setStyleSheet("""
            QFrame {
                background-color: #1E293B;
                border-radius: 8px;
                border: 1px solid #334155;
                padding: 12px;
            }
        """)
        trash_layout = QHBoxLayout(trash_frame)

        self._trash_info = QLabel("🗑️ Trash: Empty")
        self._trash_info.setStyleSheet("color: #94A3B8; font-size: 13px; border: none;")
        trash_layout.addWidget(self._trash_info)
        trash_layout.addStretch()

        restore_btn = QPushButton("♻️ View Trash")
        restore_btn.setStyleSheet(BTN_SUCCESS)
        restore_btn.clicked.connect(self._show_trash_dialog)
        trash_layout.addWidget(restore_btn)

        empty_btn = QPushButton("🗑️ Empty Trash")
        empty_btn.setStyleSheet(BTN_DANGER)
        empty_btn.clicked.connect(self._empty_trash)
        trash_layout.addWidget(empty_btn)

        self._cleanup_layout.addWidget(trash_frame)

        # Suggestions container
        self._suggestions_container = QVBoxLayout()
        self._cleanup_layout.addLayout(self._suggestions_container)
        self._cleanup_layout.addStretch()

        scroll.setWidget(content)

        main_layout = QVBoxLayout(tab)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(scroll)

        return tab

    def _load_cleanup_data(self):
        """Load AI cleanup suggestions."""
        try:
            # Update trash info
            trash_count = self.cleaner.get_trash_count()
            trash_size = self.cleaner.get_trash_size()
            self._trash_info.setText(
                f"🗑️ Trash: {trash_count} item(s) ({format_size(trash_size)})"
            )

            # Clear old suggestions
            while self._suggestions_container.count():
                item = self._suggestions_container.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

            # Get suggestions
            suggestions = self.analyzer.get_cleanup_suggestions()

            if not suggestions:
                no_data = QLabel("✅ No cleanup suggestions — your storage looks clean!")
                no_data.setStyleSheet("""
                    QLabel {
                        color: #10B981;
                        font-size: 15px;
                        padding: 20px;
                        background-color: #1E293B;
                        border-radius: 8px;
                    }
                """)
                self._suggestions_container.addWidget(no_data)
                return

            # Create suggestion cards
            for suggestion in suggestions:
                card = self._create_suggestion_card(suggestion)
                self._suggestions_container.addWidget(card)

        except Exception as e:
            log.error(f"Failed to load cleanup suggestions: {e}")

    def _create_suggestion_card(self, suggestion) -> QFrame:
        """Create a styled card for a cleanup suggestion."""
        card = QFrame()

        # Color by category
        category_colors = {
            'node_modules': '#F59E0B',
            'cache': '#8B5CF6',
            'temp': '#06B6D4',
            'old_files': '#94A3B8',
            'duplicates': '#EF4444',
        }
        accent = category_colors.get(suggestion.category, '#3B82F6')

        card.setStyleSheet(f"""
            QFrame {{
                background-color: #1E293B;
                border-radius: 10px;
                border-left: 4px solid {accent};
                padding: 16px;
            }}
        """)

        layout = QVBoxLayout(card)

        # Header row
        header = QHBoxLayout()
        cat_label = QLabel(f"🏷️ {suggestion.category.upper()}")
        cat_label.setStyleSheet(f"""
            QLabel {{
                color: {accent};
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 1px;
                border: none;
            }}
        """)
        header.addWidget(cat_label)

        confidence = QLabel(f"Confidence: {suggestion.confidence * 100:.0f}%")
        confidence.setStyleSheet("color: #64748B; font-size: 11px; border: none;")
        header.addWidget(confidence)
        header.addStretch()

        size_label = QLabel(f"💾 {suggestion.size_human}")
        size_label.setStyleSheet(f"color: {accent}; font-size: 14px; font-weight: 700; border: none;")
        header.addWidget(size_label)
        layout.addLayout(header)

        # Description
        desc = QLabel(suggestion.description)
        desc.setStyleSheet("color: #CBD5E1; font-size: 13px; border: none;")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        # Paths preview (show first 5)
        if suggestion.paths:
            paths_shown = suggestion.paths[:5]
            for p in paths_shown:
                path_label = QLabel(f"  📄 {p}")
                path_label.setStyleSheet("color: #64748B; font-size: 11px; border: none;")
                path_label.setWordWrap(True)
                layout.addWidget(path_label)

            if len(suggestion.paths) > 5:
                more = QLabel(f"  ... and {len(suggestion.paths) - 5} more")
                more.setStyleSheet("color: #475569; font-size: 11px; font-style: italic; border: none;")
                layout.addWidget(more)

        # Action button
        if suggestion.paths:
            btn_layout = QHBoxLayout()
            btn_layout.addStretch()

            delete_btn = QPushButton(f"🗑️ Clean Up ({suggestion.size_human})")
            delete_btn.setStyleSheet(BTN_DANGER)
            paths = suggestion.paths.copy()
            delete_btn.clicked.connect(lambda checked, p=paths: self._batch_delete(p))
            btn_layout.addWidget(delete_btn)
            layout.addLayout(btn_layout)

        return card

    def _batch_delete(self, paths: list):
        """Delete multiple files with confirmation."""
        reply = QMessageBox.warning(
            self,
            "⚠️ Confirm Cleanup",
            f"This will move {len(paths)} item(s) to the internal trash.\n\n"
            f"You can restore them later from the Cleanup tab.\n\n"
            f"Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            results = self.cleaner.safe_delete_batch(paths)
            success = sum(1 for r in results if r['success'])
            failed = len(results) - success

            QMessageBox.information(
                self, "Cleanup Complete",
                f"✅ {success} file(s) moved to trash\n"
                f"❌ {failed} file(s) failed"
            )
            self._load_cleanup_data()

    def _show_trash_dialog(self):
        """Show dialog with trash contents and restore options."""
        trash_items = self.cleaner.get_trash_contents()

        if not trash_items:
            QMessageBox.information(self, "Trash", "🗑️ Trash is empty.")
            return

        # Simple dialog with list
        from PyQt6.QtWidgets import QDialog, QListWidget, QDialogButtonBox

        dialog = QDialog(self)
        dialog.setWindowTitle("🗑️ Trash Contents")
        dialog.setMinimumSize(600, 400)
        dialog.setStyleSheet("""
            QDialog {
                background-color: #0F172A;
                color: #E2E8F0;
            }
        """)

        dlg_layout = QVBoxLayout(dialog)

        list_widget = QListWidget()
        list_widget.setStyleSheet("""
            QListWidget {
                background-color: #1E293B;
                color: #E2E8F0;
                border: 1px solid #334155;
                border-radius: 8px;
                font-size: 12px;
                padding: 4px;
            }
            QListWidget::item {
                padding: 8px;
                border-bottom: 1px solid #334155;
            }
            QListWidget::item:selected {
                background-color: #1E40AF;
            }
        """)

        for entry in trash_items:
            list_widget.addItem(
                f"{os.path.basename(entry.original_path)} — "
                f"{format_size(entry.size)} — "
                f"Deleted: {entry.deleted_at}"
            )

        dlg_layout.addWidget(list_widget)

        # Buttons
        btn_layout = QHBoxLayout()
        restore_btn = QPushButton("♻️ Restore Selected")
        restore_btn.setStyleSheet(BTN_SUCCESS)
        btn_layout.addWidget(restore_btn)

        close_btn = QPushButton("Close")
        close_btn.setStyleSheet(BTN_PRIMARY)
        close_btn.clicked.connect(dialog.accept)
        btn_layout.addWidget(close_btn)
        dlg_layout.addLayout(btn_layout)

        dialog.exec()

    def _empty_trash(self):
        """Empty the internal trash with confirmation."""
        count = self.cleaner.get_trash_count()
        if count == 0:
            QMessageBox.information(self, "Trash", "🗑️ Trash is already empty.")
            return

        reply = QMessageBox.warning(
            self,
            "⚠️ Empty Trash",
            f"This will PERMANENTLY delete {count} file(s).\n\n"
            f"This action CANNOT be undone!\n\n"
            f"Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            result = self.cleaner.empty_trash()
            QMessageBox.information(self, "Trash Emptied", result['message'])
            self._load_cleanup_data()
