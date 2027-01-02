# -*- coding: utf-8 -*-
"""X 文章说明文字检查：空文案、超限、品牌外链必须拦住。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.x_article_caption_check import CAPTION_LIMIT, check_caption, check_caption_with_warnings
from scripts.x_thread_prepare import tweet_weight


class TestXArticleCaptionCheck(unittest.TestCase):
    def test_empty_caption_fails(self):
        self.assertTrue(check_caption(""))
        self.assertTrue(check_caption("   \n"))

    def test_approved_caption_passes(self):
        text = (
            "演示到 90% 不难，难的是剩下 10% 交给谁。\n"
            "模型会补零算平，分类猜偏会滤死正确档案，异步会冲掉手改，另起炉灶则审计对不上原单。"
            "认单拆三层，匹配与分类分轨，行上挂版本号，原单快照单独存。"
            "从 72% 到 90%，靠逐张核对，不靠换模型。剩下的不确定，留给人拍板。"
        )
        self.assertLessEqual(tweet_weight(text), CAPTION_LIMIT)
        self.assertEqual(check_caption(text), [])

    def test_over_limit_fails(self):
        text = "字" * 129
        self.assertGreater(tweet_weight(text), CAPTION_LIMIT)
        errors = check_caption(text)
        self.assertTrue(any("超过上限" in err for err in errors))

    def test_brand_and_link_fail(self):
        errors = check_caption("详见河狸云公众号 https://mp.weixin.qq.com/s/demo")
        self.assertTrue(any("品牌" in err or "外链" in err for err in errors))

    def test_conversion_warnings_on_relative_time_and_no_false_tool_warning(self):
        errors, warnings = check_caption_with_warnings(
            "今天下午我用 Mac Mini + T3 Code 搭了一套底座，流程直接跑通。"
        )
        self.assertEqual(errors, [])
        self.assertFalse(any("私有/小众工具名" in w for w in warnings))
        self.assertTrue(any("相对时间词" in w for w in warnings))
        self.assertTrue(any("不含具体数字" in w for w in warnings))

    def test_clean_caption_has_no_conversion_warnings(self):
        errors, warnings = check_caption_with_warnings(
            "不懂代码的产品经理，7 天合 50+ 提交拿核心库合并权限：三层规则、只读审稿、真环境验货，Claude Code 也能照搬。"
        )
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
