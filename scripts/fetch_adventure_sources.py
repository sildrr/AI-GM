"""Download only explicitly cataloged public originals, preserving existing files.

No login, credential discovery, paywall bypass or model calls. To update a source,
move its old directory aside before downloading; old hashes are never overwritten.
"""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import urllib.request
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1] / "adventures"


def fetch(entry, root):
    folder = root / entry["id"]
    log_path = folder / "download.json"
    previous = json.loads(log_path.read_text()) if log_path.exists() else None
    destination = folder / ("source." + entry["format"])
    if destination.exists():
        if not previous or hashlib.sha256(destination.read_bytes()).hexdigest() != previous["sha256"]:
            raise ValueError(f"Existing source missing or mismatching provenance: {destination}")
        return "verified existing source"
    url = previous["requested_url"] if previous else entry["download_url"]
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (local adventure research)"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data, resolved = response.read(), response.url
    if entry["format"] == "pdf" and not data.startswith(b"%PDF"):
        raise ValueError("Response was not a PDF")
    if entry["format"] == "html" and b'p-article-content' not in data:
        raise ValueError("Adventure article missing; possibly an error/login page")
    checksum = hashlib.sha256(data).hexdigest()
    if previous and checksum != previous["sha256"]:
        raise ValueError("Upstream source changed; preserve and review old provenance first")
    folder.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    log = dict(requested_url=url, resolved_url=resolved, sha256=checksum, bytes=len(data),
               retrieved_date=datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat())
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n")
    return "downloaded"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adventure", help="Optional catalog adventure ID")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    entries = json.loads((args.root / "catalog.json").read_text())["adventures"]
    if args.adventure and args.adventure not in {x["id"] for x in entries}:
        parser.error("Unknown adventure ID")
    for entry in entries:
        if args.adventure and args.adventure != entry["id"]:
            continue
        if entry["status"] != "acquired":
            print(entry["id"], "skipped: authorized full source not acquired")
            continue
        print(entry["id"], fetch(entry, args.root))
