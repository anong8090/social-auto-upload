# -*- coding: utf-8 -*-
"""x_thread_prepare 拆帖计权回归：X 中文按 2 计权（2026-12-22 固化）。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.x_thread_prepare import TWEET_LIMIT, main, split_thread, tweet_weight


class TestTweetWeight(unittest.TestCase):
    def test_cjk_counts_double(self):
        self.assertEqual(tweet_weight("中文字"), 6)
        self.assertEqual(tweet_weight("abc"), 3)
        self.assertEqual(tweet_weight("AI识别"), 2 + 4)

    def test_140_hanzi_is_limit(self):
        self.assertEqual(tweet_weight("字" * 140), TWEET_LIMIT)
        self.assertGreater(tweet_weight("字" * 141), TWEET_LIMIT)


class TestSplitThread(unittest.TestCase):
    def test_short_passthrough(self):
        text = "模型可以起草，不能放行。"
        self.assertEqual(split_thread(text), [text])

    def test_long_chinese_split_within_weight(self):
        # 300 个汉字：旧 len() 判定只会拆 2 条且超 X 实际上限；计权后必须每条 ≤280
        text = ("这是一句用来验证计权拆帖的中文句子。" * 20).strip()
        chunks = split_thread(text)
        self.assertGreater(len(chunks), 2)
        for c in chunks:
            self.assertLessEqual(tweet_weight(c), TWEET_LIMIT, c)

    def test_mixed_text_split(self):
        text = ("AI 落地要看错误率、发现延迟和扩散范围。" * 15).strip()
        chunks = split_thread(text)
        for c in chunks:
            self.assertLessEqual(tweet_weight(c), TWEET_LIMIT, c)

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            split_thread("  ")


class TestPublishRejected(unittest.TestCase):
    def test_publish_flag_exits_before_prepare(self):
        self.assertEqual(main(["--publish", "--date", "2026-12-23"]), 2)


if __name__ == "__main__":
    unittest.main()