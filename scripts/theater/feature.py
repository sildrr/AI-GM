"""Player-led cut. Read the reviewed 24 fps timeline; reactions hold for the whole turn."""

from pathlib import Path
import json, sys, math
from PIL import Image, ImageDraw
from .performance import (
    Director,
    panel,
    label,
    font,
    GOLD,
    INK,
    WHITE,
    COLORS,
    NAMES,
    wrap,
)
from .dub import subtitles


def seats(rows):
    """Keep two-shots fixed across a conversation, including consecutive clips."""
    ranks = ["deepseek", "gemini", "claude", "gpt"]
    for i, r in enumerate(rows):
        role = r["role"]
        if role not in ranks:
            continue
        if r.get("solo", r["badge"] in ("战士", "法师", "牧师", "游荡者")):
            r["actors"] = [role]
            continue
        for dist in range(1, 9):
            for sign in (1, -1):
                j = i + dist * sign
                if j < 0 or j >= len(rows):
                    continue
                other = rows[j]["role"]
                if (
                    other in ranks
                    and other != role
                    and all(
                        v["role"] in ranks and v["place"] == r["place"]
                        for v in rows[min(i, j) : max(i, j) + 1]
                    )
                ):
                    r["actors"] = sorted([role, other], key=ranks.index)
                    break
            if "actors" in r:
                break
        r.setdefault("actors", [role])
    # Expressions persist in reverse shots until the next turn or a scene change.
    faces = {}
    for r in rows:
        if not r.get("actors"):
            faces = {}
        faces[r["role"]] = r["face"]
        r["faces"] = [faces.get(w, -1) for w in r.get("actors", [])]


class Feature(Director):
    def shot(self, r, reveal=True):
        im = self.view(r["place"]).copy()
        dr = ImageDraw.Draw(im, "RGBA")

        def art(role, x, y=80, h=1030, face=-1):
            a = self.art(role, h, face)
            im.paste(a, (x - a.width // 2, y), a)

        def chip(x, y, t, col=INK):
            w = round(font(36, "cn").getlength(t)) + 76
            panel(dr, x - w // 2, y, w, 66, col, r=19)
            label(dr, (x, y + 34), t, 36, WHITE)

        if r.get("actors"):
            for role, x, face in zip(
                r["actors"], [500, 1420] if len(r["actors"]) == 2 else [960], r["faces"]
            ):
                art(role, x, face=face)
            if r["badge"]:
                chip(960, 47, r["badge"], COLORS[r["role"]])
            return im
        title = r["title"]
        parts = r["info"].split("|")
        who = r["who"]
        dr.rectangle((0, 0, 1920, 1080), fill=(12, 9, 29, 84))
        if " " in who:
            label(dr, (960, 100), title, 62, GOLD)
            for j, role in enumerate(who.split()):
                x = 505 + j * 910
                art(role, x, 181, 840)
                panel(dr, x - 421, 653, 842, 191, (20, 16, 34, 245), COLORS[role], 30)
                chip(x, 614, NAMES[role], COLORS[role])
                lines = wrap(parts[min(j, len(parts) - 1)], 41, 770)
                for l, t in enumerate(lines):
                    label(
                        dr, (x, 747 + 54 * l - 27 * (len(lines) - 1)), t, 41, limit=770
                    )
        elif who == "dice":
            panel(dr, 310, 193, 1300, 592, (19, 16, 34, 237), GOLD, 43)
            label(dr, (960, 302), title, 60)
            tag = r.get("tag")
            if tag:
                label(dr, (960, 461), parts[0] if reveal else "D20", 112, GOLD, "en")
                if reveal:
                    label(dr, (960, 609), parts[1], 49)
                    chip(960, 679, tag, "#237159" if tag == "成功" else "#a44739")
            else:
                label(dr, (960, 496), parts[0], 69, GOLD)
                if len(parts) > 1:
                    label(dr, (960, 637), parts[1], 48)
        else:
            if who:
                art(who, 455, 62, 1070)
            elif r["role"] == "host":
                for j, role in enumerate(["deepseek", "claude", "gemini", "gpt"]):
                    art(role, 280 + j * 450, 115, 600)
            x, y, w = (
                (1330, 466, 1090)
                if who
                else (960, 667 if r["role"] == "host" else 510, 1440)
            )
            panel(dr, x - w // 2, y - 171, w, 346, (20, 16, 34, 230), GOLD, 34)
            label(
                dr,
                (x, y - 77),
                title,
                69,
                GOLD,
                "en" if title.isascii() else "cn",
                limit=w - 80,
            )
            for k, t in enumerate(parts):
                label(
                    dr,
                    (x, y + 64 + 64 * k - 32 * (len(parts) - 1)),
                    t,
                    49,
                    limit=w - 78,
                )
        return im


def render(d, cel, proof=False):
    read = lambda name: json.loads((d / name).read_text())
    rows = read("timing.json")
    seats(rows)
    director = Feature(
        read("../editorial/direction.json"), cel, read("../source/cast.json")
    )
    shots = ["ffconcat version 1.0"]
    chapters = [";FFMETADATA1"]
    marks = []
    sheet = Image.new("RGB", (1440, 1350))
    sample = [
        0,
        1,
        4,
        10,
        11,
        12,
        33,
        44,
        55,
        68,
        86,
        98,
        120,
        152,
        155,
        173,
        175,
        176,
        206,
        207,
    ]
    for r in rows:
        i = r["index"]
        duration = r["end"] - r["start"]
        if proof and i not in sample:
            continue
        if r["chapter"]:
            marks.append((r["start"], r["chapter"]))
        base = director.shot(r)
        if proof:
            n = sample.index(i)
            if r["role"] != "card":
                base = director.frame_at(r, base, 1)
            sheet.paste(base.resize((360, 203)), ((n % 4) * 360, n // 4 * 203))
            continue
        cuts = [0]
        if r.get("tag"):
            cuts.append(36 if r["tag"] == "成功" else 19)
        if r["role"] not in ("host", "card"):
            total = max(1, round((duration - 4) * 0.83))
            steps = min(len(r["text"]), max(1, total // 5))
            cuts = [round(total * k / steps) for k in range(steps)]
        for j, k in enumerate(cuts):
            frame = base
            if r.get("tag") and not j:
                frame = director.shot(r, False)
            if r["role"] != "card":
                frame = director.frame_at(r, base, (j + 1) / len(cuts))
            name = f"frames/{i:03}-{j:03}.jpg"
            frame.save(d / name, quality=92, subsampling=0)
            end = cuts[j + 1] if j + 1 < len(cuts) else duration
            shots.extend(
                ["file " + name, "option framerate 24", f"duration {(end-k)/24:.9f}"]
            )
    if proof:
        sheet.crop((0, 0, 1440, 1015)).save(d / "proof.jpg", quality=92)
        return
    shots.extend(["file " + name, "option framerate 24"])
    for (start, title), end in zip(
        marks, [v[0] for v in marks[1:]] + [rows[-1]["end"]]
    ):
        chapters.extend(
            [
                "[CHAPTER]",
                "TIMEBASE=1/24",
                f"START={start}",
                f"END={end}",
                f"title={title}",
            ]
        )
    (d / "chapters.txt").write_text("\n".join(chapters) + "\n")
    (d / "shots.ffconcat").write_text("\n".join(shots) + "\n")
    (d / "sheep-feature.srt").write_text(subtitles(rows))


if __name__ == "__main__":
    render(Path(sys.argv[1]), Path(sys.argv[2]), "--proof" in sys.argv)
