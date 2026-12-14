"""Isolated battle laboratory; initial account/profile snapshot, no campaign copy."""

import argparse
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import urllib.request
import webbrowser
import time

ROOT = Path(__file__).resolve().parent


def seed(destination, source):
    if destination.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with sqlite3.connect(destination) as target:
        destination.chmod(0o600)
        if source.exists():
            with sqlite3.connect(
                source.resolve().as_uri() + "?mode=ro", uri=True
            ) as original:
                # Copy only configuration/account tables, never campaigns or sessions.
                for table in ["profiles", "metadata", "accounts"]:
                    row = original.execute(
                        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                        [table],
                    ).fetchone()
                    if not row:
                        continue
                    target.execute(row[0])
                    for values in original.execute("SELECT * FROM " + table):
                        target.execute(
                            "INSERT INTO "
                            + table
                            + " VALUES ("
                            + ",".join("?" for _ in values)
                            + ")",
                            values,
                        )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--lan", action="store_true")
    p.add_argument("--no-browser", action="store_true")
    args = p.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    try:
        with urllib.request.urlopen(url + "/api/health", timeout=1) as response:
            import json

            if json.load(response).get("battle_lab"):
                print("战斗实验室已运行：" + url)
                if not args.no_browser:
                    webbrowser.open(url)
                return
            raise RuntimeError("该端口已被其它服务占用，请指定其它--port")
    except OSError:
        pass
    destination = ROOT / ".runtime-combat/game.sqlite3"
    seed(
        destination,
        Path(os.environ.get("GM_WEB_DATA", ROOT / ".runtime")) / "game.sqlite3",
    )
    subprocess.run(
        ["npm", "--prefix", "web", "run", "battle:build"], cwd=ROOT, check=True
    )
    os.environ["GM_WEB_DATA"] = str(destination.parent)
    os.environ["GM_BATTLE_LAB"] = "1"
    if args.lan:
        os.environ["GM_WEB_LAN"] = "1"
    if not args.no_browser:

        def ready():
            for _ in range(100):
                try:
                    with urllib.request.urlopen(url + "/api/health", timeout=0.5):
                        webbrowser.open(url)
                        return
                except OSError:
                    time.sleep(0.2)

        threading.Thread(target=ready, daemon=True).start()
    print("战斗实验室：" + url + "  独立存档：" + str(destination.parent))
    import uvicorn

    uvicorn.run(
        "app.main:app", host="0.0.0.0" if args.lan else "127.0.0.1", port=args.port
    )


if __name__ == "__main__":
    main()
