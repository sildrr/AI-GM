"""Build an offline episode from an editable manifest and cached 24fps shots."""

import argparse, json, hashlib, subprocess, tempfile, os, re, wave, math
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from PIL import Image
from .feature import Feature, seats
from .performance import FF, NAMES, dialogue
from .dub import subtitles, read_audio


def load(p):
    return json.loads(p.read_text())


def save(p, v):
    with tempfile.NamedTemporaryFile(mode="w", dir=p.parent, delete=False) as temp:
        temp.write(json.dumps(v, ensure_ascii=False, indent=2) + "\n")
    Path(temp.name).replace(p)


def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()


def relative(p, d):
    return os.path.relpath(p.resolve(), d.resolve())


def import_cut(work, source, cel, music, title):
    """Import a locked cut without re-synthesizing any approved performance."""
    work.mkdir(parents=True, exist_ok=True)
    if (work / "episode.json").exists():
        raise FileExistsError(work / "episode.json")
    production = work.parent
    rows = load(source / "timing.json")
    samples = (source / "speech.pcm").read_bytes()
    if len(samples) != rows[-1]["end"] * 2000:
        raise ValueError("音轨与时间轴不一致")
    cuts = {}
    for i, n in re.findall(
        r"file [^\n]*frames/(\d+)-\d+.jpg\noption framerate 24\nduration ([\d.]+)",
        (source / "shots.ffconcat").read_text(),
    ):
        cuts.setdefault(int(i), []).append(round(float(n) * 24))
    (work / "takes").mkdir(exist_ok=True)
    for i, r in enumerate(rows):
        a, b = r.pop("start"), r.pop("end")
        if sum(cuts[i]) != b - a or a != (0 if i == 0 else last):
            raise ValueError(i)
        last = b
        r["beats"] = cuts[i]
        for k in ("path", "line", "index", "tempo", "seconds", "gap"):
            r.pop(k, None)
        if r["role"] != "card":
            name = f"takes/{i:04}.wav"
            with wave.open(str(work / name), "wb") as f:
                f.setparams((1, 2, 24000, 0, "NONE", ""))
                f.writeframes(samples[a * 2000 : b * 2000])
            r.update(take=name, recorded_text=r["text"], recorded_role=r["role"])
        else:
            r["frames"] = b - a
    save(
        work / "episode.json",
        dict(
            version=1,
            title=title,
            cel=relative(cel, work),
            music=relative(music, work),
            classes=load(production / "editorial/direction.json")["classes"],
            shots=rows,
        ),
    )


def boundary(text, limit):
    if len(text) <= limit:
        return len(text)
    stops = "。？！；，、：…"
    ends = [
        j
        for j in range(1, limit + 1)
        if text[j] not in stops + "」”"
        and not re.fullmatch("[a-zA-Z0-9]{2}", text[j - 1 : j + 1])
    ]
    return max(
        (
            j
            for j in ends
            if j > limit // 3 and text[j - 1] in stops and len(text) - j >= 5
        ),
        default=max((j for j in ends if len(text) - j >= 5), default=limit),
    )


def card_lines(line):
    if len(line) <= 23:
        return line
    middle = len(line) / 2
    candidates = [
        i
        for i in range(1, len(line))
        if abs(i - middle) <= 5
        and line[i] not in "。！？，；、：」”"
        and not re.fullmatch("[a-zA-Z0-9]{2}", line[i - 1 : i + 1])
    ]
    split = min(
        candidates,
        key=lambda i: abs(i - middle) - (3 if line[i - 1] in "。！？，；、：" else 0),
        default=round(middle),
    )
    return line[:split] + "|" + line[split:]


