"""Offline Qwen VoiceDesign audition. Use the separate Qwen environment."""

import argparse
import json
import os
from pathlib import Path

LINE = "劳驾，先把卷轴念完。我是个法师，当然认识自己的笔迹！"
BASE = (
    "中文普通话，六十岁左右的男精灵法师，成熟男性中音，清亮中带一点沙哑，"
    "咬字讲究，文雅又自负。前半句礼貌催促，后半句因为被怀疑而有点气恼，特别强调自己的。"
)
STYLES = {
    "elf": "自然沉稳，胸腔共鸣，像一位习惯发号施令的老教授。说话有节奏，音量适中。",
    "sheep-a": "他变成了会说人话的绵羊。保留年长男性嗓音，发声位置靠前，鼻腔共鸣明显，"
    "声音略细，长元音带短促、细密的羊鸣式颤动。努力维持体面。每个字都要听清。",
    "sheep-b": "他现在是一只急得直跺蹄子的公绵羊，用很重的鼻音说人话。"
    "声音挤在喉咙里，音高忽上忽下，拖长的元音像绵羊咩叫一样快速抖动，"
    "越辩解越控制不住羊腔。年长男性，滑稽而清晰。",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=Path("design"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--line", default=LINE)
    parser.add_argument("--seed", type=int, default=812)
    parser.add_argument("--device", default="cuda:0")
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    import torch
    import soundfile as sf
    from qwen_tts import Qwen3TTSModel

    torch.set_num_threads(3)
    torch.cuda.set_device(args.device)
    model = Qwen3TTSModel.from_pretrained(
        str(args.model.resolve()),
        device_map=args.device,
        dtype=torch.bfloat16,
        attn_implementation="sdpa",
    )
    args.out.mkdir(parents=True, exist_ok=True)
    for name, style in STYLES.items():
        params = dict(text=args.line, language="Chinese", instruct=BASE + style)
        torch.manual_seed(args.seed)
        print(name, flush=True)
        waves, rate = model.generate_voice_design(**params, max_new_tokens=200)
        path = args.out / (name + ".wav")
        sf.write(path, waves[0], rate)
        path.with_suffix(".json").write_text(
            json.dumps(dict(**params, seed=args.seed), ensure_ascii=False, indent=2)
        )
        print(rate, len(waves[0]) / rate, flush=True)


if __name__ == "__main__":
    main()
