"""Render reviewed battle cues against the original server replay, offline."""

import argparse, os, subprocess, json, re
from pathlib import Path
from .replay import bundle, read_frames
from .production import ff, save, load, publish


def prepare(run, cues, work):
    if not cues or any(len(c) not in (4, 5) or c[1] < 1 / 24 for c in cues):
        raise ValueError("无效战斗分镜")
    frames = {
        r["revision"]: r
        for r in read_frames(run, min(c[0] for c in cues) - 1)
        if r.get("battle")
    }
    rows = []
    start = 0
    data = []
    for j, (rev, sec, title, line, *chapter) in enumerate(cues):
        if rev not in frames:
            raise ValueError(f"找不到战斗帧 B{rev}")
        f = frames[rev]
        b = f["battle"]
        s = b["state"]
        if any(e.get("operation") == "fallback" for e in f["events"]):
            raise ValueError("不可把兜底当作玩家操作")
        if data and s["id"] != data[0]["battle"]["state"]["id"]:
            raise ValueError("战斗不一致")
        for a in f["party"]:
            if a["id"] in s["creatures"]:
                s["creatures"][a["id"]]["name"] = a["companion_id"]
        end = start + round(sec * 24)
        rows.append(
            dict(
                index=j,
                animationSeconds=2.5,
                revision=rev,
                start=start,
                end=end,
                scene=1,
                role="card",
                actor=title,
                line=line,
                battle=True,
                music="home" if j == len(cues) - 1 else "tension",
                chapter=chapter[0] if chapter else "",
            )
        )
        data.append(dict(battle=b, party=f["party"], title=title, line=line))
        start = end
    save(work / "score.json", dict(fps=24, chat=False, rows=rows))
    js, css = bundle()
    html = Path(__file__).with_name("stage").joinpath("tactics.html").read_text()
    (work / "stage.html").write_text(
        html.replace("/*STYLE*/", css)
        .replace("/*BOARD*/", js)
        .replace(
            "/*DATA*/", json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")
        )
    )
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    p.add_argument("cues", type=Path)
    p.add_argument("--music", required=True, type=Path)
    p.add_argument("--name", default="tactics")
    p.add_argument("--title", default="战斗回放")
    a = p.parse_args()
    if not re.fullmatch(r"[\w-]+", a.name):
        p.error("无效片名")
    work = a.run.resolve() / "production" / a.name
    work.mkdir(parents=True, exist_ok=True)
    rows = prepare(a.run, load(a.cues), work)
    chrome = os.getenv(
        "CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    )
    subprocess.run(
        ["node", Path(__file__).resolve().parent / "audio/capture.mjs", chrome],
        cwd=work,
        check=True,
    )
    n = rows[-1]["end"]
    ff(
        "-safe",
        0,
        "-f",
        "concat",
        "-i",
        "shots.ffconcat",
        "-vf",
        "fps=24,format=yuv420p",
        "-frames:v",
        n,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        16,
        "-bf",
        0,
        "battle.mp4",
        cwd=work,
    )
    (work / "video.ffconcat").write_text("ffconcat version 1.0\nfile battle.mp4\n")
    (work / "speech.pcm").write_bytes(bytes(n * 2000))
    publish(work, dict(title=a.title, music=a.music.resolve()), rows, a.name, len(rows))


if __name__ == "__main__":
    main()
