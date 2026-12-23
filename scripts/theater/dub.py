"""Build a frame-accurate speech journal from the same cues as the browser."""

from array import array
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import wave

HERE = Path(__file__).parent
RATE = 24000
FPS = 24
STEP = RATE // FPS


def cues_for(frames, first, last, chat=False):
    code = (HERE / "stage/timeline.js").read_text() + """
const frames=JSON.parse(require("node:fs").readFileSync(0,"utf8"));
const cues=timeline(frames,process.argv[1]==='true');
const out=cues.map((c,index)=>({
  index,scene:c.scene,actor:c.actor,role:c.person?.companion_id,kind:c.kind,line:c.line,
  handoff:c.handoff, emotion:c.emotion, background:c.background, revision:c.revision,portrait:c.portrait,battle:!!c.board,
  events:c.board && cues[index-1]?.board!==c.board ? (c.board.events||[]).map(e=>e.kind) : []
}));
process.stdout.write(JSON.stringify(out));
"""
    result = subprocess.run(
        ["node", "-e", code, str(chat).lower()],
        input=json.dumps(frames, ensure_ascii=False),
        text=True,
        capture_output=True,
        check=True,
    )
    rows = [r for r in json.loads(result.stdout) if first <= r["scene"] <= last and not r.get("handoff")]
    if not rows:
        raise ValueError("所选范围没有已录制的演出内容")
    return rows


def voice_for(row):
    if row.get("cast_voice"):
        return row["cast_voice"]
    if row["kind"] == "npc":
        for role in ("sheep", "shinebright", "guz", "noke"):
            path = HERE.parents[1] / "app/npc_portraits" / (role + ".webp")
            if (
                path.is_file()
                and row.get("portrait")
                == "npc-" + hashlib.sha256(path.read_bytes()).hexdigest()[:32]
            ):
                return role
        for pattern, role in [
            (
                r"白羊|绵羊|说话的羊|羊形态|\bSheep\b|^羊$",
                "sheep",
            ),
            (
                r"闪辉|夏布莱特|菲尼希尔|闪光|\b(?:Shinebright|Finethir)\b",
                "shinebright",
            ),
            (r"半兽人|古兹|格兹|古斯|\bGuz\b", "guz"),
            (r"诺克|\bNoke\b", "noke"),
        ]:
            if re.search(pattern, row["actor"], re.I):
                return role
        portrait = row.get("portrait")
        if portrait in ("npc-guard", "npc-innkeeper"):
            return "town"
        if portrait == "npc-scholar":
            return "scholar"
        return "npc"
    if row["kind"] in ("dice", "combat", "result", "narration"):
        return "dm"
    return row.get("role") or "dm"


def spoken_names(text):
    """Normalize the voice input only, including old manually respelled cues."""
    return re.sub(r"(?<![A-Za-z])deepseek(?![A-Za-z])|迪普西克", "Deep Seek", text, flags=re.I)


def speakable(text):
    text = spoken_names(text)
    text = re.sub(r"[“”「」『』*\"]", "", text)
    text = re.sub(r"D(\d+)\s*〔([^〕]+)〕", "掷出\\2点", text)
    text = re.sub(r"D(\d+)\s*→", "掷出", text)
    text = re.sub(r"\s*/?\s*DC\s*", "，难度", text)
    text = (
        text.replace("HP", "点生命值")
        .replace("→", "，")
        .replace("·", "，")
        .replace(" / ", "和")
    )
    return re.sub("，+", "，", text).strip()


def pronunciation_filter(neural):
    """Match the longest phrase once. Keep the original cue for display and subtitles."""
    phrases = neural.get("pronunciations", {})
    if not isinstance(phrases, dict) or not all(
        isinstance(k, str) and len(k.strip()) >= 2 and isinstance(v, str) and v.strip()
        for k, v in phrases.items()
    ):
        raise ValueError("pronunciations 需要至少两个字的词组和非空读法")
    if not phrases:
        return lambda text: text
    pattern = re.compile("|".join(map(re.escape, sorted(phrases, key=len, reverse=True))))
    return lambda text: pattern.sub(lambda m: phrases[m.group()], text)


def read_audio(path):
    with wave.open(str(path)) as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (1, 2, RATE):
            raise ValueError("需要 24 kHz 单声道 16 位 WAV")
        samples = array("h", f.readframes(f.getnframes()))
    if max(map(abs, samples), default=0) < 150:
        raise ValueError("配音为空，请检查所配置中文声音是否已安装")
    return samples


def synthesize(cache, text, voice, rate):
    key = hashlib.sha256(
        json.dumps(["say-v1", voice, rate, text, RATE], ensure_ascii=False).encode()
    ).hexdigest()
    target = cache / (key + ".wav")
    hit = target.exists()
    if not hit:
        with tempfile.TemporaryDirectory(dir=cache) as d:
            tmp = Path(d) / "line.wav"
            subprocess.run(
                [
                    "say",
                    "-v",
                    voice,
                    "-r",
                    str(rate),
                    "--file-format=WAVE",
                    "--data-format=LEI16@24000",
                    "-o",
                    str(tmp),
                ],
                input=text,
                text=True,
                check=True,
                timeout=90,
            )
            a = read_audio(tmp)
            left = next(i for i, x in enumerate(a) if abs(x) > 130)
            right = len(a) - next(i for i, x in enumerate(reversed(a)) if abs(x) > 130)
            a = a[max(0, left - 720) : right + 1440]
            with wave.open(str(tmp), "wb") as w:
                w.setparams((1, 2, RATE, 0, "NONE", ""))
                w.writeframes(a.tobytes())
            os.replace(tmp, target)
    return measure(target, hit)


