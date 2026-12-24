#!/usr/bin/env python3
"""Start the Neon Chess graphical web server.

Usage:
    python3 run_web.py
    PORT=8080 python3 run_web.py
"""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    print(f"Open http://localhost:{port}")
    uvicorn.run(
        "chess_project.web.server:app",
        host=host,
        port=port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
