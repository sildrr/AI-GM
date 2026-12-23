"""Offline IndexTTS worker. Run inside the dedicated torch environment."""

import json
import os
from pathlib import Path
import sys
import tempfile
import warnings

HOME = Path(__file__).resolve().parents[2] / ".runtime/index-tts"


def load_model(device):
    sys.path.insert(0, str(HOME / "index-tts-2.0.0"))
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["PYTORCH_ENABLE_MPS_FALLBACK"] = "1"
    from indextts.infer import IndexTTS

    weights = HOME / "weights"
    return IndexTTS(
        cfg_path=str(weights / "config.yaml"),
        model_dir=str(weights),
        device=device,
        use_fp16=device.startswith("cuda"),
        use_cuda_kernel=False,
    )


def trim_silence(path, *, head=0.05, tail=0.25, threshold=150, win_s=0.02):
    """Cut excessive leading/trailing silence produced by the vocoder.

    Some MPS outputs keep padding silence past the end of speech, which can
    exceed the mel-token cap or inflate subtitle pauses. Keep a short natural
    tail (matching previously cached takes) and a minimal head.
    """
    import array
    import math
    import wave

    with wave.open(str(path)) as f:
        rate = f.getframerate()
        samples = array.array("h", f.readframes(f.getnframes()))
        n = len(samples)
    win = max(1, int(rate * win_s))
    speech = [
        i
        for i in range(0, n - win + 1, win)
        if math.sqrt(sum(x * x for x in samples[i : i + win]) / win) > threshold
    ]
    if not speech:
        return
    first, last = speech[0], speech[-1] + win
    start = max(0, first - int(rate * head))
    end = min(n, last + int(rate * tail))
    if start == 0 and end == n:
        return
    trimmed = samples[start:end]
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(trimmed.tobytes())


def generate(model, reference, text, path, seed, temperature=1.0):
    import torch

    if __package__:
        from .dub import read_audio, spoken_names
    else:
        from dub import read_audio, spoken_names

    torch.manual_seed(seed)
    with tempfile.TemporaryDirectory(dir=path.parent) as d, warnings.catch_warnings():
        tmp = Path(d) / "line.wav"
        warnings.filterwarnings(
            "error", message=".*generation stopped due to exceeding.*"
        )
        model.infer(
            audio_prompt=str(reference),
            text=spoken_names(text),
            output_path=str(tmp),
            max_mel_tokens=max(420, min(900, len(text) * 16)),
            num_beams=3,
            temperature=temperature,
        )
        trim_silence(tmp)
        read_audio(tmp)
        os.replace(tmp, path)


if __name__ == "__main__":
    jobs = json.load(sys.stdin)
    model = load_model("mps")
    for i, (role, reference, text, path, seed, *options) in enumerate(jobs, 1):
        print(f"IndexTTS {i}/{len(jobs)} {role} {text}", flush=True)
        generate(model, reference, text, Path(path), seed, *options)