def from_script(work, script, cel, music, title):
    """Start an editable rough cut. Editorial evidence stays attached to every shot."""
    work.mkdir(parents=True, exist_ok=True)
    if (work / "episode.json").exists():
        raise FileExistsError(work / "episode.json")
    classes = dict(deepseek="fighter", gemini="wizard", claude="cleric", gpt="rogue")
    for c in load(work.parent / "source/cast.json")["players"].values():
        if c.get("class_id"):
            classes[c["companion_id"]] = c["class_id"]
    chapters = load(script)["chapters"]
    shots = []
    for i, ch in enumerate(chapters):
        marker = ch["title"]
        for beat in ch["beats"]:
            kind = beat["kind"]
            speaker = beat.get("speaker", "")
            text = beat["text"].strip()
            if not text:
                continue
            role = (
                speaker.lower()
                if kind in ("intro", "player", "guess", "roleplay")
                else "card"
            )
            if kind == "commentary":
                if i not in (0, len(chapters) - 1):
                    continue
                role = "host"
            if role != "card" and role not in NAMES:
                raise ValueError(speaker)
            caption = speaker or ch["title"]
            if kind == "visual" and "　" in text:
                caption, text = text.split("　", 1)
            limit = 48 if role == "card" else 52
            while text:
                n = boundary(text, limit)
                line, text = text[:n], text[n:]
                shot = dict(
                    role=role,
                    ref=beat.get("source", ""),
                    refs=beat.get("sources", []),
                    chapter=marker,
                    place=beat.get("place", ch.get("place", "inn")),
                    music=beat.get(
                        "music",
                        ch.get(
                            "music",
                            (
                                "opening"
                                if i == 0
                                else "home" if i == len(chapters) - 1 else "tavern"
                            ),
                        ),
                    ),
                )
                marker = ""
                if role == "card":
                    shot.update(
                        title=caption,
                        info=card_lines(line),
                        frames=max(60, round(n * 4.4)),
                    )
                else:
                    shot.update(
                        text=line,
                        gap_ms=200,
                        solo=kind == "intro",
                        badge="自我介绍" if kind == "intro" else "",
                        title=ch["title"] if role == "host" else "",
                    )
                shots.append(shot)
    if not shots:
        raise ValueError("台本没有可用段落")
    save(
        work / "episode.json",
        dict(
            version=1,
            title=title,
            cel=relative(cel, work),
            music=relative(music, work),
            classes=classes,
            shots=shots,
        ),
    )


def voice(work, host):
    from .dub import score

    cfg = load(work / "episode.json")
    jobs = []
    for i, r in enumerate(cfg["shots"]):
        role = r["role"]
        if role == "card" or (
            r.get("take")
            and (work / r["take"]).is_file()
            and (r.get("recorded_text", r["text"]), r.get("recorded_role", role))
            == (r["text"], role)
        ):
            continue
        if role == "host" and not host:
            raise ValueError("请指定 --host-voice 参考音文件名前缀，或为解说提供 take")
        jobs.append(
            dict(
                index=i,
                actor=role,
                cast_voice=role,
                line=re.sub(r"Lv\.\s*(\d+)", r"\1级", r["text"]),
                scene=1,
                kind="action",
            )
        )
    if not jobs:
        return
    config = load(Path(__file__).parent / "audio/voices.json")
    if host:
        if not re.fullmatch(r"[\w-]+", host):
            raise ValueError(host)
        config["index_tts"]["roles"].append("host")
        config["index_tts"]["aliases"]["host"] = host
    for job in score(jobs, work / "voice", config):
        r = cfg["shots"][job["index"]]
        r.update(
            take="voice/" + job["file"],
            raw=True,
            recorded_text=r["text"],
            recorded_role=r["role"],
        )
    save(work / "episode.json", cfg)


def timeline(work, config, preview=False):
    if config["version"] != 1:
        raise ValueError("不支持的时间线版本")
    rows = []
    start = 0
    audio = bytearray()
    for i, s in enumerate(config["shots"]):
        r = dict(s, index=i, start=start)
        role = r["role"]
        for key, value in dict(
            face=-1, badge="", chapter="", who="", info="", title="", ref=""
        ).items():
            r.setdefault(key, value)
        if r.get("tag") and (
            r["tag"] not in ("成功", "失败")
            or r.get("who") != "dice"
            or "|" not in r["info"]
        ):
            raise ValueError(f"第 {i} 镜检定卡应提供骰点和结论")
        if role == "card":
            r["text"] = r["info"]
            r["actor"] = r["title"]
            size = r["frames"]
            if type(size) is not int or size < 1:
                raise ValueError(i)
            chunk = b"" if preview else bytes(size * 2000)
        elif preview:
            r["actor"] = NAMES[role]
            size = max(24, round(len(r["text"]) * 4.8))
            chunk = b""
        else:
            if (r.get("recorded_text", r["text"]), r.get("recorded_role", role)) != (
                r["text"],
                role,
            ):
                raise ValueError(f"第 {i} 镜录音与台词不符，请重新指定 take 或重新配音")
            r["actor"] = NAMES[role]
            if "take" not in r:
                raise ValueError(f"第 {i} 镜缺少录音")
            if r.get("raw"):
                x, _, _ = dialogue(work / r["take"], r)
            else:
                x = read_audio(work / r["take"])
            chunk = x.tobytes()
            size = math.ceil((len(x) + round(r.get("gap_ms", 0) * 24)) / 1000)
            if size * 2000 < len(chunk):
                raise ValueError("无效停顿")
            chunk = chunk.ljust(size * 2000, b"\0")
        audio.extend(chunk)
        start += size
        r["end"] = start
        r["line"] = r["text"].replace("|", " ")
        rows.append(r)
    if not rows:
        raise ValueError("空时间轴")
    seats(rows)
    return rows, audio


