"""
DiskInsight AI - Tree View Widget

Lazy-loading directory tree view using QTreeView with a custom model.
Only loads children when a node is expanded, preventing memory issues
with large directory trees (millions of files).
"""

import os
from PyQt6.QtWidgets import (
    QTreeView, QWidget, QVBoxLayout, QHeaderView,
    QAbstractItemView, QMenu
)
from PyQt6.QtCore import (
    Qt, QModelIndex, QAbstractItemModel, pyqtSignal,
    QVariant, QSortFilterProxyModel
)
from PyQt6.QtGui import QIcon, QAction, QColor, QFont
from app.db.database import Database
from app.db.models import format_size
from app.utils.logger import log


class TreeNode:
    """Represents a single node in the directory tree."""

    def __init__(self, path: str, name: str, is_dir: bool = True,
                 size: int = 0, parent=None):
        self.path = path
        self.name = name
        self.is_dir = is_dir
        self.size = size
        self.parent = parent
        self.children = []
        self._loaded = False
        self._file_count = 0
        self._subfolder_count = 0

    @property
    def loaded(self):
        return self._loaded

    @loaded.setter
    def loaded(self, val):
        self._loaded = val

    def child_count(self):
        return len(self.children)

    def child(self, row):
        if 0 <= row < len(self.children):
            return self.children[row]
        return None

    def row(self):
        if self.parent:
            return self.parent.children.index(self)
        return 0


class LazyTreeModel(QAbstractItemModel):
    """
    Custom model for lazy-loading directory tree.
    
    Children are only fetched from the database when a node
    is expanded for the first time.
    """

    def __init__(self, db: Database, root_path: str = None, parent=None):
        super().__init__(parent)
        self.db = db
        self._root = TreeNode("", "Root", is_dir=True)
        self._headers = ["Name", "Size", "Items"]

        if root_path:
            self.set_root(root_path)

    def set_root(self, root_path: str):
        """Set the root directory and load first level."""
        self.beginResetModel()
        self._root = TreeNode("", "Root", is_dir=True)

        # Create the root directory node
        root_node = TreeNode(root_path, os.path.basename(root_path) or root_path,
                             is_dir=True, parent=self._root)

        # Get root folder info from DB
        folders, files = self.db.get_folder_children(root_path)

        # Load immediate children
        self._load_children(root_node, folders, files)
        root_node.loaded = True

        self._root.children = [root_node]
        self.endResetModel()

    def _load_children(self, parent_node: TreeNode,
                       child_folders: list, child_files: list):
        """Populate a node's children from DB query results."""
        # Add folders first (sorted by name)
        for folder in sorted(child_folders, key=lambda x: x['path'].lower()):
            name = os.path.basename(folder['path'])
            if not name:
                continue
            node = TreeNode(
                path=folder['path'],
                name=name,
                is_dir=True,
                size=folder['total_size'],
                parent=parent_node
            )
            node._file_count = folder.get('file_count', 0)
            node._subfolder_count = folder.get('subfolder_count', 0)

            # Add a dummy child so the expand arrow shows
            if folder.get('file_count', 0) > 0 or folder.get('subfolder_count', 0) > 0:
                dummy = TreeNode("", "Loading...", is_dir=False, parent=node)
                node.children.append(dummy)

            parent_node.children.append(node)

        # Add files (sorted by size descending)
        for f in child_files[:500]:  # Limit to 500 files per folder to prevent UI freeze
            name = os.path.basename(f['path'])
            node = TreeNode(
                path=f['path'],
                name=name,
                is_dir=False,
                size=f.get('size', 0),
                parent=parent_node
            )
            parent_node.children.append(node)

    def canFetchMore(self, parent: QModelIndex) -> bool:
        """Check if a node has unloaded children."""
        if not parent.isValid():
            return False
        node = parent.internalPointer()
        return node.is_dir and not node.loaded

    def fetchMore(self, parent: QModelIndex):
        """Lazily load children when a node is expanded."""
        if not parent.isValid():
            return

        node = parent.internalPointer()
        if node.loaded or not node.is_dir:
            return

        # Clear dummy children
        if node.children:
            self.beginRemoveRows(parent, 0, len(node.children) - 1)
            node.children.clear()
            self.endRemoveRows()

        # Fetch from database
        folders, files = self.db.get_folder_children(node.path)

        if folders or files:
            total_new = len(folders) + min(len(files), 500)
            self.beginInsertRows(parent, 0, max(0, total_new - 1))
            self._load_children(node, folders, files)
            self.endInsertRows()

        node.loaded = True
        log.debug(f"Loaded {len(node.children)} children for {node.path}")

    def hasChildren(self, parent: QModelIndex = QModelIndex()) -> bool:
        if not parent.isValid():
            return len(self._root.children) > 0
        node = parent.internalPointer()
        if not node.is_dir:
            return False
        if not node.loaded:
            return True  # Assume dirs have children until loaded
        return len(node.children) > 0

    # ─── Standard QAbstractItemModel Interface ────────────────────────────

    def index(self, row: int, column: int, parent: QModelIndex = QModelIndex()) -> QModelIndex:
        if not self.hasIndex(row, column, parent):
            return QModelIndex()

        if not parent.isValid():
            parent_node = self._root
        else:
            parent_node = parent.internalPointer()

        child = parent_node.child(row)
        if child:
            return self.createIndex(row, column, child)
        return QModelIndex()

    def parent(self, index: QModelIndex) -> QModelIndex:
        if not index.isValid():
            return QModelIndex()

        child_node = index.internalPointer()
        parent_node = child_node.parent

        if parent_node is None or parent_node == self._root:
            return QModelIndex()

        return self.createIndex(parent_node.row(), 0, parent_node)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if not parent.isValid():
            return len(self._root.children)
        node = parent.internalPointer()
        return node.child_count()

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._headers)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None

        node = index.internalPointer()
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return node.name
            elif col == 1:
                return format_size(node.size) if node.size > 0 else ""
            elif col == 2:
                if node.is_dir:
                    parts = []
                    if node._file_count > 0:
                        parts.append(f"{node._file_count} files")
                    if node._subfolder_count > 0:
                        parts.append(f"{node._subfolder_count} dirs")
                    return ", ".join(parts) if parts else ""
                return ""

        elif role == Qt.ItemDataRole.ForegroundRole:
            if not node.is_dir:
                return QColor("#94A3B8")  # Muted for files
            return QColor("#E2E8F0")  # Brighter for dirs

        elif role == Qt.ItemDataRole.FontRole:
            if node.is_dir:
                font = QFont()
                font.setBold(True)
                return font

        elif role == Qt.ItemDataRole.ToolTipRole:
            return f"{node.path}\n{format_size(node.size)}"

        elif role == Qt.ItemDataRole.UserRole:
            return node.path

        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self._headers[section]
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable


