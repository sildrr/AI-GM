"""Render a reviewed episode using cel portraits, chapter cards and the recorded dice."""

import argparse, json, re, subprocess
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter
from .episode import assemble, dub

ROOT = Path(__file__).resolve().parents[2]
GOLD = "#ffcd73"
WHITE = "#fff7e6"
INK = "#151722"
COLOR = dict(gpt="#72ecd2", deepseek="#82c9ff", gemini="#deb1ff", claude="#ffab89")
W, H = 1920, 1080


@lru_cache(None)
def font(n, style):
    path = {
        "cn": "STHeiti Medium.ttc",
        "title": "Supplemental/Songti.ttc",
        "en": "Supplemental/Arial Bold.ttf",
    }[style]
    return ImageFont.truetype(
        "/System/Library/Fonts/" + path, n, index=int(style == "cn")
    )


def label(d, xy, text, n=46, color=WHITE, style="cn", anchor="mm", limit=1730):
    while n > 20 and font(n, style).getlength(text) > limit:
        n -= 1
    d.text(
        xy,
        text,
        font=font(n, style),
        fill=color,
        anchor=anchor,
        stroke_width=1,
        stroke_fill=color,
    )


def wrap(line, n, width):
    parts = []
    for token in re.findall(r"[A-Za-z0-9.]+|.", line):
        if not parts or (
            font(n, "cn").getlength(parts[-1] + token) > width
            and token not in "，。！？、：；”」』…"
        ):
            parts.append(token)
        else:
            parts[-1] += token
    return parts


