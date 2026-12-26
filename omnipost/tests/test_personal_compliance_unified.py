# -*- coding: utf-8 -*-
"""个人 IP 四端统一合规闸门与发布查重异常显式暴露测试。"""
from __future__ import annotations

import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
if str(OMNIPOST_DIR) not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR))
if str(OMNIPOST_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR / "scripts"))

from myUtils import content_lines, preflight, publish_record  # noqa: E402
from scripts import (  # noqa: E402
    check_argument_overlap,
    compliance_check as cc,
    ip_sequence_status,
    publish_ai_share as short_ip,
    publish_ai_share_longform as long_ip,
    x_article_caption_check as x_cap,
    x_thread_prepare as x_thr,
)


class UnifiedPersonalComplianceAndRecordErrorTests(unittest.TestCase):
    def setUp(self) -> None:
        content_lines._load.cache_clear()

    def test_x_caption_blocks_zero_tolerance_absolute_first_public_level_and_brands(self) -> None:
        for bad_text in (
            "这套行业第一的做法能直接省人",
            "我们首创的这套企业工作流已经跑通",
            "在瑞信内部项目里测过免费试跑",
            "在意枢和知枢里验证过这套规则",
            "在河狸云线上跑过两周",
        ):
            errs = x_cap.check_caption(bad_text)
            self.assertTrue(errs, f"X 说明文字漏拦了违规内容: {bad_text}")

    def test_x_thread_blocks_public_level_and_brands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            day_dir = Path(tmp) / "2026-12-26"
            day_dir.mkdir()
            body = "我们首创了一套不用人看的验收闭环，在河狸云现场核对原始单据。" + ("现场核对原始凭证与边界条件。" * 14)
            (day_dir / "内容.md").write_text(f"# 验收闭环\n\n{body}", encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                x_thr.precheck(day_dir)
            msg = str(ctx.exception)
            self.assertIn("首创", msg)
            self.assertIn("河狸云", msg)

    def test_longform_scans_title_and_html_and_treats_overlap_crash_as_blocking_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            long_dir = Path(tmp) / "长文-测试统一闸门"
            long_dir.mkdir()
            clean_body = "把人工口头核对规则写进单源脚本，每次变更自动做离线回归。" * 22
            # 违规词只藏在标题和 HTML 里，Markdown body 本身干净
            (long_dir / "内容.md").write_text(f"# 行业第一的审单方法\n\n{clean_body}", encoding="utf-8")
            # 仅在 HTML 属性（如 <a href="...">）夹带外部官网域名也必须被拦住
            (long_dir / "正文排版.html").write_text(
                f'<section><p>{clean_body} 我们首创这套方法并在瑞信跑通，河狸云也在用。<a href="https://www.ricent.com/docs">详单</a></p></section>',
                encoding="utf-8",
            )
            (long_dir / "01.png").write_bytes(b"\x89PNG\r\n\x1a\n")

            with patch.object(check_argument_overlap, "analyze_all", side_effect=RuntimeError("overlap broken")):
                res = long_ip.check_content(long_dir, 100, [12])

            joined_errors = "\n".join(res["errors"])
            joined_warnings = "\n".join(res["warnings"])
            self.assertIn("行业第一", joined_errors)
            self.assertIn("首创", joined_errors)
            self.assertIn("瑞信", joined_errors)
            self.assertIn("www.ricent.com", joined_errors)
            self.assertIn("论点级查重执行失败", joined_errors)
            # 公众号长文允许「河狸云」作为提醒而不硬拦
            self.assertIn("河狸云", joined_warnings)

    def test_shortform_blocks_absolute_first_and_corrupt_published_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ip_root = tmp_path / "AI能力分享内容线"
            day_dir = ip_root / "2026-12-26"
            day_dir.mkdir(parents=True)
            body = "这套行业第一的验收动作，每次上线前都要核对原始凭证与边界条件。" * 8
            (day_dir / "内容.md").write_text(f"# 验收不能靠猜\n\n{body}", encoding="utf-8")
            (day_dir / "01.png").write_bytes(b"\x89PNG\r\n\x1a\n")

            with patch.object(short_ip, "PROJECT_DIR", tmp_path), patch.object(
                short_ip, "OMNIPOST_DIR", tmp_path / "omnipost"
            ), patch.object(short_ip, "MAINLINE_TEXT_ROOT", tmp_path / "mainline"), patch.object(
                short_ip, "MATERIAL_ROOT", ip_root
            ), patch.object(short_ip, "PUBLISHED_LOG", tmp_path / "none.json"):
                with self.assertRaises(ValueError) as ctx:
                    short_ip.precheck(day_dir, [1])
                self.assertIn("行业第一", str(ctx.exception))

            # PUBLISHED_LOG 损坏（非法 JSON 或非数组结构 {}）时禁止静默吞错
            clean_body = "每次上线前都要核对原始凭证与边界条件，发现异常立即停机转人工。" * 8
            (day_dir / "内容.md").write_text(f"# 验收不能靠猜\n\n{clean_body}", encoding="utf-8")
            for bad_payload, expected_msg in (("{broken json", "损坏不可读"), ("{}", "结构非法")):
                bad_log = tmp_path / "bad_published.json"
                bad_log.write_text(bad_payload, encoding="utf-8")
                with patch.object(short_ip, "PROJECT_DIR", tmp_path), patch.object(
                    short_ip, "OMNIPOST_DIR", tmp_path / "omnipost"
                ), patch.object(short_ip, "MAINLINE_TEXT_ROOT", tmp_path / "mainline"), patch.object(
                    short_ip, "MATERIAL_ROOT", ip_root
                ), patch.object(short_ip, "PUBLISHED_LOG", bad_log):
                    with self.assertRaises(ValueError) as ctx2:
                        short_ip.precheck(day_dir, [1])
                    self.assertIn(expected_msg, str(ctx2.exception))

        # X 说明文字也应保留公开分级提醒词输出
        cap_errs, cap_warns = x_cap.check_caption_with_warnings("把内部数据脱敏前必须先建离线回归检查清单。")
        self.assertFalse(cap_errs)
        self.assertTrue(any("内部数据" in w for w in cap_warns))

    def test_publish_record_queries_raise_instead_of_swallowing_sqlite_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_db = Path(tmp)  # 目录冒充 SQLite 文件，触发 OperationalError
            with self.assertRaises(publish_record.PublishRecordQueryError):
                publish_record.find_published_record(bad_db, "50", 5)
            with self.assertRaises(publish_record.PublishRecordQueryError):
                publish_record.tieba_published_state(bad_db, "50")
            with self.assertRaises(publish_record.PublishRecordQueryError):
                publish_record.find_any_attempt_record(bad_db, "50", 7)

    def test_dynamic_banned_words_fail_closed_and_legacy_isolation(self) -> None:
        original = cc._DYNAMIC_BANNED_PATH
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_rule = Path(tmp) / "dynamic_banned_words.json"
                title = "工程现场图纸版本统一与批注归档实操"
                body = "工程现场图纸版本混乱，需要统一入口与批注归档，避免交接时反复找图。" * 28

                tmp_rule.write_text(
                    '{"high_risk": ["违规", "低质量"], "suspicious": [], "platform_specific": {}}',
                    encoding="utf-8",
                )
                m = importlib.reload(cc)
                m._DYNAMIC_BANNED_PATH = tmp_rule
                m._load_dynamic_banned()
                res_legacy = m.compliance_check(title, body, 5, has_cover=True, inline_count=2)
                self.assertTrue(res_legacy["passed"], str(res_legacy["problems"]))

                tmp_rule.write_text("{not json", encoding="utf-8")
                m = importlib.reload(cc)
                m._DYNAMIC_BANNED_PATH = tmp_rule
                m._load_dynamic_banned()
                res_corrupt = m.compliance_check(title, body, 5, has_cover=True, inline_count=2)
                self.assertFalse(res_corrupt["passed"])
                self.assertTrue(any("词库" in p for p in res_corrupt["problems"]))

                tmp_rule.write_text(
                    json.dumps(
                        {
                            "schema_version": "evidence-v2",
                            "status": "observation_proposal",
                            "high_risk": sorted(preflight.STATIC_BANNED_WORDS),
                            "suspicious": [],
                            "platform_specific": {},
                            "observed_terms": [],
                        }
                    ),
                    encoding="utf-8",
                )
                m = importlib.reload(cc)
                m._DYNAMIC_BANNED_PATH = tmp_rule
                m._load_dynamic_banned()
                res_ok = m.compliance_check(title, body, 5, has_cover=True, inline_count=2)
                self.assertTrue(res_ok["passed"], str(res_ok["problems"]))
                res_banned = m.compliance_check(title, "免费试跑" + body, 5, has_cover=True, inline_count=2)
                self.assertFalse(res_banned["passed"])
                self.assertTrue(any("免费试跑" in p for p in res_banned["problems"]))
        finally:
            cc._DYNAMIC_BANNED_PATH = original
            importlib.reload(cc)

    def test_ip_sequence_status_verify_skips_retired_and_normalizes_subdirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ip_root"
            root.mkdir()
            for name in ("2026-11-12", "2026-12-26_topic"):
                d = root / name
                d.mkdir()
                (d / "内容.md").write_text(f"# {name}\n\n正文", encoding="utf-8")

            registry = Path(tmp) / "TOPICS.md"
            registry.write_text(
                "| 日期 | 标题 | 一句话判断 | 支柱 | 层级 | 状态 | 目录 | 平台链接 |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| 2026-11-12 | 已删旧文 | 判断A | 支柱 | 文章 | 公众号文章已删除 | 2026-11-12 | |\n"
                "| 2026-11-26 | 已并短稿 | 判断B | 支柱 | 短稿 | 已合并 | 2026-11-26 | |\n"
                "| 2026-12-26 | 子目录图文 | 判断C | 支柱 | 图文 | 已发布 | 2026-12-26_topic/共用图文 | |\n",
                encoding="utf-8",
            )
            sequence = Path(tmp) / "SEQ.md"
            sequence.write_text(
                "| 序号 | 层级 | 支柱 | 选题 | 状态 | 日期 | 平台 | 链接 | 备注 |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| 1 | 短稿 | 支柱 | 待补 | 待补 | | | | |\n",
                encoding="utf-8",
            )
            self.assertEqual(ip_sequence_status.verify(root, registry, sequence), 0)

            # 新增未登记目录与活跃缺目录时应精准报出不一致
            unreg = root / "2026-12-27"
            unreg.mkdir()
            (unreg / "内容.md").write_text("# 未登记\n\n正文", encoding="utf-8")
            registry.write_text(
                registry.read_text(encoding="utf-8")
                + "| 2026-12-28 | 缺目录活跃行 | 判断D | 支柱 | 短稿 | 已写 | 2026-12-28 | |\n",
                encoding="utf-8",
            )
            self.assertEqual(ip_sequence_status.verify(root, registry, sequence), 1)


if __name__ == "__main__":
    unittest.main()
