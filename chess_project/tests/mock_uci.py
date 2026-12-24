"""A deterministic mock UCI engine used to test the Stockfish adapter."""

from __future__ import annotations

import os
import sys


def main() -> None:
    multipv = 1
    crash_on_go = os.environ.get("MOCK_UCI_CRASH_ON_GO") == "1"
    slow = os.environ.get("MOCK_UCI_SLOW") == "1"
    for raw in sys.stdin:
        command = raw.strip()
        if not command:
            continue
        if command == "uci":
            print("id name MockFish 1.0")
            print("id author Neon Chess Tests")
            print("option name Threads type spin default 1 min 1 max 64")
            print("option name Hash type spin default 16 min 1 max 1024")
            print("option name MultiPV type spin default 1 min 1 max 10")
            print("option name UCI_LimitStrength type check default false")
            print("option name UCI_Elo type spin default 1400 min 800 max 2850")
            print("option name Skill Level type spin default 10 min 0 max 20")
            print("uciok")
            sys.stdout.flush()
        elif command == "isready":
            print("readyok")
            sys.stdout.flush()
        elif command.startswith("setoption name MultiPV value"):
            multipv = int(command.rsplit(" ", 1)[-1])
        elif command.startswith("position"):
            pass
        elif command.startswith("go"):
            if crash_on_go:
                sys.exit(1)
            if slow:
                print("info depth 1 multipv 1 score cp 10 pv e2e4")
                sys.stdout.flush()
                continue
            for line_index in range(1, multipv + 1):
                if line_index == 1:
                    print("info depth 12 seldepth 18 multipv 1 score cp 42 nodes 12000 nps 600000 time 20 pv e2e4 e7e5 g1f3")
                elif line_index == 2:
                    print("info depth 12 multipv 2 score cp 18 nodes 12000 nps 600000 time 20 pv d2d4 d7d5")
                else:
                    print(f"info depth 12 multipv {line_index} score mate 2 nodes 12000 nps 600000 time 20 pv g1f3")
                sys.stdout.flush()
            print("bestmove e2e4 ponder e7e5")
            sys.stdout.flush()
        elif command == "stop":
            print("bestmove e2e4")
            sys.stdout.flush()
        elif command == "quit":
            break


if __name__ == "__main__":
    main()
