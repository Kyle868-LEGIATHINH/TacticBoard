"""Launcher for the Neon Chess terminal application."""

from chess_project.ui.app import NeonChessApp


def main() -> None:
    NeonChessApp().run()


if __name__ == "__main__":
    main()
