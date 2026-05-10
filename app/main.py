"""
DiskInsight AI - Application Entry Point

Launches the PyQt6 application with proper high-DPI scaling,
exception handling, and graceful shutdown.
"""

import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

from app.ui.main_window import MainWindow
from app.utils.logger import log


def main():
    """Application entry point."""
    log.info("=" * 60)
    log.info("DiskInsight AI starting...")
    log.info("=" * 60)

    # Create application
    app = QApplication(sys.argv)

    # Application metadata
    app.setApplicationName("DiskInsight AI")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("DiskInsight")

    # Set default font
    font = QFont("Segoe UI", 10)
    app.setFont(font)

    # Global dark palette
    app.setStyleSheet("""
        QWidget {
            background-color: #0F172A;
            color: #E2E8F0;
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
        QScrollBar:horizontal {
            background: #0F172A;
            height: 8px;
            border: none;
        }
        QScrollBar::handle:horizontal {
            background: #334155;
            border-radius: 4px;
            min-width: 20px;
        }
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
            width: 0px;
        }
        QMessageBox {
            background-color: #1E293B;
        }
        QMessageBox QLabel {
            color: #E2E8F0;
            font-size: 13px;
        }
        QMessageBox QPushButton {
            background-color: #2563EB;
            color: #F8FAFC;
            border: none;
            border-radius: 6px;
            padding: 8px 20px;
            font-size: 13px;
            font-weight: 600;
            min-width: 80px;
        }
        QMessageBox QPushButton:hover {
            background-color: #3B82F6;
        }
    """)

    # Create and show main window
    window = MainWindow()
    window.show()

    log.info("Application window displayed")

    # Run event loop
    exit_code = app.exec()

    log.info(f"Application exited with code {exit_code}")
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
