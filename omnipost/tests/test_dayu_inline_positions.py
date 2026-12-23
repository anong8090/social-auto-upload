# -*- coding: utf-8 -*-
"""大鱼号内文图位置闸门：禁止图片全堆正文末尾（2026-12-23 固化）。"""
import asyncio
import sys
import unittest
from pathlib import Path

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(OMNIPOST_DIR))
sys.path.insert(0, str(OMNIPOST_DIR / "scripts"))

from uploader.dayu_uploader.main import DayuPost  # noqa: E402


BODY = """第一段正文，用来定位开头。

第二段正文。

[[插图1]]

第三段正文，紧跟第一张图。

第四段正文，结尾段落。

[[插图2]]

注：文中机制据公开资料整理。
"""


class _Frame:
    def __init__(self, nodes):
        self.nodes = nodes

    async def evaluate(self, _js, _sel):
        return self.nodes


class _Editor:
    pass


class _Page:
    def __init__(self, frame):
        self.frame = frame

    async def evaluate(self, _js, _sel):
        return self.frame.nodes


class TestDayuInlinePositions(unittest.TestCase):
    def test_gate_passes_when_images_between_paragraphs(self):
        nodes = [
            {"i": 0, "text": "第一段正文，用来定位开头", "imgCount": 0},
            {"i": 1, "text": "第二段正文", "imgCount": 0},
            {"i": 2, "text": "", "imgCount": 1},
            {"i": 3, "text": "第三段正文，紧跟第一张图", "imgCount": 0},
            {"i": 4, "text": "第四段正文，结尾段落", "imgCount": 0},
            {"i": 5, "text": "", "imgCount": 1},
            {"i": 6, "text": "注：文中机制据公开资料整理", "imgCount": 0},
        ]
        error = asyncio.run(
            DayuPost._verify_inline_image_positions(_Page(_Frame(nodes)), _Editor(), None, BODY, 2)
        )
        self.assertEqual(error, "")

    def test_gate_blocks_images_dumped_at_end(self):
        # 末段之后堆 2 张图（2026-12-23 实际事故形态）
        nodes = [
            {"i": 0, "text": "第一段正文，用来定位开头", "imgCount": 0},
            {"i": 1, "text": "第二段正文", "imgCount": 0},
            {"i": 2, "text": "第三段正文，紧跟第一张图", "imgCount": 0},
            {"i": 3, "text": "第四段正文，结尾段落", "imgCount": 0},
            {"i": 4, "text": "注：文中机制据公开资料整理", "imgCount": 0},
            {"i": 5, "text": "", "imgCount": 1},
            {"i": 6, "text": "", "imgCount": 1},
        ]
        error = asyncio.run(
            DayuPost._verify_inline_image_positions(_Page(_Frame(nodes)), _Editor(), None, BODY, 2)
        )
        self.assertIn("堆在最后一段之后", error)

    def test_fill_fields_calls_caret_reset_and_position_gate(self):
        source = (OMNIPOST_DIR / "uploader" / "dayu_uploader" / "main.py").read_text(encoding="utf-8")
        self.assertIn("_place_caret_after_last_image(page, editor, frame)", source)
        self.assertIn("_verify_inline_image_positions(", source)
        self.assertLess(
            source.index("_place_caret_after_last_image(page, editor, frame)"),
            source.index("async def _try_inline_image"),
        )


if __name__ == "__main__":
    unittest.main()
