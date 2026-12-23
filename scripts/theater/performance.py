"""Direct dialogue from reviewed takes. Render a separate pilot without modifying the film."""

import argparse
import json
import math
import re
import subprocess
from array import array
from pathlib import Path
from functools import lru_cache
from PIL import Image, ImageDraw
from .film import Stage, label, font, wrap, WHITE, INK, GOLD
from .dub import read_audio, subtitles
from .export import encoder

RATE = 24000
FF = encoder()
COLORS = dict(
    gpt="#7040a1",
    gemini="#7041ce",
    deepseek="#175bb1",
    claude="#b75129",
    host="#26213a",
)
NAMES = dict(
    gpt="GPT", gemini="Gemini", deepseek="DeepSeek", claude="Claude", host="解说"
)


def convert(args, raw=None):
    return subprocess.run(
        [
            FF,
            "-v",
            "error",
            "-nostdin",
            *args,
            "-ar",
            "24000",
            "-ac",
            "1",
            "-f",
            "s16le",
            "-",
        ],
        input=raw,
        check=True,
        stdout=subprocess.PIPE,
    ).stdout


def envelope(samples):
    return [
        math.sqrt(sum(x * x for x in samples[j : j + 240]) / 240)
        for j in range(0, len(samples), 240)
    ]


def dialogue(path, job):
    x = read_audio(path)
    x = x[
        round(RATE * job.get("trim", 0)) : round(RATE * job.get("stop", len(x) / RATE))
    ]
    e = envelope(x)
    active = [i for i, v in enumerate(e) if v > max(125, max(e) * 0.026)]
    start = max(active[0] - 4, 0)
    y = array("h")
    hold = 21 if job["role"] == "host" else 31
    for a, b in zip(active, active[1:]):
        if b - a > hold + 7:
            y.extend(x[start * 240 : (a + hold // 2) * 240])
            start = b - hold // 2
    y.extend(x[start * 240 : (active[-1] + 6) * 240])
    syllables = re.sub("[a-zA-Z]+", "字字字", job["text"])
    count = len(re.findall(r"[一-鿿0-9]", syllables))
    rate = 5.7 if job["role"] == "host" else 5.25
    tempo = job.get(
        "tempo",
        max(
            0.99,
            min(1.29 if job["role"] == "host" else 1.19, rate * len(y) / RATE / count),
        ),
    )
    audio = convert(
        [
            "-f",
            "s16le",
            "-ar",
            "24000",
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-af",
            f"highpass=f=70,atempo={tempo},loudnorm=I=-17:TP=-2:LRA=8",
        ],
        y.tobytes(),
    )
    samples = array("h", audio)
    env = envelope(samples)
    voiced = [i for i, v in enumerate(env) if v > 210]
    return samples, voiced, tempo


def score(d, jobs):
    mix = array("h")
    rows = []
    for num, j in enumerate(jobs):
        num = j.get("original", num)
        path = d / "takes" / f"{num:02}-{j.get('pick',0)}.wav"
        samples, voiced, tempo = dialogue(path, j)
        start = len(mix) // 1000
        mix.extend(samples)
        end = math.ceil((len(mix) + j["gap"] * 24) / 1000)
        mix.extend([0] * (end * 1000 - len(mix)))
        rows.append(
            dict(
                **j,
                index=num,
                actor=NAMES[j["role"]],
                line=j["text"],
                start=start,
                end=end,
                voiced=voiced,
                actual_speed=tempo,
            )
        )
    (d / "timing.json").write_text(json.dumps(rows, ensure_ascii=False))
    (d / "pilot.srt").write_text(subtitles(rows))
    (d / "speech.pcm").write_bytes(mix.tobytes())
    return rows


def soundtrack(d, rows, sections):
    cmd = [
        FF,
        "-v",
        "error",
        "-y",
        "-f",
        "s16le",
        "-ar",
        "24000",
        "-ac",
        "1",
        "-i",
        str(d / "speech.pcm"),
    ]
    filters = ["[0:a]aresample=48000,pan=stereo|c0=c0|c1=c0[dialog]"]
    tags = "[dialog]"
    for idx, (first, last, track, offset, level) in enumerate(sections, 1):
        at = rows[first]["start"] / 24
        duration = rows[last]["end"] / 24 - at
        cmd += ["-ss", str(offset), "-t", str(duration), "-i", str(d / f"{track}.mp3")]
        filters.append(
            f"[{idx}:a]loudnorm=I={level}:TP=-3:LRA=9,aresample=48000,afade=t=in:d=0.15,afade=t=out:st={duration-.44}:d=.4,adelay={round(at*1000)}:all=1[m{idx}]".replace(
                "d=.4", "d=0.4"
            )
        )
        tags += f"[m{idx}]"
    filters.append(
        f"{tags}amix=inputs={1+len(sections)}:normalize=0:duration=first,alimiter=limit=0.91:level=0:latency=1[a]"
    )
    subprocess.run(
        cmd + ["-filter_complex", ";".join(filters), "-map", "[a]", str(d / "mix.wav")],
        check=True,
    )


def panel(draw, x, y, w, h, c, outline=None, r=25):
    draw.rounded_rectangle((x, y, x + w, y + h), r, c, outline=outline, width=4)


class Director(Stage):
    @lru_cache(18)
    def view(self, place):
        return self.bg(place, False).copy()

    def scene(self, row, reaction):
        im = self.view(row["place"]).copy()
        dr = ImageDraw.Draw(im, "RGBA")
        i = row["index"]

        def actor(role, center, face, active):
            h = 1030 if active else 972
            img = self.art(role, h, face)
            y = 76 if active else 131
            im.paste(img, (center - img.width // 2, y), img)

        def badge(center, top, txt, color):
            width = int(font(37, "cn").getlength(txt)) + 80
            panel(dr, center - width // 2, top, width, 65, color, r=16)
            label(dr, (center, top + 33), txt, 37, WHITE)

        if row["actors"]:
            for j, role in enumerate(row["actors"]):
                face = row["faces"][j]
                if reaction:
                    face = row.get("react", row["faces"])[j]
                actor(role, 505 + j * 910, face, role == row["role"])
            if row.get("replaying"):
                badge(935, 112, "关键回放", INK)
            if reaction and row.get("mark"):
                center = 1050 if row["role"] == "gpt" else 900
                badge(center, 192, row["mark"], COLORS[row["role"]])
        elif i == 0:
            actor("sheep", 960, 0, True)
            badge(960, 86, "A Wild Sheep Chase", INK)
        elif i in (6, 7):
            dr.rectangle((0, 0, 1920, 1080), fill=(13, 12, 25, 105))
            for j, role in enumerate(("deepseek", "gpt")):
                x = 490 + j * 940
                actor(role, x, 5 if j == 0 else 4, True)
                badge(x, 635, "秘密任务   /   " + NAMES[role], COLORS[role])
                if i == 7 and (j == 0 or reaction):
                    panel(dr, x - 430, 710, 860, 80, "#fffbef", COLORS[role], 18)
                    label(
                        dr,
                        (x, 748),
                        ("让 GPT 承认自己没我聪明", "让 DeepSeek 承认需要详细计划")[j],
                        41,
                        INK,
                    )
        elif i == 8:
            actor("gpt", 490, 3 if not reaction else 8, True)
            panel(dr, 1000, 252, 700, 425, (22, 19, 32, 226), GOLD)
            label(dr, (1350, 342), "巧手检定    /    难度 15", 48)
            label(dr, (1350, 490), "5  +  5" if reaction else "D20", 112, GOLD, "en")
            label(dr, (1350, 608), "合计 10    失败" if reaction else "第二次尝试", 45)
        else:
            actor("deepseek", 480, 1, True)
            actor("gpt", 1440, 5, True)
            if i == 20:
                badge(960, 216, "「撤退细节得讲清楚」", INK)
                if reaction:
                    badge(960, 336, "GPT    + 1", COLORS["gpt"])
        return im

    def frame_at(self, row, im, progress):
        frame = im.copy()
        dr = ImageDraw.Draw(frame, "RGBA")
        line = row["text"]
        if row["role"] == "host":
            parts = wrap(line, 54, 1650)
            y = 973 - 34 * (len(parts) - 1)
            for k, s in enumerate(parts):
                dr.text(
                    (960, y + 68 * k),
                    s,
                    font=font(54, "cn"),
                    anchor="mm",
                    fill="white",
                    stroke_width=7,
                    stroke_fill="#100e18",
                )
        else:
            col = COLORS[row["role"]]
            panel(dr, 175, 802, 1570, 245, (255, 253, 250, 243), col, 42)
            panel(dr, 218, 771, 289, 67, col, r=16)
            label(dr, (362, 806), row["actor"], 42, WHITE, "en")
            n = 52
            while len(parts := wrap(line, n, 1390)) > 2:
                n -= 2
            left = max(1, math.ceil(len(line) * progress))
            for j, part in enumerate(parts):
                txt = part[: max(left, 0)]
                if txt:
                    label(dr, (265, 902 + j * 73), txt, n, INK, "cn", "lm", 1410)
                left -= len(part)
            if progress >= 1:
                dr.polygon([(1643, 983), (1677, 983), (1660, 1002)], fill=col)
        return frame


def run(d, cel, preview=False):
    def load(name):
        return json.loads((d / name).read_text())

    jobs = load("lines.json")
    edit = load("cut.json")
    for key, change in edit["edits"].items():
        jobs[int(key)].update(change)
    stage = Director(
        load("../editorial/direction.json"), cel, load("../source/cast.json")
    )
    if preview:
        sheet = Image.new("RGB", (1440, 810))
        for n, i in enumerate([0, 2, 5, 7, 8, 11, 15, 18, 20]):
            row = dict(jobs[i], index=i, actor=NAMES[jobs[i]["role"]])
            sheet.paste(
                stage.frame_at(row, stage.scene(row, True), 1).resize((480, 270)),
                ((n % 3) * 480, (n // 3) * 270),
            )
        sheet.save(d / "preview.jpg", quality=94)
        return
    if "order" in edit:
        if sorted(edit["order"]) != list(range(len(jobs))):
            raise ValueError("镜头顺序必须完整且无重复")
        for i, job in enumerate(jobs):
            job["original"] = i
        jobs = [jobs[i] for i in edit["order"]]
    if replay := edit.get("replay"):
        for i, job in enumerate(jobs):
            job.setdefault("original", i)
        jobs.insert(
            next(i for i, j in enumerate(jobs) if j["original"] == replay["after"]) + 1,
            {
                **next(j for j in jobs if j["original"] == replay["from"]),
                "stop": replay["stop"],
                "text": replay["text"],
                "replaying": True,
                "gap": 230,
            },
        )
    rows = score(d, jobs)
    soundtrack(d, rows, edit["music"])
    shots = ["ffconcat version 1.0"]
    for frame_id, row in enumerate(rows):
        times = row["voiced"]
        duration = row["end"] - row["start"]
        flip = round(duration * row.get("switch", 0.62))
        states = {}
        base = None
        from bisect import bisect_left

        for k in range(duration):
            progress = min(
                1, (bisect_left(times, (k + 2) * 100 / 24) / len(times)) * 1.09
            )
            key = (
                k >= flip,
                math.ceil(len(row["text"]) * progress) if row["actors"] else 1,
            )
            if not k or key != prev:
                states[k] = (key[0], progress)
            prev = key
        starts = list(states) + [duration]
        for j, (k, (reaction, progress)) in enumerate(states.items()):
            if not k or reaction != was:
                base = stage.scene(row, reaction)
                was = reaction
            frame = stage.frame_at(row, base, progress)
            name = f"shot{frame_id:02}-{j:03}.jpg"
            frame.save(d / name, quality=92, subsampling=0)
            shots.extend(
                [
                    "file " + name,
                    "option framerate 24",
                    f"duration {(starts[j+1]-k)/24:.9f}",
                ]
            )
    shots.extend(["file " + name, "option framerate 24"])
    (d / "pilot.ffconcat").write_text("\n".join(shots) + "\n")
    dest = d.parents[1] / "exports" / (edit.get("name", "sheep-performance") + ".mp4")
    subprocess.run(
        [
            FF,
            "-y",
            "-v",
            "error",
            "-safe",
            "0",
            "-f",
            "concat",
            "-i",
            "pilot.ffconcat",
            "-i",
            "mix.wav",
            "-vf",
            "fps=24,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            "pilot.mp4",
        ],
        cwd=d,
        check=True,
    )
    subprocess.run(
        [FF, "-xerror", "-v", "error", "-i", str(d / "pilot.mp4"), "-f", "null", "-"],
        check=True,
    )
    (d / "pilot.mp4").replace(dest)
    dest.with_suffix(".srt").write_text(subtitles(rows))
    print(dest, rows[-1]["end"] / 24)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    parser.add_argument("--cel", required=True, type=Path)
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    run(args.work.resolve(), args.cel.resolve(), args.preview)
