"""Offline IndexTTS 1.5 audition. Never changes the campaign or export voice settings."""

import argparse
from array import array
import io
import math
import base64
import html
import json
from pathlib import Path
import subprocess
import wave

ROOT = Path(__file__).resolve().parents[2]
REF = ROOT / ".runtime/theater/voice-reference"
OUT = REF / "index-preview"
LINE = "等一下，你们听见了吗？门外好像有人。我们从后门走吧。"
# One sustained turn per speaker. Trim transitional sounds and other speakers.
CAST = {
    "gpt": ("GPT", "塔琳", "gpt-full", 0.67, 10.55),
    "gemini": ("Gemini", "艾文", "gemini", 1.49, 9.72),
    "deepseek": ("DeepSeek", "伊岚", "deepseek", 0.03, 10.85),
    "claude": ("Claude", "米拉", "claude", 0.03, 9.89),
}


def prompt(key):
    _, _, raw, start, end = CAST[key]
    dst = OUT / (key + "-ref.wav")
    with wave.open(str(REF / (raw + ".wav"))) as audio:
        rate = audio.getframerate()
        audio.setpos(round(start * rate))
        samples = audio.readframes(round((end - start) * rate))
        with wave.open(str(dst), "wb") as w:
            w.setparams(audio.getparams())
            w.writeframes(samples)
    return dst


def balanced(path):
    with wave.open(str(path)) as f:
        assert f.getsampwidth() == 2 and f.getnchannels() == 1
        samples = array("h", f.readframes(f.getnframes()))
        rms = math.sqrt(sum(x * x for x in samples) / len(samples))
        if rms < 1:
            raise ValueError(f"Empty audio: {path}")
        gain = min(3000 / rms, 29000 / max(map(abs, samples)))
        return (
            f.getframerate(),
            array("h", (round(x * gain) for x in samples)).tobytes(),
        )


def wav_bytes(rate, pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        out.writeframes(pcm)
    return buf.getvalue()


def compare():
    tracks = [balanced(OUT / (key + ".wav")) for key in CAST]
    assert all(rate == 24000 for rate, _ in tracks)
    combined = wav_bytes(24000, bytes(28800).join(pcm for _, pcm in tracks))
    (OUT / "four-voices.wav").write_bytes(combined)

    def player(raw):
        data = base64.b64encode(raw).decode()
        return f'<audio controls preload="none" src="data:audio/wav;base64,{data}"></audio>'

    page = """<!doctype html><html lang="zh"><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>狂羊追逐记 · 声线试镜</title><style>
body{background:#14151b;color:#f9efe1;font:16px system-ui;max-width:1100px;margin:5vh auto;padding:16px}
article{display:grid;grid-template-columns:1fr repeat(3,minmax(0,2fr));align-items:center;gap:18px;border-top:1px solid #554637;padding:20px 0}
small{color:#f1c684}audio{width:100%;margin-top:8px}h2{margin:0 0 6px}
p{color:#c1bcba;line-height:1.6}
@media(max-width:860px){article{grid-template-columns:1fr}}
</style><small>THE WILD SHEEP CHASE · LOCAL VOICE TEST</small>
<h1>狂羊追逐记 · 声线试镜</h1>"""
    page += (
        "<p>统一台词　"
        + html.escape(LINE)
        + "</p><p>试听音量已做平衡。参考片段来自 BV1N1CJzxEwV，保留配乐。仅供内部评估。</p>"
    )
    page += "<small>连续试听 · GPT → Gemini → DeepSeek → Claude</small>" + player(
        combined
    )
    for key, (name, role, *_) in CAST.items():
        page += f"<article><div><h2>{role}</h2><small>{name}</small></div>"
        for suffix, title in [
            ("-ref", "视频参考"),
            ("", "IndexTTS 1.5 · 合成"),
            ("-say", "macOS · 原声线"),
        ]:
            page += (
                "<div>"
                + title
                + player(wav_bytes(*balanced(OUT / (key + suffix + ".wav"))))
                + "</div>"
            )
        page += "</article>"
    page += """<script>const all=document.querySelectorAll('audio');for(const a of all)a.onplay=()=>all.forEach(b=>{if(a!==b)b.pause()})</script></html>"""
    (OUT / "compare.html").write_text(page, encoding="utf8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", choices=["cpu", "mps"], default="mps")
    parser.add_argument("--only", choices=CAST)
    parser.add_argument("--seed", type=int, default=812)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    config = json.loads(
        Path(__file__).with_name("audio").joinpath("voices.json").read_text()
    )
    keys = [args.only] if args.only else list(CAST)
    for key in keys:
        prompt(key)
        voice, rate = config["voices"][key]
        path = OUT / (key + "-say.wav")
        if not path.exists():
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
                    str(path),
                ],
                input=LINE,
                text=True,
                check=True,
            )
    if args.prepare:
        return
    if __package__:
        from .index_voice import generate, load_model
    else:
        from index_voice import generate, load_model

    tts = load_model(args.device)
    for key in keys:
        print("Synthesizing", key, flush=True)
        generate(tts, OUT / (key + "-ref.wav"), LINE, OUT / (key + ".wav"), args.seed)
    if all((OUT / (key + ".wav")).exists() for key in CAST):
        compare()


if __name__ == "__main__":
    main()