class DirectoryTreeView(QWidget):
    """
    Widget containing the lazy-loading directory tree.
    
    Signals:
        path_selected(str): Emitted when a file or folder is clicked.
        path_double_clicked(str): Emitted on double-click.
    """

    path_selected = pyqtSignal(str)
    path_double_clicked = pyqtSignal(str)
    delete_requested = pyqtSignal(str)

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.tree = QTreeView()
        self.tree.setHeaderHidden(False)
        self.tree.setAnimated(True)
        self.tree.setIndentation(20)
        self.tree.setUniformRowHeights(True)  # Performance optimization
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        self.tree.clicked.connect(self._on_clicked)
        self.tree.doubleClicked.connect(self._on_double_clicked)

        # Styling
        self.tree.setStyleSheet("""
            QTreeView {
                background-color: #0F172A;
                color: #E2E8F0;
                border: none;
                font-size: 13px;
                outline: none;
            }
            QTreeView::item {
                padding: 4px 8px;
                border-bottom: 1px solid #1E293B;
            }
            QTreeView::item:selected {
                background-color: #1E40AF;
                color: #F8FAFC;
            }
            QTreeView::item:hover {
                background-color: #1E293B;
            }
            QTreeView::branch:has-children:!has-siblings:closed,
            QTreeView::branch:closed:has-children:has-siblings {
                border-image: none;
            }
            QTreeView::branch:open:has-children:!has-siblings,
            QTreeView::branch:open:has-children:has-siblings {
                border-image: none;
            }
            QHeaderView::section {
                background-color: #1E293B;
                color: #94A3B8;
                padding: 6px 8px;
                border: none;
                border-bottom: 2px solid #334155;
                font-weight: bold;
                font-size: 12px;
            }
        """)

        layout.addWidget(self.tree)

        # Initialize with empty model
        self._model = None

    def load_tree(self, root_path: str):
        """Load the directory tree from the database."""
        self._model = LazyTreeModel(self.db, root_path)
        self.tree.setModel(self._model)

        # Configure columns
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)

        # Expand root
        root_index = self._model.index(0, 0)
        if root_index.isValid():
            self.tree.expand(root_index)

    def _on_clicked(self, index: QModelIndex):
        node = index.internalPointer()
        if node:
            self.path_selected.emit(node.path)

    def _on_double_clicked(self, index: QModelIndex):
        node = index.internalPointer()
        if node:
            self.path_double_clicked.emit(node.path)

    def _show_context_menu(self, position):
        index = self.tree.indexAt(position)
        if not index.isValid():
            return

        node = index.internalPointer()
        if not node:
            return

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #1E293B;
                color: #E2E8F0;
                border: 1px solid #334155;
                padding: 4px;
            }
            QMenu::item:selected {
                background-color: #1E40AF;
            }
        """)

        # Open in file explorer
        open_action = QAction("📂 Open in Explorer", self)
        open_action.triggered.connect(
            lambda: os.startfile(node.path if node.is_dir else os.path.dirname(node.path))
        )
        menu.addAction(open_action)

        if not node.is_dir:
            # Move to trash
            delete_action = QAction("🗑️ Move to Trash", self)
            delete_action.triggered.connect(lambda: self.delete_requested.emit(node.path))
            menu.addAction(delete_action)

        menu.exec(self.tree.viewport().mapToGlobal(position))
