"""Run with the renderer Python and FFMPEG set to the local encoder."""

import tempfile
import unittest
from pathlib import Path


class StudioTest(unittest.TestCase):
    def setUp(self):
        try:
            from scripts.theater import production
        except ModuleNotFoundError as e:
            if e.name not in ("PIL", "imageio_ffmpeg"):
                raise
            self.skipTest("需要剧场渲染环境")
        self.p = production

    def test_rough_cards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "source").mkdir()
            self.p.save(root / "source/cast.json", dict(players={}))
            text = "四条牧羊犬齐声狂吠，两个牧羊人从腰间抽出木棍。灰影从树林蹿出来，直扑羊群。"
            draft = dict(
                chapters=[
                    dict(
                        title="开局",
                        place="forest",
                        beats=[
                            dict(
                                kind="visual",
                                speaker="GPT",
                                text="任务卡 · GPT　用合理的方式让 DeepSeek 承认这次计划有效。",
                            ),
                            dict(kind="dm", speaker="DM", text=text),
                            dict(kind="player", speaker="GPT", text="羊在哪？"),
                        ],
                    )
                ]
            )
            self.p.save(root / "draft.json", draft)
            work = root / "studio"
            self.p.from_script(work, root / "draft.json", root, root, "试片")
            cfg = self.p.load(work / "episode.json")
            shots = cfg["shots"]
            self.assertEqual(shots[0]["title"], "任务卡 · GPT")
            self.assertIn("DeepSeek", shots[0]["info"])
            self.assertEqual(
                text, "".join(r["info"].replace("|", "") for r in shots[1:-1])
            )
            self.assertEqual(shots[-1]["role"], "gpt")
            rows, _ = self.p.timeline(work, cfg, True)
            self.assertEqual(rows[-1]["actors"], ["gpt"])
            self.assertTrue(all(r["place"] == "forest" for r in rows))
            with self.assertRaises(FileExistsError):
                self.p.from_script(work, root / "draft.json", root, root, "试片")

    def test_stale_audio_rejected_before_read(self):
        cfg = dict(
            version=1,
            shots=[
                dict(
                    role="gpt",
                    text="新台词",
                    recorded_text="旧台词",
                    take="missing.wav",
                )
            ],
        )
        with self.assertRaisesRegex(ValueError, "录音与台词不符"):
            self.p.timeline(Path("."), cfg)

    def test_dice_timing(self):
        for tag, reveal in [("成功", 36), ("失败", 19)]:
            self.assertEqual(
                self.p.exposure(dict(start=0, end=72, tag=tag)), [reveal, 72 - reveal]
            )
