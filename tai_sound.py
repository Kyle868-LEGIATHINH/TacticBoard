#!/usr/bin/env python3
"""Tải sound từ myinstants và đặt đúng tên cho game. Chạy: python3 tai_sound.py"""

import re
import urllib.request
from pathlib import Path

SITE = "https://www.myinstants.com"
OUT = Path(__file__).parent / "web_deploy/chess_project/web/static/assets/sounds"

# tên trong game -> trang sound trên myinstants (đổi link ở đây nếu muốn đổi sound)
SOUNDS = {
    "move": "chess-com-piece-move-14853",
    "capture": "chess-com-capture-piece-sound-78806",
    "check": "chess-com-check-sound-72959",
    "brilliant": "brilliant-witty-alian-75937",
    "win1": "magnus-carlsen-chess-com-coach-47528",
    "win2": "distorted-magnus-carlsen-chess-com-coach-62058",
}


def get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    failed = []
    for name, slug in SOUNDS.items():
        try:
            page = get(f"{SITE}/vi/instant/{slug}/").decode("utf-8", "replace")
            found = re.search(r"/media/sounds/[^'\"<>]+?\.mp3", page)
            if not found:
                raise ValueError("không thấy file mp3 trên trang")
            (OUT / f"{name}.mp3").write_bytes(get(SITE + found.group(0).replace(" ", "%20")))
            print(f"OK   {name}.mp3")
        except Exception as error:
            failed.append(name)
            print(f"LỖI  {name}: {error}")
    print("Xong." if not failed else f"Chưa tải được: {', '.join(failed)}")


if __name__ == "__main__":
    main()
