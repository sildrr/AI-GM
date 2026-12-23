import torch, json, soundfile as sf, time, sys
from pathlib import Path
from qwen_tts import Qwen3TTSModel

torch.set_num_threads(4)
gpu = max(range(torch.cuda.device_count()), key=lambda i: torch.cuda.mem_get_info(i)[0])
torch.cuda.set_device(gpu)
model = Qwen3TTSModel.from_pretrained(
    "custom", device_map=f"cuda:{gpu}", dtype=torch.bfloat16, attn_implementation="sdpa"
)
p = Path(__file__).parent
jobs = json.load(open(p / "lines.json"))
for turn in range(2):
    for i in range(0, len(jobs), 4):
        group = jobs[i : i + 4]
        torch.manual_seed(317 + turn * 99 + i)
        wavs, sr = model.generate_custom_voice(
            text=[x["spoken"] for x in group],
            language=["Chinese"] * len(group),
            speaker=[x["speaker"] for x in group],
            instruct=[x["instruct"] for x in group],
            max_new_tokens=208,
            temperature=0.8 if turn else 0.7,
        )
        for k, w in enumerate(wavs):
            sf.write(p / f"{i+k:02}-{turn}.wav", w, sr)
            print(i + k, turn, len(w) / sr, flush=True)
