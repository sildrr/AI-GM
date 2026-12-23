"""One SSH batch. Only missing lines and the relevant references cross the wire."""

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def run(host, jobs):
    from .dub import read_audio, spoken_names

    config = Path(__file__).with_name("audio") / "voices.json"
    defaults = json.loads(config.read_text())["index_tts"]
    reference_dir = Path(__file__).resolve().parents[2] / defaults["reference_dir"]
    references = {}
    lines = []
    for role, ref, text, _, seed, *options in jobs:
        # Direct production batches may bypass dub.score. Leave custom auditions alone.
        if not options and Path(ref).resolve() == reference_dir / f"{role}-ref.wav":
            profile = defaults.get("profiles", {}).get(role, {})
            if "temperature" in profile:
                options = [profile["temperature"]]
                seed = profile.get("seed", seed)
        if ref not in references:
            references[ref] = base64.b64encode(Path(ref).read_bytes()).decode()
        lines.append([list(references).index(ref), spoken_names(text), seed, *options])
    cmd = [
        "ssh",
        "-oBatchMode=yes",
        "-oClearAllForwardings=yes",
        "-oConnectTimeout=10",
        "-oServerAliveInterval=20",
        "-oServerAliveCountMax=3",
        "--",
        host,
        "cd ~/ai-gm-voice && .runtime/index-tts/env/bin/python -u scripts/theater/remote_voice.py",
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            proc.stdin.write(json.dumps([list(references.values()), lines]).encode())
            proc.stdin.close()
            for i, (role, _, _, target, *_rest) in enumerate(jobs, 1):
                data = proc.stdout.readline()
                if not data:
                    raise RuntimeError(
                        f"远端配音中断，第 {i} 句未完成，已保留完成的缓存"
                    )
                path = Path(target)
                with tempfile.TemporaryDirectory(dir=path.parent) as d:
                    tmp = Path(d) / "line.wav"
                    tmp.write_bytes(base64.b64decode(data.strip(), validate=True))
                    read_audio(tmp)
                    os.replace(tmp, path)
                print(f"IndexTTS {i}/{len(jobs)} {role}", flush=True)
            if proc.wait():
                raise RuntimeError("远端配音进程异常结束")
        finally:
            if proc.poll() is None:
                proc.kill()


def worker():
    wire = sys.stdout.buffer
    sys.stdout = sys.stderr
    from index_voice import load_model, generate

    refs, lines = json.load(sys.stdin)
    with tempfile.TemporaryDirectory() as d:
        files = []
        for i, ref in enumerate(refs):
            path = Path(d) / f"{i}.wav"
            path.write_bytes(base64.b64decode(ref, validate=True))
            files.append(path)
        import torch

        torch.set_num_threads(3)
        gpu = max(
            range(torch.cuda.device_count()),
            key=lambda i: torch.cuda.mem_get_info(i)[0],
        )
        torch.cuda.set_device(gpu)
        model = load_model(f"cuda:{gpu}")
        out = Path(d) / "result.wav"
        for idx, text, seed, *options in lines:
            generate(model, files[idx], text, out, seed, *options)
            wire.write(base64.b64encode(out.read_bytes()) + b"\n")
            wire.flush()


if __name__ == "__main__":
    worker()
