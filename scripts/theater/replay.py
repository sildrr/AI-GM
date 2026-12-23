"""Render a portable show or follow committed presentation frames on localhost."""

import argparse
import subprocess
import hashlib
from functools import lru_cache
import base64
import gzip
import json
import sqlite3
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

STAGE = Path(__file__).with_name("stage")
ASSETS = STAGE.parents[2] / "web/src/assets"


def read_frames(source, after=-1):
    if source.is_dir():
        uri = (source / "game.sqlite3").resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as db:
            rows = db.execute(
                "SELECT payload FROM frames WHERE revision > ? ORDER BY revision",
                (after,),
            )
            frames = [json.loads(zlib.decompress(row[0])) for row in rows]
    else:
        with gzip.open(source, "rt", encoding="utf8") as stream:
            frames = [json.loads(line) for line in stream]
    for frame in frames:
        if frame["version"] != 1 or frame["revision"] <= after:
            raise ValueError("录像版本或帧顺序错误")
        after = frame["revision"]
    return frames


def image(path):
    if path.is_file() and path.resolve().is_relative_to(ASSETS.resolve()):
        return "data:image/webp;base64," + base64.b64encode(path.read_bytes()).decode()
    return ""


@lru_cache(maxsize=1)
def bundle():
    root = STAGE.parents[2]
    output = root / ".runtime/stage-build"
    web = root / "web"
    files = [output / "board.js", output / "board.css"]
    inputs = [
        web / "vite.theater.config.ts",
        root / "shared/battle-materials.json",
        *[p for p in (web / "src/battle").rglob("*") if p.is_file()],
    ]
    if not all(p.exists() for p in files) or max(
        p.stat().st_mtime for p in inputs
    ) > min(p.stat().st_mtime for p in files):
        subprocess.run(
            ["node_modules/.bin/vite", "build", "--config", "vite.theater.config.ts"],
            cwd=web,
            check=True,
        )
    return files[0].read_text().replace("</script", r"<\/script"), files[1].read_text()


def render(frames, live=False, directory=None):
    assets = {"backdrop": image(ASSETS / "story/raven-inn.webp")}

    def include(key, path):
        raw = path.read_bytes()
        assets[key] = (
            "data:image/"
            + path.suffix[1:]
            + ";base64,"
            + base64.b64encode(raw).decode()
        )

    for path in (STAGE.parent / "art").glob("*.webp"):
        include(path.stem, path)
    for path in (ASSETS / "story/npcs").glob("*.webp"):
        include("npc-" + path.stem, path)
    for role in ("sheep", "shinebright", "guz", "noke"):
        path = STAGE.parents[2] / "app/npc_portraits" / (role + ".webp")
        if path.is_file():
            include("npc-" + hashlib.sha256(path.read_bytes()).hexdigest()[:32], path)
    if directory:
        for path in (directory / "cel").glob("npc-*.webp"):
            if path.is_file() and not path.is_symlink() and path.stem.replace("-", "").isalnum():
                include(path.stem, path)
        # Optional local illustrations can be supplied without changing any recording.
        for path in (directory / "art").glob("*"):
            if path.suffix not in (".jpeg", ".png", ".webp") or not path.is_file():
                continue
            if not path.is_symlink() and path.stem.replace("-", "").isalnum():
                include("custom-" + path.stem, path)
    for f in frames:
        for c in f["party"]:
            key, role = c.get("companion_id"), c.get("sheet", {}).get("class_id")
            if key and all(str(x).replace("-", "").isalnum() for x in (key, role)):
                if key not in assets:
                    assets[key] = image(ASSETS / f"companions/{key}-circle.webp")
                name = f"{key}-{role}"
                if name not in assets:
                    cel = directory / "cel" if directory else None
                    pair = [name, "faces-" + name]
                    if cel and all((cel / (k + ".webp")).is_file() and not
                                   (cel / (k + ".webp")).is_symlink() for k in pair):
                        for k in pair:
                            include(k, cel / (k + ".webp"))
                        assets["cel-" + name] = True
                    else:
                        assets[name] = image(ASSETS / f"story/companions/{name}.webp")
    payload = json.dumps(
        dict(frames=frames, assets=assets, live=live),
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("<", r"\u003c")
    page = (STAGE / "index.html").read_text()
    for name in ("style.css", "timeline.js", "player.js"):
        page = page.replace("{{" + name + "}}", (STAGE / name).read_text())
    js, css = bundle()
    return (
        page.replace("{{board.css}}", css)
        .replace("{{board.js}}", js)
        .replace("{{data}}", payload)
    )


def serve(source, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                return self.send_error(403)
            path = urlsplit(self.path).path
            if path == "/":
                body = render(read_frames(source), live=True, directory=source)
                mime = "text/html"
            elif path == "/treehouse":
                from .showcase import frames as sample_frames

                body = render(sample_frames())
                mime = "text/html"
            elif path.startswith("/since/") and path[7:].isdigit() and len(path) < 26:
                body = json.dumps(
                    read_frames(source, int(path[7:])), ensure_ascii=False
                )
                mime = "application/json"
            else:
                return self.send_error(404)
            data = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--serve", type=int, metavar="PORT")
    args = parser.parse_args()
    if args.serve is not None:
        if not args.source.is_dir():
            parser.error("观战需要剧场目录")
        serve(args.source, args.serve)
    else:
        folder = args.source if args.source.is_dir() else args.source.parent
        target = folder / "replay.html"
        target.write_text(
            render(read_frames(args.source), directory=folder), encoding="utf8"
        )
        print(target.resolve())
