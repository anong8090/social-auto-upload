# -*- coding: utf-8 -*-
"""每日双线发稿对账与账号容量预检回归测试（标准 unittest，零第三方依赖）。

使用真实临时 SQLite 库、真实 Markdown 选题表与声明式配置，仅在外部飞书 CLI / Webhook 边界注入替身。
运行：
  omnipost/.venv/bin/python -m unittest omnipost/tests/test_daily_reconcile_preflight.py -v
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
if str(OMNIPOST_DIR) not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR))
if str(OMNIPOST_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR / "scripts"))

from myUtils import content_lines, publish_record  # noqa: E402
from scripts import publish_episode  # noqa: E402
import run_daily_preflight as daily  # noqa: E402


def _init_db(db_path: Path) -> None:
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE user_info (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type INTEGER NOT NULL,
                filePath TEXT NOT NULL,
                userName TEXT NOT NULL,
                status INTEGER DEFAULT 1
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE publish_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform_type INTEGER NOT NULL,
                platform_name TEXT NOT NULL,
                account_name TEXT NOT NULL,
                content_type TEXT NOT NULL,
                title TEXT,
                content TEXT,
                tags TEXT,
                files TEXT,
                status TEXT,
                error_msg TEXT,
                created_at DATETIME,
                published_at DATETIME,
                tieba_fid TEXT,
                tieba_kw TEXT,
                product_id INTEGER,
                published_url TEXT,
                platform_item_id TEXT,
                episode TEXT,
                topic TEXT,
                screenshot_dir TEXT,
                content_line TEXT
            )
            """
        )
    publish_record.ensure_publish_history_schema(db_path)


def _bind_account(
    db_path: Path, cookies_dir: Path, ptype: int, name: str,
    *, payload: str | None = None, status: int = 1,
) -> Path:
    cookies_dir.mkdir(parents=True, exist_ok=True)
    cfile = cookies_dir / f"acc_{ptype}.json"
    if payload is not None:
        cfile.write_text(payload, encoding="utf-8")
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            "INSERT INTO user_info (type, filePath, userName, status) VALUES (?, ?, ?, ?)",
            (ptype, cfile.name, name, status),
        )
    return cfile


def _insert_history(
    db_path: Path, *, ptype: int, pname: str, status: str, created_at: str,
    published_at: str | None = None, url: str | None = None, episode: str = "50",
    line: str = "general", tieba_kw: str | None = None, title: str = "测试稿件",
) -> None:
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            INSERT INTO publish_history
            (platform_type, platform_name, account_name, content_type, title,
             status, created_at, published_at, published_url, episode, tieba_kw, content_line)
            VALUES (?, ?, '测试号', 'article', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (ptype, pname, title, status, created_at, published_at, url, episode, tieba_kw, line),
        )


class DailyReconcilePreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        content_lines._load.cache_clear()

    def tearDown(self) -> None:
        content_lines._load.cache_clear()

    def test_declarative_config_matches_publish_episode_and_returns_exit_2_on_invalid(self) -> None:
        cfg = content_lines.daily_reconcile_config("general")
        self.assertEqual(tuple(cfg["candidate_platforms"]), publish_episode.AUTO_PUBLISHABLE_PLATFORMS)
        self.assertEqual(int(cfg["tieba_platform"]), publish_episode.TIEBA_PLATFORM)

        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "bad_lines.json"
            raw = json.loads(content_lines.CONFIG_PATH.read_text(encoding="utf-8"))
            raw["lines"]["general"]["daily_reconcile"]["candidate_platforms"] = ["5"]
            bad_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            with patch.object(content_lines, "CONFIG_PATH", bad_path):
                content_lines._load.cache_clear()
                self.assertEqual(daily.main(["--dry-run"]), 2)
                self.assertEqual(daily.main(["--config-check"]), 2)
            content_lines._load.cache_clear()

        # --reconcile-date 不带 --dry-run 必须硬拦截返回 2，禁止污染当日主状态
        self.assertEqual(daily.main(["--reconcile-date", "2026-12-20"]), 2)

    def test_unbound_optional_platform_does_not_alert_when_capacity_sufficient(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db = tmp_path / "database.db"
            cookies_dir = tmp_path / "cookiesFile"
            _init_db(db)
            valid_cookie = json.dumps({"cookies": [{"name": "sid", "value": "ok"}], "origins": []})

            for ptype, name in [(5, "百家号"), (7, "头条"), (9, "知乎"), (11, "微博"), (10, "贴吧"), (12, "公众号")]:
                _bind_account(db, cookies_dir, ptype, name, payload=valid_cookie)

            outcome = daily.check_bound_accounts_and_capacity(db, tmp_path)
            self.assertTrue(all(r["ok"] for r in outcome["results"]))
            self.assertEqual(outcome["capacity_issues"], [])
            self.assertNotIn(13, {r["platform_type"] for r in outcome["results"]})

    def test_broken_bound_cookie_and_capacity_shortfall_are_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db = tmp_path / "database.db"
            cookies_dir = tmp_path / "cookiesFile"
            _init_db(db)
            valid_cookie = json.dumps({"cookies": [{"name": "sid", "value": "ok"}]})

            _bind_account(db, cookies_dir, 5, "百家号", payload=valid_cookie)
            _bind_account(db, cookies_dir, 9, "知乎", payload=valid_cookie)
            _bind_account(db, cookies_dir, 11, "微博", payload='{"cookies": [], "origins": []}')

            outcome = daily.check_bound_accounts_and_capacity(db, tmp_path)
            failed = [r for r in outcome["results"] if not r["ok"]]
            self.assertEqual(len(failed), 1)
            self.assertEqual(failed[0]["platform_type"], 11)
            self.assertTrue(any("不足每日配额 4 个" in msg for msg in outcome["capacity_issues"]))
            self.assertTrue(any("百度贴吧" in msg for msg in outcome["capacity_issues"]))

    def test_parse_feishu_ledger_handles_multiline_cells_and_flags_bad_notes_or_inflated_count(self) -> None:
        csv_text = (
            "[row=1] 日期,星期,今日主题,平台 1,平台 2,平台 3,平台 4,平台 5,完成数,备注（卡在哪/明天补什么）,\n"
            '[row=50] 2026-12-25,周五,河狸云：第50期,"微博\nhttps://weibo.com/1/a",'
            '"百度贴吧·建筑\nhttps://tieba.baidu.com/p/1","百度贴吧·市政工程\nhttps://tieba.baidu.com/p/2",'
            '"百家号\nhttp://baijiahao.baidu.com/s?id=1",大鱼号：已存草稿,5,补写 https://bad.link/in-note,\n'
        )
        parsed = daily.parse_feishu_ledger_csv(csv_text, "2026-12-25")
        self.assertTrue(parsed["ok"] and parsed["found"])
        self.assertEqual(parsed["url_slot_count"], 4)
        self.assertEqual(parsed["draft_slot_count"], 1)
        self.assertEqual(parsed["completed_count"], 5)
        self.assertTrue(parsed["note_has_url"])

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "database.db"
            _init_db(db)
            for idx, ptype in enumerate((5, 9, 11, 14, 10), 1):
                _insert_history(
                    db, ptype=ptype, pname=f"平台{ptype}", status="published",
                    created_at="2026-12-25 09:00:00", published_at="2026-12-25 09:10:00",
                    url=f"https://ok.com/{idx}", tieba_kw="建筑" if ptype == 10 else None,
                )
            res = daily.reconcile_general_line(db, "2026-12-25", ledger_reader=lambda d, c: {**parsed, "url": "u"})
            self.assertTrue(any("备注列违规含链接" in i for i in res["issues"]))
            self.assertTrue(any("完成数虚高" in i for i in res["issues"]))

    def test_next_day_draft_completion_resolves_original_episode_without_polluting_next_day(self) -> None:
        """周五卡 2 篇草稿、周六早上按预警补发转 published：周五应消账达标，周六休更不应误报、下个工作日也不应混计。"""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "database.db"
            _init_db(db)
            # 周五（2026-12-25，第50期）立项 5 篇，其中 2 篇在周六（2026-12-26）才完成转 published
            for ptype, pub_at in [
                (11, "2026-12-25 09:40:00"),
                (10, "2026-12-25 09:42:00"),
                (9, "2026-12-25 09:45:00"),
                (5, "2026-12-26 10:15:00"),
                (14, "2026-12-26 10:20:00"),
            ]:
                _insert_history(
                    db, ptype=ptype, pname=f"平台{ptype}", status="published",
                    created_at="2026-12-25 09:30:00", published_at=pub_at,
                    url=f"https://ok.com/{ptype}", episode="50",
                    tieba_kw="建筑" if ptype == 10 else None,
                )

            friday_ledger = lambda d, c: {
                "ok": True, "found": d == "2026-12-25", "duplicate_rows": False,
                "url_slot_count": 5 if d == "2026-12-25" else 0,
                "completed_count": 5 if d == "2026-12-25" else 0,
                "note_has_url": False, "url": "u",
            }
            fri = daily.reconcile_general_line(db, "2026-12-25", ledger_reader=friday_ledger)
            self.assertEqual(fri["published_count"], 5)
            self.assertTrue(fri["quota_met"])
            self.assertEqual(fri["issues"], [])

            sat = daily.reconcile_general_line(db, "2026-12-26", ledger_reader=friday_ledger)
            self.assertTrue(sat["rest_day"])
            self.assertEqual(sat["published_count"], 0)
            self.assertEqual(sat["issues"], [])

    def test_personal_line_handles_subdir_registration_and_no_cross_date_double_count(self) -> None:
        """子目录登记（2026-12-26_xxx/共用图文）不误报漏登记；12-24 立项、12-25 首发不重复算进 12-24。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db = tmp_path / "database.db"
            _init_db(db)

            ip_root = tmp_path / "河狸云_通用宣发物料包" / "AI能力分享内容线"
            sub_registered = ip_root / "2026-12-26_多模型实战"
            sub_registered.mkdir(parents=True)
            (sub_registered / "内容.md").write_text("# 多模型实战\n正文", encoding="utf-8")

            unregistered = ip_root / "2026-12-27_未登记测试稿"
            unregistered.mkdir(parents=True)
            (unregistered / "内容.md").write_text("# 未登记标题\n正文", encoding="utf-8")

            docs_dir = tmp_path / "docs" / "personal-ip"
            docs_dir.mkdir(parents=True)
            topics = docs_dir / "PERSONAL_IP_TOPICS.md"
            topics.write_text(
                "| 日期 | 标题 | 一句话判断 | 支柱 | 层级 | 状态 | 目录 | 平台链接 |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| 2026-12-24 | 跨日才发串推 | 判断A | FDE | 长文 | X串推已发布（2026-12-25 07:11） | 长文-跨日 | x |\n"
                "| 2026-12-25 | 储备审批草稿 | 判断B | FDE | 长文 | 公众号草稿未发布 | 长文-审批 | 草稿 |\n"
                "| 2026-12-26 | 多模型实战 | 判断C | AI | 图文 | 小红书已发布 | 2026-12-26_多模型实战/共用图文 | 2026-12-26 08:36 首发，2026-12-27 09:00 原位更新 |\n",
                encoding="utf-8",
            )

            # 12-24 立项但 12-25 才首发 -> 12-24 当日应为 0 已发，12-25 为 1 已发
            r24 = daily.reconcile_personal_line(db, tmp_path, "2026-12-24")
            self.assertEqual(r24["published_count"], 0)

            r25 = daily.reconcile_personal_line(db, tmp_path, "2026-12-25")
            self.assertEqual(r25["published_count"], 1)
            self.assertEqual(r25["issues"], [])

            # 12-26 子目录登记正常识别，零误报
            r26 = daily.reconcile_personal_line(db, tmp_path, "2026-12-26")
            self.assertEqual(r26["published_count"], 1)
            self.assertEqual(r26["unregistered_dirs"], [])
            self.assertEqual(r26["issues"], [])

            # 12-27 原位更新不冒充新发 + 未登记目录被抓出
            r27 = daily.reconcile_personal_line(db, tmp_path, "2026-12-27")
            self.assertEqual(r27["published_count"], 0)
            self.assertEqual(r27["unregistered_dirs"], ["2026-12-27_未登记测试稿"])

    def test_run_once_preserves_prior_succeeded_result_on_transient_failure_and_resolves_same_day_alert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            logs_dir = tmp_path / "logs"
            state_dir = logs_dir / ".state"
            sent_messages: list[str] = []

            green_acc = {
                "results": [{"platform_type": 5, "platform_name": "百家号", "ok": True, "reason": "ok", "account": "a"}],
                "available_random_platforms": [5, 7, 9, 11],
                "required_random_platforms": 4, "tieba_ready": True, "capacity_issues": [],
            }
            bad_gen = {"published_count": 4, "daily_target": 5, "rest_day": False, "stuck_drafts": ["百家号(draft)"], "ledger": {"ok": True, "found": True}, "issues": ["通用宣发未满配额：4/5"], "brief": "⚠️ 公开 4/5"}
            green_gen = {**bad_gen, "published_count": 5, "stuck_drafts": [], "issues": [], "brief": "✅ 公开 5/5"}
            green_ip = {"published_count": 1, "daily_target": 1, "draft_titles": [], "issues": [], "brief": "✅ 已发布 1 项"}

            args = argparse.Namespace(quiet=True, send_summary=False)
            now = datetime(2026, 12, 26, 8, 30, 5)

            with patch.object(daily, "LOGS_DIR", logs_dir), patch.object(
                daily, "STATE_DIR", state_dir
            ), patch.object(
                daily, "RUN_LOG_PATH", logs_dir / "runs.jsonl"
            ), patch.object(
                daily, "_load_config", return_value=("https://open.feishu.cn/open-apis/bot/v2/hook/tok", None)
            ), patch.object(
                daily, "_always_send_summary", return_value=False
            ), patch.object(
                daily, "_run_effect_stats", return_value={"ok": True, "platforms": [9, 11, 12], "exit_code": 0, "error": None}
            ), patch.object(
                daily.preflight_notify, "send_lark", side_effect=lambda w, s, t: sent_messages.append(t)
            ):
                # 1) 首次发现缺口 -> 发飞书告警 1 次
                with patch.object(daily, "_execute_checks_with_timeout", return_value=(green_acc, bad_gen, green_ip)):
                    self.assertEqual(daily._run_once(args, "t1", "2026-12-26 08:30", now, "2026-12-25"), 1)
                    self.assertEqual(len(sent_messages), 1)

                # 2) 修复后同日重跑全绿 -> 静默不发飞书，且解除先前告警去重标记
                with patch.object(daily, "_execute_checks_with_timeout", return_value=(green_acc, green_gen, green_ip)):
                    self.assertEqual(daily._run_once(args, "t2", "2026-12-26 08:30", now, "2026-12-25"), 0)
                    self.assertEqual(len(sent_messages), 1)

                # 3) 若后续重跑发生运行期异常，不得冲掉已成功的 2026-12-26.json（失败写 failed-*.json）
                with patch.object(daily, "_execute_checks_with_timeout", side_effect=RuntimeError("db locked")):
                    self.assertEqual(daily._run_once(args, "t3", "2026-12-26 08:30", now, "2026-12-25"), 3)
                    preserved = json.loads((logs_dir / "2026-12-26.json").read_text(encoding="utf-8"))
                    self.assertEqual(preserved["state"], "success")
                    self.assertTrue((state_dir / "failed-t3.json").is_file())


if __name__ == "__main__":
    unittest.main()
