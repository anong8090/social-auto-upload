# -*- coding: utf-8 -*-
"""通用宣发待发包锚点剥离、16:9 真实比例校验与 --record-published 一键回填回归测试。"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
if str(OMNIPOST_DIR) not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR))
if str(OMNIPOST_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR / "scripts"))

from myUtils import episode_complete, publish_record  # noqa: E402
from scripts import compliance_check as cc  # noqa: E402
from scripts import episode_assets, publish_episode as pe  # noqa: E402


def _init_db(db_path: Path) -> None:
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE user_info (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type INTEGER, filePath TEXT, userName TEXT, status INTEGER DEFAULT 1
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE publish_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform_type INTEGER, platform_name TEXT, account_name TEXT,
                content_type TEXT, title TEXT, content TEXT, tags TEXT, files TEXT,
                status TEXT, error_msg TEXT, created_at DATETIME, published_at DATETIME,
                tieba_fid TEXT, tieba_kw TEXT, product_id INTEGER,
                published_url TEXT, platform_item_id TEXT, episode TEXT,
                topic TEXT, screenshot_dir TEXT, content_line TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE publish_drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT, platform_type INTEGER, platform_name TEXT, content_type TEXT,
                body TEXT, tags TEXT, files_json TEXT, account_ids_json TEXT,
                ai_generated INTEGER DEFAULT 0, dry_run INTEGER DEFAULT 0,
                created_at DATETIME, updated_at DATETIME, status TEXT,
                completion_note TEXT, synced_platforms TEXT, content_line TEXT
            )
            """
        )
    publish_record.ensure_publish_history_schema(db_path)