def measure(target, hit):
    a = read_audio(target)
    rms = math.sqrt(sum(x * x for x in a) / len(a))
    gain = min(3100 / rms, 28500 / max(map(abs, a)))
    return target.name, len(a), round(gain, 5), hit


def apply_sheep_effect(audio, neural, root):
    settings = neural.get("sheep_effect")
    if not settings or not any(role == "sheep" for role, _ in audio):
        return
    sample = root / neural["reference_dir"] / settings["sample"]
    effect = HERE / "sheep_voice.py"
    digest = hashlib.sha256(sample.read_bytes() + effect.read_bytes()).hexdigest()
    jobs = []
    for key, (src, _) in audio.items():
        if key[0] != "sheep":
            continue
        identity = json.dumps([src.name, digest, settings], sort_keys=True)
        dst = src.with_name(hashlib.sha256(identity.encode()).hexdigest() + ".wav")
        hit = dst.is_file()
        audio[key] = dst, hit
        if not hit:
            jobs.append([str(src), str(dst)])
    if jobs:
        subprocess.run(
            [root / ".runtime/index-tts/env/bin/python", effect],
            input=json.dumps([{**settings, "sample": str(sample)}, jobs]),
            text=True,
            check=True,
        )


def score(rows, cache, config):
    cache.mkdir(parents=True, exist_ok=True)

    neural = config.get("index_tts", {})
    root = HERE.resolve().parents[1]
    digests = {}
    jobs = {}
    audio = {}

    def assigned(row):
        role = voice_for(row)
        if (
            role in {"town", "scholar"}
            and role not in neural.get("roles", ())
            and role not in config["voices"]
        ):
            return "npc"
        return role

    pronounce = pronunciation_filter(neural)

    def spoken(role, row):
        text = speakable(row["line"])
        return pronounce(text) if role in neural.get("roles", ()) else text

    for row in rows:
        role = assigned(row)
        text = spoken(role, row)
        if role not in neural.get("roles", ()) or not re.search(r"\w", text):
            continue
        voice_id = neural.get("aliases", {}).get(role, role)
        ref = root / neural["reference_dir"] / f"{voice_id}-ref.wav"
        if not ref.is_file():
            raise FileNotFoundError(
                f"缺少本地声线参考 {ref}，可用 --say-only 导出系统声音"
            )
        if ref not in digests:
            digests[ref] = hashlib.sha256(ref.read_bytes()).hexdigest()
        digest = digests[ref]
        profile = neural.get("profiles", {}).get(role, {})
        seed = profile.get("seed", neural["seed"])
        options = [profile["temperature"]] if "temperature" in profile else []
        # Both forms use the same dry take. Keep the processed copy separate.
        dry_role = (
            "shinebright" if role == "sheep" and neural.get("sheep_effect") else role
        )
        key = json.dumps(["index-1.5-v1", dry_role, digest, seed, text, RATE, *options])
        target = cache / (hashlib.sha256(key.encode()).hexdigest() + ".wav")
        hit = target.is_file()
        audio[role, text] = target, hit
        if not hit:
            jobs[target] = [role, str(ref), text, str(target), seed, *options]
    if jobs and (host := os.getenv("THEATER_TTS_SSH")):
        from .remote_voice import run

        run(host, list(jobs.values()))
    elif jobs:
        python = root / ".runtime/index-tts/env/bin/python"
        if not python.is_file():
            raise RuntimeError("缺少 IndexTTS 本地环境，可用 --say-only 导出系统声音")
        subprocess.run(
            [python, "-u", HERE / "index_voice.py"],
            input=json.dumps(list(jobs.values())),
            text=True,
            check=True,
        )

    apply_sheep_effect(audio, neural, root)

    def prepare(row):
        role = assigned(row)
        text = spoken(role, row)
        if not re.search(r"\w", text):
            return None
        if (role, text) in audio:
            engine = "index-tts-1.5"
            name, n, gain, hit = measure(*audio[role, text])
        else:
            engine = "say"
            name, n, gain, hit = synthesize(cache, text, *config["voices"][role])
        result = dict(row, voice=role, engine=engine, file=name, samples=n, gain=gain, hit=hit)
        if text != speakable(row["line"]):
            result["tts_text"] = text
        return result

    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = [r for r in pool.map(prepare, rows) if r]
    at = 0
    for i, r in enumerate(rows):
        new_scene = i == 0 or rows[i - 1]["scene"] != r["scene"]
        changed = i > 0 and rows[i - 1]["actor"] != r["actor"]
        lead = (
            520
            if i == 0
            else 300 if new_scene or r["kind"] == "dice" else 110 if changed else 45
        )
        tail = (
            900
            if i == len(rows) - 1
            else config["gap_ms"] if changed or new_scene else 145
        )
        count = math.ceil((r["samples"] + (lead + tail) * 24) / STEP)
        r.update(start=at, lead=lead * 24, end=at + max(count, 24))
        at = r["end"]
    return rows


def stamp(frame):
    seconds, ms = divmod(round(frame * 1000 / FPS), 1000)
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes//60:02}:{minutes%60:02}:{seconds:02},{ms:03}"


def subtitles(rows):
    return "".join(
        f"{i}\n{stamp(r['start'])} --> {stamp(r['end'])}\n{r['actor']}：{r['line']}\n\n"
        for i, r in enumerate(rows, 1)
    )
