"""Local IndexTTS and macOS voice, score, subtitle and 1080p movie exporter."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .dub import HERE, RATE, STEP, FPS, cues_for, score, stamp, subtitles
from .replay import read_frames, render


def encoder():
    if os.environ.get("FFMPEG"):
        return os.environ["FFMPEG"]
    if installed := shutil.which("ffmpeg"):
        return installed
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def export(source, first, last, *, config, chat=False, sample=False):
    if first < 1 or last < first:
        raise ValueError("幕号范围无效")
    chrome = os.environ.get(
        "CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    )
    if (
        not Path(chrome).is_file()
        or not shutil.which("say")
        or not shutil.which("node")
    ):
        raise RuntimeError("需要 macOS say、Chrome 与 Node")
    ff = encoder()
    if sample:
        from .showcase import frames as fixture

        frames = fixture()
    else:
        frames = read_frames(source)
    folder = source if source.is_dir() else source.parent
    output = folder / "exports"
    output.mkdir(exist_ok=True)
    cache = (folder / "speech").resolve()
    cues = cues_for(frames, first, last, chat)
    rows = score(cues, cache, config)
    name = (
        "treehouse-demo"
        if sample
        else f"scenes-{rows[0]['scene']:03}-{rows[-1]['scene']:03}"
        + ("-chat" if chat else "")
    )
    if config.get("index_tts"):
        name += "-index-all" if "dm" in config["index_tts"]["roles"] else "-index"
    print(
        name,
        len(rows),
        "句",
        stamp(rows[-1]["end"]),
        "缓存命中",
        sum(r["hit"] for r in rows),
        flush=True,
    )
    with tempfile.TemporaryDirectory(dir=output) as d:
        work = Path(d).resolve()
        data = dict(
            rows=rows, levels=config["levels"], rate=RATE, step=STEP, fps=FPS, chat=chat
        )
        (work / "score.json").write_text(
            json.dumps(dict(**data, cache=str(cache)), ensure_ascii=False)
        )
        (work / "stage.html").write_text(
            render(frames, directory=None if sample else folder)
        )
        (work / "movie.srt").write_text(subtitles(rows), encoding="utf-8-sig")
        (work / "movie.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
        for script, params in [("mix.mjs", []), ("capture.mjs", [chrome])]:
            subprocess.run(
                ["node", HERE / "audio" / script, *params], cwd=work, check=True
            )
        subprocess.run(
            [
                ff,
                "-nostdin",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                "shots.ffconcat",
                "-f",
                "s16le",
                "-ar",
                str(RATE),
                "-ac",
                "2",
                "-i",
                "mix.pcm",
                "-vf",
                f"fps={FPS},scale=in_range=full:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709,format=yuv420p",
                "-t",
                str(rows[-1]["end"] / FPS),
                "-colorspace",
                "bt709",
                "-color_trc",
                "bt709",
                "-color_primaries",
                "bt709",
                "-c:v",
                "libx264",
                "-crf",
                "17",
                "-preset",
                "veryfast",
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                "movie.mp4",
            ],
            cwd=work,
            check=True,
        )
        for suffix in ("srt", "json", "mp4"):
            (work / f"movie.{suffix}").replace(output / f"{name}.{suffix}")
    return output / (name + ".mp4")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--last", type=int, required=True)
    parser.add_argument("--chat", action="store_true")
    parser.add_argument(
        "--sample", action="store_true", help="使用树屋演出样例，单独输出"
    )
    parser.add_argument("--config", type=Path, default=HERE / "audio/voices.json")
    parser.add_argument("--say-only", action="store_true", help="仅使用 macOS 系统声线")
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    if args.say_only:
        config.pop("index_tts", None)
    print(
        export(
            args.source,
            args.first,
            args.last,
            config=config,
            chat=args.chat,
            sample=args.sample,
        )
    )