class EpisodeCompleteAndImageGateTests(unittest.TestCase):
    def test_export_manual_package_strips_markers_and_writes_anchor_hints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cover = root / "01_16x9_封面.png"
            inl1 = root / "02_16x9_内文1.png"
            inl2 = root / "03_16x9_内文2.png"
            for p in (cover, inl1, inl2):
                Image.new("RGB", (1920, 1080), "navy").save(p)

            body = "第一段讲现场看图版本混乱的根因。\n\n[[插图1]]\n\n第二段讲权限与批注闭环。\n\n[[插图2]]\n\n第三段给建议。"
            out_dir = pe.export_manual_package(
                root, "51", "图纸闭环", "知乎", "图纸为什么总拿错旧版", body,
                str(cover), [str(inl1), str(inl2)], platform_type=9,
            )
            exported_body = (out_dir / "正文.md").read_text(encoding="utf-8")
            guide = (out_dir / "发布说明.md").read_text(encoding="utf-8")

            self.assertNotIn("[[插图", exported_body)
            self.assertIn("第一段讲现场看图版本混乱的根因。", exported_body)
            self.assertIn("版本混乱的根因。", guide)
            self.assertIn("--record-published --platforms 9", guide)

            # 今日头条 (type=7) 只允许导出 1 张内文图
            toutiao_dir = pe.export_manual_package(
                root, "51", "图纸闭环", "今日头条", "图纸为什么总拿错旧版", body,
                str(cover), [str(inl1), str(inl2)], platform_type=7,
            )
            self.assertTrue((toutiao_dir / "02_内文图1.png").is_file())
            self.assertFalse((toutiao_dir / "03_内文图2.png").exists())
            self.assertIn("仅支持 1 张内文图", (toutiao_dir / "发布说明.md").read_text(encoding="utf-8"))

            # 短图文平台 (type=11 微博) 导出 3 张附图与附图说明
            weibo_dir = pe.export_manual_package(
                root, "51", "图纸闭环", "微博", "图纸为什么总拿错旧版", "短图文正文",
                str(cover), [str(inl1), str(inl2)], platform_type=11,
            )
            self.assertTrue((weibo_dir / "03_附图3.png").is_file())
            self.assertIn("短图文附图", (weibo_dir / "发布说明.md").read_text(encoding="utf-8"))

    def test_load_assets_and_compliance_only_require_3_landscape_and_reject_portrait_or_zero_short_images(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ep_dir = root / "文案合集" / "51_测试主题"
            img_dir = root / "图片素材" / "51_测试主题"
            ep_dir.mkdir(parents=True)
            img_dir.mkdir(parents=True)

            long_text = "# 现场单据核验为什么不能靠人工抽查\n\n" + ("把单据字段与合同清单自动交叉核对，异常当场标红拦截。" * 35)
            short_text = "# 现场单据核验避坑\n\n" + ("把单据字段与合同清单自动交叉核对，异常当场标红拦截。" * 14)
            (ep_dir / "母本B_长文.md").write_text(long_text, encoding="utf-8")
            (ep_dir / "母本A_短图文.md").write_text(short_text, encoding="utf-8")

            # 只放 1 张 3:4 竖图，不放 16:9 横图 -> 不得被误当成 cover
            portrait = img_dir / "04_3x4_竖版废图.png"
            Image.new("RGB", (1080, 1440), "blue").save(portrait)
            assets_no_16x9 = episode_assets.load_assets("51", root, None)
            self.assertEqual(assets_no_16x9["cover"], "")

            # 放 3 张 16:9 横图（无任何 3:4 图）-> 全部长短平台均应合规通过
            for name in ("01_16x9_头图.png", "02_16x9_内文1.png", "03_16x9_内文2.png"):
                Image.new("RGB", (1920, 1080), "teal").save(img_dir / name)
            assets_ok = episode_assets.load_assets("51", root, None)
            self.assertEqual(len(assets_ok["gallery"]), 3)
            res_long = cc.compliance_check(
                "现场单据核验为什么不能靠人工抽查", assets_ok["long_body"], 5,
                has_cover=bool(assets_ok["cover"]), inline_count=len(assets_ok["inline"]),
                image_paths=assets_ok["gallery"],
            )
            self.assertTrue(res_long["passed"], res_long["problems"])

            # 微博/贴吧 0 张图必须拦截
            res_weibo_zero = cc.compliance_check(
                "现场单据核验避坑", assets_ok["short_body"], 11, has_cover=False, inline_count=0,
            )
            self.assertFalse(res_weibo_zero["passed"])
            self.assertTrue(any("至少需要 1 张 16:9 配图" in p for p in res_weibo_zero["problems"]))

            # 名字伪装成 16x9 但真实像素是 3:4 竖图 -> Pillow 像素校验必须拦截
            fake_16x9 = root / "fake_16x9.png"
            Image.new("RGB", (1080, 1440), "red").save(fake_16x9)
            res_bad_ratio = cc.compliance_check(
                "现场单据核验避坑", assets_ok["short_body"], 11,
                has_cover=True, inline_count=0, image_paths=[str(fake_16x9)],
            )
            self.assertFalse(res_bad_ratio["passed"])
            self.assertTrue(any("非 16:9 横图" in p for p in res_bad_ratio["problems"]))

            # Pillow 缺失时必须 fail-closed 拦截，禁止静默返回空列表放行
            with patch.dict(sys.modules, {"PIL": None, "PIL.Image": None}):
                missing_pil = cc.validate_16x9_images([str(fake_16x9)])
                self.assertTrue(missing_pil)
                self.assertIn("缺少 Pillow", missing_pil[0])

    def test_record_episode_published_updates_draft_verifies_db_and_feishu_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "database.db"
            _init_db(db)

            # 先模拟 ego 出包生成的 draft 记录
            draft_id = publish_record.create_record(
                db, platform_type=5, platform_name="百家号", account_name="百家号",
                content_type="article", title="旧标题", content="正文[[插图1]]",
                status="draft", episode="51", topic="图纸闭环", content_line="general",
            )
            publish_record.finish_record(db, draft_id, "draft", error_msg="待发包")

            # 后台编辑页、跨平台串台域名、首页与贴吧吧列表页必须全部硬拦截
            for bad_ptype, bad_url in (
                (5, "https://baijiahao.baidu.com/builder/rc/edit?type=news"),
                (5, "https://zhuanlan.zhihu.com/p/2119358319668340016"),
                (9, "https://www.zhihu.com/creator/manage/creation/all"),
                (10, "https://tieba.baidu.com/f?kw=建筑"),
                (11, "https://weibo.com/"),
                (13, "https://mp.163.com/subscribe_v4/index.html"),
                (14, "https://mp.dayu.com/dashboard/article/list"),
                (15, "https://weibo.com/2024985555/RpXE6Fhka"),
            ):
                with self.assertRaises(ValueError, msg=f"漏拦了非法或串台 URL: {bad_ptype} {bad_url}"):
                    episode_complete.validate_public_episode_url(bad_ptype, bad_url)

            # 大鱼号真实 UC 公开页域名 mparticle.uc.cn 必须放行
            uc_url = "https://mparticle.uc.cn/article.html?uc_param_str=frdnsnpfvecpntnwprdssskt&wm_aid=abc123"
            self.assertEqual(episode_complete.validate_public_episode_url(14, uc_url), uc_url)

            # J 列备注含 URL 必须硬拦截
            with self.assertRaises(ValueError):
                episode_complete.write_and_verify_feishu_ledger(
                    ledger_date="2026-12-26", episode="51", topic="图纸闭环",
                    platform_label="百家号", url="https://baijiahao.baidu.com/s?id=123",
                    ledger_note="顺手贴个 https://bad.url",
                )

            # 模拟 lark-cli 状态机（覆盖 I 列含公式保护、--include value,formula 参数校验）
            sheet_cells = [{"value": "2026-12-26"}, {"value": "周六"}, {"value": "河狸云：图纸闭环（第51期）"},
                           {"value": "百家号：已存草稿"}, {}, {}, {}, {},
                           {"value": "1", "formula": "=COUNTA(D51:H51)"}, {}]
            col_idx = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "F": 5, "G": 6, "H": 7, "I": 8, "J": 9}
            seen_writes: list[dict] = []

            def fake_lark(_bin: str, args: list[str]) -> dict:
                sub = args[1]
                if sub == "+cells-search":
                    return {"ok": True, "data": {"matches": [{"address": "A51"}]}}
                if sub == "+cells-get":
                    self.assertIn("--include", args)
                    self.assertEqual(args[args.index("--include") + 1], "value,formula")
                    return {"ok": True, "data": {"ranges": [{"cells": [sheet_cells]}]}}
                if sub == "+cells-set":
                    writes = json.loads(args[args.index("--writes") + 1])
                    seen_writes.extend(writes)
                    for w in writes:
                        col_letter = w["range"][0]
                        sheet_cells[col_idx[col_letter]] = dict(w["cells"][0][0])
                    return {"ok": True, "data": {}}
                if sub == "+csv-get":
                    rng = args[args.index("--range") + 1]
                    if rng == "A1:K1":
                        return {"ok": True, "data": {"annotated_csv": "[row=1] 日期,星期,今日主题,平台 1,平台 2,平台 3,平台 4,平台 5,完成数,备注,"}}
                    vals = []
                    for c in sheet_cells:
                        v = str(c.get("value") or "")
                        vals.append(f'"{v}"' if ("\n" in v or "," in v) else v)
                    return {"ok": True, "data": {"annotated_csv": "[row=51] " + ",".join(vals) + ","}}
                raise AssertionError(f"unexpected {args}")

            done = episode_complete.record_episode_published(
                db_path=db, episode="51", ptype=5,
                url="https://baijiahao.baidu.com/s?id=998877",
                title="图纸为什么总拿错旧版", body="第一段\n\n[[插图1]]\n\n第二段",
                topic="图纸闭环", files=["a.png"],
                ledger_date="2026-12-26", ledger_note="第51期：百家号已转公开",
                ledger_writer=lambda **kw: episode_complete.write_and_verify_feishu_ledger(
                    **kw, ledger_cfg={"spreadsheet_token": "tok", "sheet_id": "sh"}, runner=fake_lark
                ),
            )
            self.assertEqual(done["history_id"], draft_id, "应原位升级既有 draft 记录，不留孤儿草稿")
            self.assertEqual(done["ledger"]["slot"], "D51")
            self.assertEqual(done["ledger"]["url_slot_count"], 1)
            self.assertFalse(any(w["range"].startswith("I") for w in seen_writes), "I 列已有公式时严禁覆写")
            first_pub_at = done["published_at"]

            # 不同 URL 未加 --force 覆盖已发布记录必须拦截；相同 URL 幂等重跑保持原 published_at 不变
            with self.assertRaises(ValueError):
                episode_complete.record_episode_published(
                    db_path=db, episode="51", ptype=5,
                    url="https://baijiahao.baidu.com/s?id=112233",
                    title="图纸为什么总拿错旧版", body="正文", topic="图纸闭环", files=["a.png"],
                    skip_ledger=True,
                )
            rerun = episode_complete.record_episode_published(
                db_path=db, episode="51", ptype=5,
                url="https://baijiahao.baidu.com/s?id=998877",
                title="图纸为什么总拿错旧版", body="正文", topic="图纸闭环", files=["a.png"],
                skip_ledger=True,
            )
            self.assertEqual(rerun["published_at"], first_pub_at)

            # 飞书台账写入失败时，本地库不得残留未同步的新已发记录（防双端分裂）
            with self.assertRaises(RuntimeError):
                episode_complete.record_episode_published(
                    db_path=db, episode="51", ptype=9,
                    url="https://zhuanlan.zhihu.com/p/2119358319668340016",
                    title="知乎标题", body="正文", topic="图纸闭环", files=["a.png"],
                    ledger_date="2026-12-26",
                    ledger_writer=lambda **_kw: (_ for _ in ()).throw(RuntimeError("feishu 500")),
                )
            self.assertIsNone(publish_record.find_published_record(db, "51", 9))

            with sqlite3.connect(str(db)) as conn:
                row = conn.execute(
                    "SELECT status, published_url, published_at, content, error_msg FROM publish_history WHERE id = ?",
                    (draft_id,),
                ).fetchone()
            self.assertEqual(row[0], "published")
            self.assertEqual(row[1], "https://baijiahao.baidu.com/s?id=998877")
            self.assertTrue(bool(row[2]))
            self.assertNotIn("[[插图", row[3])
            self.assertIsNone(row[4])

    def test_feishu_new_row_with_40_trailing_empty_formula_rows_and_tieba_slot_upgrade(self) -> None:
        # 模拟 current_region 延伸到 A1:J95（底部 45 行空公式），真实最后数据行在 A50 -> 必须落第 51 行而非第 2 行
        rows_store: dict[int, list[dict]] = {
            2: [{"value": "2026-11-01"}, {"value": "周日"}, {"value": "首日历史严禁覆盖"}, {"value": "知乎\nhttps://zhuanlan.zhihu.com/p/1"}, {}, {}, {}, {}, {"formula": "=COUNTA(D2:H2)"}, {}],
            51: [{}, {}, {}, {}, {}, {}, {}, {}, {"formula": "=COUNTA(D51:H51)"}, {}],
        }
        col_idx = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "F": 5, "G": 6, "H": 7, "I": 8, "J": 9}

        def fake_lark_new_row(_bin: str, args: list[str]) -> dict:
            sub = args[1]
            if sub == "+cells-search":
                return {"ok": True, "data": {"matches": []}}
            if sub == "+csv-get":
                rng = args[args.index("--range") + 1]
                if rng == "A1:A2":
                    return {"ok": True, "data": {"current_region": "A1:J95", "annotated_csv": "[row=1] 日期\n[row=2] 2026-11-01"}}
                if rng.startswith("A2:A"):
                    lines = ["[row=2] 2026-11-01", "[row=50] 2026-12-25"] + [f"[row={r}] " for r in range(51, 96)]
                    return {"ok": True, "data": {"annotated_csv": "\n".join(lines)}}
                if rng == "A1:K1":
                    return {"ok": True, "data": {"annotated_csv": "[row=1] 日期,星期,今日主题,平台 1,平台 2,平台 3,平台 4,平台 5,完成数,备注,"}}
                row_n = int(re.search(r"A(\d+):", rng).group(1))
                cells = rows_store[row_n]
                vals = [f'"{v}"' if ("\n" in (v := str(c.get("value") or "")) or "," in v) else v for c in cells]
                return {"ok": True, "data": {"annotated_csv": f"[row={row_n}] " + ",".join(vals) + ","}}
            if sub == "+cells-get":
                rng = args[args.index("--range") + 1]
                row_n = int(re.search(r"A(\d+):", rng).group(1))
                return {"ok": True, "data": {"ranges": [{"cells": [rows_store[row_n]]}]}}
            if sub == "+cells-set":
                for w in json.loads(args[args.index("--writes") + 1]):
                    m = re.match(r"^([A-J])(\d+)$", w["range"])
                    rows_store[int(m.group(2))][col_idx[m.group(1)]] = dict(w["cells"][0][0])
                return {"ok": True, "data": {}}
            raise AssertionError(f"unexpected {args}")

        res = episode_complete.write_and_verify_feishu_ledger(
            ledger_date="2026-12-26", episode="51", topic="图纸闭环",
            platform_label="百度贴吧·建筑", url="https://tieba.baidu.com/p/11339999999",
            ledger_cfg={"spreadsheet_token": "tok", "sheet_id": "sh"},
            runner=fake_lark_new_row,
        )
        self.assertEqual(res["row_number"], 51)
        self.assertEqual(rows_store[2][2]["value"], "首日历史严禁覆盖")

        # 5 个槽位全是草稿且 H 列为「百度贴吧：已存草稿」时，应精准原地升级 H 列而不误覆盖 D 列百家号草稿
        rows_store[51] = [
            {"value": "2026-12-26"}, {"value": "周六"}, {"value": "河狸云：图纸闭环（第51期）"},
            {"value": "百家号：已存草稿"}, {"value": "搜狐号：已存草稿"},
            {"value": "大鱼号：已存草稿"}, {"value": "企鹅号：已存草稿"},
            {"value": "百度贴吧：已存草稿"}, {"formula": "=COUNTA(D51:H51)"}, {},
        ]
        def fake_lark_existing(_bin: str, args: list[str]) -> dict:
            if args[1] == "+cells-search":
                return {"ok": True, "data": {"matches": [{"address": "A51"}]}}
            return fake_lark_new_row(_bin, args)

        res2 = episode_complete.write_and_verify_feishu_ledger(
            ledger_date="2026-12-26", episode="51", topic="图纸闭环",
            platform_label="百度贴吧·建筑", url="https://tieba.baidu.com/p/11339999999",
            ledger_cfg={"spreadsheet_token": "tok", "sheet_id": "sh"},
            runner=fake_lark_existing,
        )
        self.assertEqual(res2["slot"], "H51")
        self.assertEqual(rows_store[51][3]["value"], "百家号：已存草稿")


if __name__ == "__main__":
    unittest.main()