class Stage:
    def __init__(self, plan, cel, cast):
        self.plan = plan
        self.cel = cel
        self.players = {x["companion_id"]: x for x in cast["players"].values()}
        self.models = cast["casts"][-1]["models"]

    @lru_cache(12)
    def bg(self, place, dark):
        im = ImageOps.fit(
            Image.open(dub.HERE / "art" / (place + ".webp")).convert("RGB"), (W, H)
        )
        if dark:
            im = im.filter(ImageFilter.GaussianBlur(10))
        return Image.blend(im, Image.new("RGB", im.size, INK), 0.73 if dark else 0.18)

    @lru_cache(28)
    def art(self, who, height, face=-1):
        if who in self.players:
            name = f"{who}-{self.plan['classes'][who]}.webp"
            p = self.cel / name
            if not p.exists():
                p = ROOT / "web/src/assets/story/companions" / name
        else:
            p = (
                self.cel / "npc-ram.webp"
                if who == "sheep"
                else ROOT / "app/npc_portraits" / f"{who}.webp"
            )
            if not p.exists():
                p = ROOT / "app/npc_portraits" / f"{who}.webp"
        atlas = self.cel / ("faces-" + p.name)
        if face >= 0 and atlas.exists():
            raw = Image.open(atlas).convert("RGBA")
            w, h = raw.width // 3, raw.height // 3
            x, y = face % 3 * w, face // 3 * h
            im = raw.crop((x, y, x + w, y + h))
        else:
            im = Image.open(p).convert("RGBA")
        return im.resize(
            (round(height * im.width / im.height), height), Image.Resampling.LANCZOS
        )

    def frame(self, r, spin=None):
        who = r["role"]
        k = r["refs"][0]
        kind = r["kind"]
        col = COLOR.get(who, GOLD)
        table = kind in ("visual", "player", "guess", "intro", "commentary")
        im = self.bg(r["background"], table).copy()
        d = ImageDraw.Draw(im, "RGBA")

        def portrait(id, x, h, y=126):
            art = self.art(
                id,
                h,
                (
                    self.plan.get("expressions", {}).get(k, -1)
                    if id == who and kind == "player"
                    else -1
                ),
            )
            im.paste(art, (x - art.width // 2, y), art)

        def panel(x, y, w, h, c=GOLD):
            d.rounded_rectangle(
                (x, y, x + w, y + h), 26, (14, 17, 30, 225), outline=c, width=2
            )

        if kind == "visual":
            line = r["line"].split("　")[-1]
            roll = re.search(r"(.+?)：(\d+|-[0-9]+) / DC (\d+) → (.+)", line)
            if roll:
                title, total, dc, result = roll.groups()
                tint = GOLD if spin else ("#93efc7" if result == "成功" else "#ff9278")
                panel(440, 192, 1040, 688, tint)
                label(d, (960, 285), title, 63, WHITE, "title")
                label(d, (960, 385), "难度   " + dc, 44)
                label(d, (960, 551), str(spin or total), 210, tint, "en")
                label(
                    d,
                    (960, 751),
                    (
                        "掷骰中"
                        if spin
                        else self.plan.get("dice", {}).get(k, "") + "   " + result
                    ),
                    68,
                    tint,
                    "title",
                )
            elif k.startswith(("M-", "R-")):
                id = k[2:]
                tint = COLOR[id]
                portrait(id, 470, 1060)
                panel(845, 285, 950, 470, tint)
                reveal = k.startswith("R-")
                title, body = (
                    reversed(line.rsplit(" · ", 1)) if reveal else line.split(" · ", 1)
                )
                label(
                    d,
                    (925, 370),
                    r["actor"]
                    + ("    /    正式裁定" if reveal else "    /    秘密任务"),
                    41,
                    tint,
                    anchor="lm",
                )
                label(d, (925, 492), title, 84, WHITE, "title", "lm")
                for j, s in enumerate(wrap(body, 42, 765)):
                    label(d, (925, 611 + j * 60), s, 42, anchor="lm")
            else:
                title, body = line.split(" · ", 1)
                panel(290, 285, 1340, 500)
                label(d, (960, 370), "PLAYER   VOTE", 34, GOLD, "en")
                label(d, (960, 500), title, 94, WHITE, "title")
                label(d, (960, 663), body, 60, GOLD)
        elif who in self.players:
            side = self.plan.get("sides", {}).get(who) == "right"
            x = 480 if side else 1440
            portrait(who, 1920 - x, 1090 if table else 1000, 120)
            if table:
                name = self.players[who]["name"]
                d.line((x - 305, 326, x + 305, 326), col, 3)
                label(d, (x, 403), name, 102, col, "en")
                label(d, (x, 517), self.players[who]["role"], 53, WHITE, "title")
                caption = self.plan["cards"].get(k, "")
                if kind == "intro":
                    caption = self.models[who]
                if kind == "guess":
                    caption = "猜任务    /    " + self.players[k.split("-")[-1]]["name"]
                if caption:
                    label(d, (x, 639), caption, 41, col, limit=760)
        elif who == "host":
            if board := self.plan.get("boards", {}).get(k):
                panel(265, 229, 1390, 463)
                label(d, (960, 368), board[0], 52, GOLD)
                label(d, (960, 535), board[1], 82, WHITE, "title", limit=1260)
            elif r["scene"] == 2 and "CAST" in r["refs"]:
                label(d, (960, 302), self.plan["title"], 115, GOLD, "en")
                label(d, (960, 439), self.plan["tagline"], 86, WHITE, "title")
                label(
                    d,
                    (960, 610),
                    "     /     ".join(p["name"] for p in self.players.values()),
                    42,
                    WHITE,
                    "en",
                )
            else:
                if r["scene"] in (2, 9):
                    for x, id in zip([300, 742, 1180, 1620], self.players):
                        portrait(id, x, 588, 253)
                else:
                    im = self.bg(r["background"], False).copy()
                    d = ImageDraw.Draw(im, "RGBA")
        elif who in ("guz", "sheep", "noke", "shinebright"):
            portrait(who, 960, 1160, 104)
        if kind != "visual":
            panel(102, 814, 1716, 219, col)
            tag = {
                "commentary": "场外解说",
                "guess": "赛后猜测",
                "player": "玩家发言",
                "intro": "嘉宾登场",
                "roleplay": "角色台词",
                "dm": "主持人",
                "npc": "故事人物",
            }.get(kind, "")
            name = tag if who == "host" else r["actor"] + "    /    " + tag
            w = int(font(36, "cn").getlength(name)) + 72
            d.rounded_rectangle((152, 777, 152 + w, 850), 16, col)
            label(d, (188, 813), name, 36, INK, anchor="lm")
            n = 56
            while len(parts := wrap(r["line"], n, 1540)) > 2:
                n -= 2
            for j, s in enumerate(parts):
                label(d, (960, 930 + (j - (len(parts) - 1) / 2) * 69), s, n, limit=1640)
        d.rounded_rectangle((64, 46, 642, 117), 16, (12, 16, 28, 221))
        label(d, (100, 81), f"{r['scene']:02}", 32, GOLD, "en", "lm")
        label(d, (184, 81), r["chapter"], 34, WHITE, "cn", "lm", 427)
        if r.get("source_scene") and r["kind"] not in ("intro", "guess", "visual"):
            d.rounded_rectangle((1630, 46, 1850, 117), 15, (12, 16, 28, 205))
            label(d, (1740, 81), f"第 {r['source_scene']} 幕", 33)
        return im


def render(root, cel, preview=False):
    def load(name):
        return json.loads((root / name).read_text())

    script = load("editorial/screenplay.json")
    plan = load("editorial/direction.json")
    work = root / "film"
    work.mkdir(exist_ok=True)
    stage = Stage(plan, cel, load("source/cast.json"))
    if preview:
        from .episode import lines

        keys = plan["preview"]
        sheet = Image.new("RGB", (1440, 810))
        bg = plan["opening"]
        for i, ch in enumerate(script["chapters"]):
            for b in ch["beats"]:
                k = b.get("unit")
                if b.get("scene"):
                    bg = next(
                        (name for end, name in plan["locations"] if b["scene"] <= end),
                        bg,
                    )
                if k not in keys:
                    continue
                r = (
                    dict(line=b["text"], role="", source_scene=b.get("scene"), **b)
                    if b["kind"] == "visual"
                    else lines(
                        dict(chapters=[dict(title=ch["title"], beats=[b])]), plan
                    )[0]
                )
                r.update(
                    background=plan["sets"].get(k, bg),
                    scene=i + 1,
                    chapter=ch["title"],
                    actor=b["speaker"],
                )
                j = keys.index(k)
                sheet.paste(
                    stage.frame(r).resize((480, 270)), (480 * (j % 3), 270 * (j // 3))
                )
        sheet.save(work / "proof.jpg", quality=94)
        return
    rows = assemble(script, work, plan)
    if any(row.get("voice") != row["role"] for row in rows if row["kind"] != "visual"):
        raise ValueError("声线与导演表不一致")
    if plan.get("sound"):
        from .sound import direct

        direct(rows, work / "speech", root / "editorial" / plan["sound"])
    print("Scored", len(rows), dub.stamp(rows[-1]["end"]), flush=True)
    meta = [";FFMETADATA1", "title=" + script["title"]]
    shots = ["ffconcat version 1.0"]
    for i, r in enumerate(rows):
        if not i or rows[i - 1]["scene"] != r["scene"]:
            end = next(
                (x["start"] for x in rows[i:] if x["scene"] != r["scene"]),
                rows[-1]["end"],
            )
            meta.extend(
                [
                    "[CHAPTER]",
                    "TIMEBASE=1/24",
                    "START=" + str(r["start"]),
                    "END=" + str(end),
                    "title=" + r["chapter"],
                ]
            )
        duration = r["end"] - r["start"]
        sequence = [(None, duration)]
        if "roll" in r["events"]:
            sequence = [(num, 3) for num in [2, 15, 9, 4, 11, 18, 6, 13, 8, 16]] + [
                (None, duration - 30)
            ]
        for j, (spin, frames) in enumerate(sequence):
            file = f"cue{i:04}-{j}.jpg"
            stage.frame(r, spin).save(work / file, quality=94, subsampling=0)
            shots.extend(
                ["file " + file, "option framerate 24", f"duration {frames/24:.9f}"]
            )
    shots.extend(["file " + file, "option framerate 24"])
    (work / "shots.ffconcat").write_text("\n".join(shots) + "\n")
    (work / "chapters.txt").write_text("\n".join(meta) + "\n")
    score = dict(
        rows=rows,
        levels=dict(speech=1, music=0.6, ambience=0.7, effects=0.9),
        cache=str(work / "speech"),
        step=1000,
        rate=24000,
    )
    (work / "score.json").write_text(json.dumps(score, ensure_ascii=False))
    out = root.parent / "exports"
    out.mkdir(exist_ok=True)
    (out / "sheep.srt").write_text(
        dub.subtitles(
            [
                dict(row, start=row["start"] + 30) if "roll" in row["events"] else row
                for row in rows
            ]
        )
    )
    subprocess.run(["node", dub.HERE / "audio/mix.mjs"], cwd=work, check=True)
    from .export import encoder

    ff = encoder()
    cmd = [
        ff,
        "-loglevel",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        "shots.ffconcat",
        "-f",
        "s16le",
        "-ar",
        "24000",
        "-ac",
        "2",
        "-i",
        "mix.pcm",
        "-i",
        "chapters.txt",
        "-map_metadata",
        "2",
        "-map_chapters",
        "2",
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-vf",
        "fps=24,format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "17",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        "-shortest",
        str(work / "render.mp4"),
    ]
    subprocess.run(cmd, cwd=work, check=True)
    subprocess.run(
        [
            ff,
            "-v",
            "error",
            "-xerror",
            "-i",
            str(work / "render.mp4"),
            "-f",
            "null",
            "-",
        ],
        check=True,
    )
    (work / "render.mp4").replace(out / "sheep.mp4")
    print(out / "sheep.mp4")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("--cel", type=Path, required=True)
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    render(args.run.resolve() / "production", args.cel.resolve(), args.preview)
