"""Entry point for Neon Chess Desktop.

Run with:
    python3 -m chess_project.desktop.main
or:
    python3 run_desktop.py
"""

from __future__ import annotations

import sys
from typing import Sequence

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from chess_project.desktop.app.context import AppContext
from chess_project.desktop.app.main_window import MainWindow
from chess_project.desktop.app.theme import build_stylesheet


def create_application(argv: Sequence[str] | None = None) -> QApplication:
    app = QApplication(list(argv) if argv is not None else sys.argv)
    app.setApplicationName("Neon Chess Desktop")
    app.setApplicationDisplayName("Neon Chess Desktop")
    app.setOrganizationName("Neon Chess")
    app.setStyle("Fusion")
    return app


def main(argv: Sequence[str] | None = None) -> int:
    app = create_application(argv)
    context = AppContext.create()
    app.setStyleSheet(
        build_stylesheet(
            dark=not context.settings.light_mode,
            accent_theme=context.settings.accent_theme,
        )
    )
    window = MainWindow(context)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