def exposure(r):
    n = r["end"] - r["start"]
    if r.get("tag"):
        reveal = 36 if r["tag"] == "成功" else 19
        if n <= reveal:
            raise ValueError("检定卡短于揭晓时间")
        return [reveal, n - reveal]
    if r["role"] in ("host", "card"):
        return [n]
    if "beats" in r and sum(r["beats"]) == n and min(r["beats"]) > 0:
        return r["beats"]
    t = max(1, round((n - 4) * 0.83))
    count = min(max(1, t // 5), max(1, len(r["text"])))
    points = [round(t * i / count) for i in range(count)] + [n]
    return [b - a for a, b in zip(points, points[1:])]


def ff(*args, cwd=None):
    subprocess.run(
        [FF, "-y", "-nostdin", "-v", "error", "-xerror", *map(str, args)],
        cwd=cwd,
        check=True,
    )


def encode(stage, r, dst):
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        d = Path(tmp)
        lines = ["ffconcat version 1.0"]
        base = stage.shot(r)
        times = exposure(r)
        for k, n in enumerate(times):
            img = stage.shot(r, False) if k == 0 and r.get("tag") else base
            if r["role"] != "card":
                img = stage.frame_at(r, img, (k + 1) / len(times))
            img.save(d / f"{k}.jpg", quality=92, subsampling=0)
            lines.extend(
                [f"file {k}.jpg", "option framerate 24", f"duration {n/24:.9f}"]
            )
        lines.extend([f"file {k}.jpg", "option framerate 24"])
        (d / "frames.txt").write_text("\n".join(lines) + "\n")
        ff(
            "-safe",
            0,
            "-f",
            "concat",
            "-i",
            "frames.txt",
            "-vf",
            "fps=24,format=yuv420p",
            "-frames:v",
            sum(times),
            "-c:v",
            "libx264",
            "-threads",
            3,
            "-preset",
            "veryfast",
            "-crf",
            16,
            "-bf",
            0,
            "-video_track_timescale",
            24000,
            "shot.mp4",
            cwd=d,
        )
        (d / "shot.mp4").replace(dst)


def picture(work, cfg, rows, stage):
    cache = work / "cache"
    cache.mkdir(exist_ok=True)
    here = Path(__file__).resolve().parent

    @lru_cache(None)
    def fingerprint(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    version = [
        fingerprint(here / p) for p in ("feature.py", "performance.py", "film.py")
    ]

    def key(r):
        from .film import ROOT

        assets = [here / "art" / (r["place"] + ".webp")]
        for who in sorted(
            set(
                r.get("actors", [])
                + r.get("who", "").split()
                + (
                    ["deepseek", "claude", "gemini", "gpt"]
                    if r["role"] == "host" and not r["who"]
                    else []
                )
            )
        ):
            if who == "dice":
                continue
            if who in stage.players:
                name = who + "-" + cfg["classes"][who] + ".webp"
                p = stage.cel / name
                if not p.exists():
                    p = ROOT / "web/src/assets/story/companions" / name
                assets.append(stage.cel / ("faces-" + name))
            else:
                p = (
                    stage.cel / "npc-ram.webp"
                    if who == "sheep"
                    else ROOT / "app/npc_portraits" / (who + ".webp")
                )
                if not p.exists():
                    p = ROOT / "app/npc_portraits" / (who + ".webp")
            assets.append(p)
        visual = {
            k: r.get(k)
            for k in "role actor text face faces actors title info who tag badge place".split()
        }
        return digest(
            [
                version,
                visual,
                exposure(r),
                [(p.name, fingerprint(p) if p.exists() else None) for p in assets],
            ]
        )

    files = []
    pending = {}
    for r in rows:
        dst = cache / (key(r) + ".mp4")
        files.append(dst)
        if not dst.exists():
            pending[dst] = r
    print("待渲染", len(pending), "总镜头", len(rows), flush=True)
    with ThreadPoolExecutor(3) as pool:
        tasks = [pool.submit(encode, stage, r, p) for p, r in pending.items()]
        for i, t in enumerate(tasks, 1):
            t.result()
            if i % 25 == 0:
                print(i, flush=True)
    (work / "video.ffconcat").write_text(
        "ffconcat version 1.0\n"
        + "".join(
            f'file cache/{p.name}\nduration {(r["end"]-r["start"])/24:.9f}\n'
            for r, p in zip(rows, files)
        )
    )
    return len(pending)


def build(work, name, preview=False):
    cfg = load(work / "episode.json")
    rows, audio = timeline(work, cfg, preview)
    stage = Feature(cfg, work / cfg["cel"], load(work.parent / "source/cast.json"))
    if not preview:
        save(work / "timeline.json", rows)
    if preview:
        picks = rows[:: max(1, math.ceil(len(rows) / 20))]
        sheet = Image.new("RGB", (1440, 203 * math.ceil(len(picks) / 4)))
        for i, r in enumerate(picks):
            frame = stage.shot(r)
            if r["role"] != "card":
                frame = stage.frame_at(r, frame, 1)
            sheet.paste(frame.resize((360, 203)), (i % 4 * 360, i // 4 * 203))
        sheet.save(work / "preview.jpg", quality=93)
        return
    (work / "speech.pcm").write_bytes(audio)
    count = picture(work, cfg, rows, stage)
    publish(work, cfg, rows, name, count)


def publish(work, cfg, rows, name, count):
    if not re.fullmatch(r"[\w-]+", name):
        raise ValueError(name)
    out = work.parents[1] / "exports"
    out.mkdir(exist_ok=True)
    mix(work, rows, work / cfg["music"])
    marks = [(r["start"], r["chapter"]) for r in rows if r["chapter"]]
    meta = [";FFMETADATA1"]
    chapters = ["# " + cfg["title"], ""]
    for (start, title), end in zip(
        marks, [t for t, _ in marks[1:]] + [rows[-1]["end"]]
    ):
        sec = round(start / 24)
        chapters.append(f"- {sec//60:02}:{sec%60:02}　{title}")
        safe = re.sub(r"([\\;#=])", r"\\\1", title.replace("\n", " "))
        meta.extend(
            [
                "[CHAPTER]",
                "TIMEBASE=1/24",
                f"START={start}",
                f"END={end}",
                "title=" + safe,
            ]
        )
    (work / "chapters.txt").write_text("\n".join(meta) + "\n")
    audio = "[1:a]aresample=48000,pan=stereo|c0=c0|c1=c0[dialog];[dialog][2:a]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.874:level=0:latency=1[a]"
    ff(
        "-safe",
        0,
        "-f",
        "concat",
        "-i",
        "video.ffconcat",
        "-f",
        "s16le",
        "-ar",
        24000,
        "-ac",
        1,
        "-i",
        "speech.pcm",
        "-i",
        "bed.wav",
        "-i",
        "chapters.txt",
        "-filter_complex",
        audio,
        "-map",
        "0:v:0",
        "-map",
        "[a]",
        "-map_chapters",
        3,
        "-metadata",
        "title=" + cfg["title"],
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "224k",
        "-movflags",
        "+faststart",
        "check.mp4",
        cwd=work,
    )
    result = subprocess.run(
        [
            FF,
            "-nostats",
            "-xerror",
            "-i",
            "check.mp4",
            "-map",
            "0:v",
            "-map",
            "0:a",
            "-f",
            "null",
            "-",
        ],
        cwd=work,
        stderr=subprocess.PIPE,
        check=True,
        text=True,
    )
    (work / "verification.log").write_text(result.stderr)
    frames = int(re.findall(r"frame=\s*(\d+)", result.stderr)[-1])
    if frames != rows[-1]["end"] or result.stderr.split("Output #")[0].count(
        "Chapter #"
    ) != len(marks):
        raise ValueError("视频时间轴或章节不符")
    (out / (name + ".srt")).write_text(subtitles(rows))
    (out / (name + ".md")).write_text("\n".join(chapters) + "\n")
    (work / "check.mp4").replace(out / (name + ".mp4"))
    report = dict(
        frames=frames,
        shots=len(rows),
        rendered=count,
        chapters=len(marks),
        seconds=frames / 24,
    )
    save(work / "report.json", report)
    print(report)


def mix(work, r, score):
    import numpy as np, soundfile as sf, itertools
    from scipy.signal import butter, sosfilt
    from scipy.ndimage import gaussian_filter1d

    d = work
    R = 48000
    F = 2000
    y = np.zeros((r[-1]["end"] * F, 2), np.float32)
    cur = {}
    rng = np.random.default_rng(3280)

    def ramp(n):
        return np.sin(np.linspace(0, np.pi / 2, n, dtype="f")) ** 2

    for name, seq in itertools.groupby(r, key=lambda a: a["music"]):
        if name == "quiet":
            continue
        a = list(seq)
        start = a[0]["start"] * F
        end = a[-1]["end"] * F
        x, s = sf.read(score / (name + ".wav"), dtype="float32")
        if s != R or x.ndim != 2 or x.shape[1] != 2 or len(x) < 36000:
            raise ValueError(name + " 需要至少 0.75 秒、48 kHz 立体声")
        k = cur.get(name, 0)
        cur[name] = (k + 3) % 8
        dur = len(x) // 8
        z = np.roll(x, -dur * k, axis=0)
        z = np.tile(z, (1 + (end - start) // len(z), 1))[: end - start].copy()
        for join in range((8 - k) * dur, len(z), len(x)):
            n = min(4500, len(z) - join)
            z[join - 4500 : join] *= ramp(4500)[::-1, None]
            z[join : join + n] *= ramp(n)[:, None]
        fade = min(len(z), 24000)
        z[:fade] *= ramp(fade)[:, None]
        tail = min(len(z), R * (3 if end == len(y) else 1))
        z[-tail:] *= ramp(tail)[::-1, None]
        z = sosfilt(butter(2, 48, fs=R, btype="high", output="sos"), z, axis=0).astype(
            "f"
        )
        power = np.mean(z.reshape(-1, F, 2) ** 2, axis=(1, 2))
        smooth = gaussian_filter1d(power, 34)
        gain = np.clip(0.116 / np.sqrt(smooth + 0.0002), 0.66, 1.58)
        level = np.repeat(
            [
                (
                    0.315
                    if j["role"] == "card"
                    else 0.166 if j["role"] == "host" else 0.175
                )
                for j in a
            ],
            [j["end"] - j["start"] for j in a],
        )
        if end == len(y):
            level[-46:] = 0.36
        z *= np.repeat(gain * gaussian_filter1d(level, 6), F)[:, None]
        y[start:end] += z
    for a in r:
        if not a.get("tag"):
            continue
        t = a["start"] * F
        delay = 36 if a["tag"] == "成功" else 19
        for i in range(10):
            offset = t + int(F * (2 + (delay - 3) * (1 - 0.72**i)))
            time = np.arange(5000) / R
            pitch = rng.uniform(0.86, 1.19)
            hit = sum(
                np.sin(time * 6.283 * f * pitch) * np.exp(-time * decay)
                for f, decay in [(410, 75), (1025, 110), (2400, 210)]
            )
            hit += rng.normal(size=len(time)) * np.exp(-time * 360)
            y[offset : offset + len(time)] += (hit * 0.066 * (1 - i * 0.074))[
                : max(0, len(y) - offset), None
            ]
        if delay == 36:
            x, s = sf.read(score / "home.wav")
            offset = t + delay * F
            z = x[: min(3 * R, len(y) - offset)] * 0.43
            fade = min(len(z), R)
            z[-fade:] *= ramp(fade)[::-1, None]
            y[offset : offset + len(z)] += z
    print("music peak", np.max(abs(y)))
    sf.write(d / "bed.wav", y, R, subtype="PCM_24")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--name", default="episode")
    parser.add_argument("--project", default="studio")
    parser.add_argument("--preview", action="store_true")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--import-cut", type=Path)
    source.add_argument("--from-script", type=Path)
    parser.add_argument("--voice", action="store_true")
    parser.add_argument("--host-voice")
    parser.add_argument("--music", type=Path)
    parser.add_argument("--cel", type=Path)
    parser.add_argument("--title")
    args = parser.parse_args()
    if not re.fullmatch(r"[\w-]+", args.project):
        parser.error("无效项目名称")
    work = args.run.resolve() / "production" / args.project
    if args.import_cut or args.from_script:
        if not all([args.cel, args.music, args.title]):
            parser.error("导入需要 --music --cel --title")
        (import_cut if args.import_cut else from_script)(
            work, args.import_cut or args.from_script, args.cel, args.music, args.title
        )
    if not args.preview and not args.voice:
        cfg = load(work / "episode.json")
        if any(r["role"] != "card" and not r.get("take") for r in cfg["shots"]):
            parser.error("时间线已生成。请用 --preview 预览，或指定录音后重新导出")
    if args.voice:
        voice(work, args.host_voice)
    build(work, args.name, args.preview)


if __name__ == "__main__":
    main()
