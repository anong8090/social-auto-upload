# -*- coding: utf-8 -*-
"""发布台账（ledger）与 Schema 收口回归测试。"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

OMNIPOST_DIR = Path(__file__).resolve().parents[1]
if str(OMNIPOST_DIR) not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR))

from myUtils import episode_complete, ledger, preflight, publish_record  # noqa: E402
from scripts import publish_ai_share  # noqa: E402


def _init_db(tmp_path: Path) -> Path:
    db = tmp_path / "test_ledger.db"
    with sqlite3.connect(str(db)) as conn:
        conn.execute(
            """CREATE TABLE publish_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform_type INTEGER NOT NULL,
                platform_name TEXT NOT NULL,
                account_name TEXT NOT NULL,
                content_type TEXT NOT NULL,
                title TEXT,
                content TEXT,
                tags TEXT,
                files TEXT,
                status TEXT DEFAULT 'pending',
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
            )"""
        )
        conn.execute(
            """CREATE TABLE publish_drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT,
                platform_type INTEGER,
                platform_name TEXT,
                content_type TEXT,
                body TEXT,
                tags TEXT,
                files_json TEXT,
                account_ids_json TEXT,
                ai_generated INTEGER DEFAULT 0,
                dry_run INTEGER DEFAULT 0,
                created_at DATETIME,
                updated_at DATETIME
            )"""
        )
        conn.execute(
            """CREATE TABLE user_info (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type INTEGER NOT NULL,
                filePath TEXT NOT NULL,
                userName TEXT NOT NULL,
                status INTEGER DEFAULT 0
            )"""
        )
        conn.execute(
            "INSERT INTO user_info (type, filePath, userName, status) VALUES (5, 'bjh.json', '测试百家号', 1)"
        )
        # 含 ISO 'T' 时间与历史 yishu / zhishu / NULL 记录
        conn.execute(
            """INSERT INTO publish_history
               (platform_type, platform_name, account_name, content_type, title, status,
                content_line, created_at, published_at, published_url)
               VALUES (5, '百家号', 'a', 'article', '意枢历史', 'published',
                       'yishu', '2026-12-10T09:00:00', '2026-12-10T09:05:00', 'https://baijiahao.baidu.com/s?id=1')"""
        )
        conn.execute(
            """INSERT INTO publish_history
               (platform_type, platform_name, account_name, content_type, title, status,
                content_line, created_at, published_at)
               VALUES (9, '知乎', 'a', 'article', '知枢历史', 'under_review',
                       'zhishu', '2026-12-11 09:00:00', '2026-12-11 09:05:00')"""
        )
        conn.commit()
    return db


def test_x_platform_registered_and_isolated():
    assert preflight.PLATFORM_NAMES[16] == "X"
    assert 16 not in preflight.ALL_TEXT_PLATFORMS
    assert 16 not in preflight.DEFAULT_POOL
    assert 16 not in preflight.COVER_REQUIRED_PLATFORMS


def test_under_review_status_and_timestamp_norm(tmp_path: Path):
    db = _init_db(tmp_path)
    assert publish_record.normalize_status("under_review") == "under_review"
    changes = publish_record.ensure_publish_history_schema(db)
    assert any("TIME_NORM" in c for c in changes)
    with sqlite3.connect(str(db)) as conn:
        status, pub_at = conn.execute(
            "SELECT status, published_at FROM publish_history WHERE title='知枢历史'"
        ).fetchone()
        assert status == "under_review"
        ts_yishu = conn.execute(
            "SELECT published_at FROM publish_history WHERE title='意枢历史'"
        ).fetchone()[0]
        assert "T" not in ts_yishu
        assert pub_at == "2026-12-11 09:05:00"


def test_upsert_draft_idempotent_multi_form(tmp_path: Path):
    db = _init_db(tmp_path)
    r1 = ledger.upsert_draft(
        db,
        draft_key="personal:topicA:12:longform",
        platform_type=12,
        title="旧标题",
        content_line="personal",
        external_ref="appmsgid=1001",
    )
    r2 = ledger.upsert_draft(
        db,
        draft_key="personal:topicA:12:longform",
        platform_type=12,
        title="新标题V2",
        content_line="personal",
        planned_at="2026-12-30 20:00",
    )
    # 同题贴图用不同 draft_key，必须独立共存
    r3 = ledger.upsert_draft(
        db,
        draft_key="personal:topicA:12:tietu",
        platform_type=12,
        title="新标题V2-贴图",
        content_line="personal",
        external_ref="appmsgid=1002",
    )
    assert r1["action"] == "inserted"
    assert r2["action"] == "updated"
    assert r2["id"] == r1["id"]
    assert r2["external_ref"] == "appmsgid=1001"
    assert r2["planned_at"] == "2026-12-30 20:00"
    assert r3["id"] != r1["id"]

    with sqlite3.connect(str(db)) as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM publish_drafts").fetchone()[0]
    assert cnt == 2


def test_set_draft_plan_validation(tmp_path: Path):
    db = _init_db(tmp_path)
    row = ledger.upsert_draft(
        db,
        draft_key="personal:x:16:thread",
        platform_type=16,
        title="X 串推",
        content_line="personal",
    )
    with pytest.raises(ValueError):
        ledger.set_draft_plan(db, draft_id=row["id"], planned_at="2026/12/30 99:99")
    with pytest.raises(LookupError):
        ledger.set_draft_plan(db, draft_id=99999, planned_at="2026-12-30 20:00")

    updated = ledger.set_draft_plan(
        db, draft_id=row["id"], planned_at="2026-12-30 20:00", status="scheduled"
    )
    assert updated["status"] == "scheduled"
    assert updated["planned_at"] == "2026-12-30 20:00"


def test_record_personal_published_idempotent_and_closes_draft(tmp_path: Path):
    db = _init_db(tmp_path)
    d = ledger.upsert_draft(
        db,
        draft_key="personal:t1:1:note",
        platform_type=1,
        title="8层AI闭环",
        content_line="personal",
    )
    p1 = ledger.record_personal_published(
        db,
        platform_type=1,
        title="8层AI闭环",
        published_at="2026-12-28 07:30:00",
        status="under_review",
        draft_key="personal:t1:1:note",
        external_ref="noteId=abc",
    )
    p2 = ledger.record_personal_published(
        db,
        platform_type=1,
        title="8层AI闭环",
        published_at="2026-12-28 07:30:00",
        published_url="https://www.xiaohongshu.com/explore/abc",
        status="published",
        draft_key="personal:t1:1:note",
    )
    assert p1["action"] == "inserted"
    assert p1["draft_closed_id"] == d["id"]
    assert p2["action"] == "updated"
    assert p2["id"] == p1["id"]
    assert p2["status"] == "published"
    assert p2["published_at"] == "2026-12-28 07:30:00"

    with sqlite3.connect(str(db)) as conn:
        d_status = conn.execute("SELECT status FROM publish_drafts WHERE id=?", (d["id"],)).fetchone()[0]
    assert d_status == "published"


def test_line_group_sql_includes_product_markers(tmp_path: Path):
    db = _init_db(tmp_path)
    ledger.record_personal_published(
        db, platform_type=16, title="个人X", published_at="2026-12-28 10:00:00"
    )
    cond, params = ledger.line_group_sql("general", "content_line")
    with sqlite3.connect(str(db)) as conn:
        titles = [r[0] for r in conn.execute(f"SELECT title FROM publish_history WHERE {cond}", params)]
    assert "意枢历史" in titles
    assert "知枢历史" in titles
    assert "个人X" not in titles


def test_ledger_overview_groups(tmp_path: Path):
    db = _init_db(tmp_path)
    ledger.upsert_draft(
        db,
        draft_key="personal:g1:12:long",
        platform_type=12,
        title="公众号待发",
        content_line="personal",
        planned_at="2026-12-30 20:00",
    )
    ledger.record_personal_published(
        db,
        platform_type=16,
        title="X已发",
        published_url="https://x.com/Mason8090/status/1",
        published_at="2026-12-26 08:18:00",
    )
    ov = ledger.get_ledger_overview(db)
    g_map = {x["platform_type"]: x for x in ov["general"]}
    p_map = {x["platform_type"]: x for x in ov["personal"]}
    assert g_map[5]["published_count"] == 1
    assert g_map[9]["under_review_count"] == 1
    assert p_map[12]["draft_count"] == 1
    assert p_map[12]["next_plan"]["planned_at"] == "2026-12-30 20:00"
    assert p_map[16]["published_count"] == 1


def test_episode_complete_under_review_skips_feishu(tmp_path: Path):
    db = _init_db(tmp_path)
    called = []

    def fake_ledger(**kwargs):
        called.append(kwargs)
        return {}

    res = episode_complete.record_episode_published(
        db_path=db,
        episode="52",
        ptype=5,
        url="",
        title="测试审核中",
        body="正文",
        topic="测试主题",
        files=[],
        under_review=True,
        ledger_writer=fake_ledger,
    )
    assert res["status"] == "under_review"
    assert called == []


def test_history_materials_excludes_personal(tmp_path: Path, monkeypatch):
    db_dir = tmp_path / "db"
    db_dir.mkdir()
    db = _init_db(db_dir)
    # 移到 publish_ai_share 预期路径 db/database.db
    target_db = db_dir / "database.db"
    db.rename(target_db)
    ledger.record_personal_published(
        target_db,
        platform_type=12,
        title="个人IP自稿不应自爆",
        content="独特个人IP内容",
        published_at="2026-12-26 10:00:00",
    )
    monkeypatch.setattr(publish_ai_share, "OMNIPOST_DIR", tmp_path)
    monkeypatch.setattr(publish_ai_share, "MAINLINE_TEXT_ROOT", tmp_path / "no_mainline")
    monkeypatch.setattr(publish_ai_share, "MATERIAL_ROOT", tmp_path / "no_ip")
    mats = publish_ai_share._history_materials(tmp_path / "cur")
    labels = [m[0] for m in mats]
    assert any("意枢历史" in x for x in labels)
    assert not any("个人IP自稿不应自爆" in x for x in labels)


def test_topic_board_derives_status_and_exposes_unlinked(tmp_path: Path):
    db = _init_db(tmp_path)
    reg = tmp_path / "TOPICS.md"
    reg.write_text(
        "\n".join(
            [
                "# 个人 IP 选题登记",
                "",
                "| 日期 | 标题 | 一句话判断 | 支柱 | 层级 | 状态 | 目录 | 平台链接 |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
                "| 2026-12-29 | 新选题A | 核心商业边界判断 | FDE | 公众号长文+小红书 | 未写 | 素材积累/复盘.md | |",
                "| 2026-12-28 | 8层闭环修订 | 压成4层补2层 | Autoloop | 共用图文 | 已存草稿 | 2026-12-28_8层/共用图文 | |",
                "| 2026-12-26 | 审批底座 | 先堵4个坑 | 本体 | 长文+串推 | 已存草稿 | 长文-审批底座 | |",
                "| 2026-11-26 | 旧合并题 | 并入长文 | Autoloop | 短稿 | 已合并 | 2026-11-26 | |",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    # 2026-12-28_8层：1 条草稿 -> 推导为 in_progress
    ledger.upsert_draft(
        db,
        draft_key="personal:2026-12-28_8层:12:tietu",
        platform_type=12,
        title="8层闭环修订",
        content_line="personal",
        status="draft",
    )
    # 长文-审批底座：1 条已发 -> 推导为 published
    ledger.upsert_draft(
        db,
        draft_key="personal:长文-审批底座:16:thread",
        platform_type=16,
        title="审批底座串推",
        content_line="personal",
        status="published",
    )
    # 孤立草稿（未登记在 TOPICS.md）-> 必须显式暴露在 unlinked_drafts
    ledger.upsert_draft(
        db,
        draft_key="personal:未登记草稿目录:1:note",
        platform_type=1,
        title="未登记的草稿",
        content_line="personal",
        status="scheduled",
        planned_at="2026-12-30 09:00",
    )

    board = ledger.get_topic_board(db, registry_path=reg)
    by_title = {it["title"]: it for it in board["items"]}

    assert by_title["新选题A"]["status_code"] == "todo"
    assert by_title["新选题A"]["topic_key"] == ""
    assert by_title["8层闭环修订"]["status_code"] == "in_progress"
    assert by_title["8层闭环修订"]["topic_key"] == "2026-12-28_8层"
    assert by_title["8层闭环修订"]["draft_count"] == 1
    assert by_title["审批底座"]["status_code"] == "published"
    assert by_title["审批底座"]["published_count"] == 1
    assert by_title["旧合并题"]["status_code"] == "merged"

    assert board["summary"]["todo"] == 1
    assert board["summary"]["in_progress"] == 1
    assert board["summary"]["published"] == 1
    assert board["summary"]["archived"] == 1
    assert board["summary"]["unlinked_drafts_count"] == 1
    assert board["unlinked_drafts"][0]["title"] == "未登记的草稿"


def test_resolve_content_form_mapping():
    assert ledger.resolve_content_form(12, "article") == ("article", "文章")
    assert ledger.resolve_content_form(12, "longform") == ("article", "文章")
    assert ledger.resolve_content_form(12, "article", "personal:x:12:tietu") == ("tietu", "贴图")
    assert ledger.resolve_content_form(16, "article", "personal:x:16:thread") == ("thread", "串推")
    assert ledger.resolve_content_form(16, "short") == ("short", "短贴")
    assert ledger.resolve_content_form(16, "quote") == ("quote", "引用转发")
    assert ledger.resolve_content_form(16, "article", None, "某长文（X文章）") == ("article", "文章")
    assert ledger.resolve_content_form(1, "note") == ("note", "图文")
    assert ledger.resolve_content_form(1, "longform") == ("longform", "长文")
    assert ledger.resolve_content_form(10, "article") == ("post", "帖子")
    assert ledger.resolve_content_form(11, "article") == ("weibo", "微博")
