"""Launch Neon Chess Desktop from the project root."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from chess_project.desktop.main import main as run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
