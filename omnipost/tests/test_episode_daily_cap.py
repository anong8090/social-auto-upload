# -*- coding: utf-8 -*-
"""每天 5 篇配额封顶回归测试（2026-12-25 用户定版：随机 4 平台 + 贴吧 1）。

第 48 期实测超发场景：首轮随机 3 平台全失败、2 个贴吧成功；为补失败平台再跑一轮，
脚本又追加了第 3 个贴吧并把 3 个平台全发出去，最终公开 6 条。修复后同一期按
「已成功发布的平台数 + 贴吧数」从每天配额（--count 个平台 + 1 个贴吧）里扣减，
重跑只补剩余名额。

运行：
  omnipost/.venv/bin/python omnipost/tests/test_episode_daily_cap.py
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(OMNIPOST_DIR))
sys.path.insert(0, str(OMNIPOST_DIR / "scripts"))

from myUtils import publish_record as pr  # noqa: E402
from scripts import publish_episode as pe  # noqa: E402


def _init_db(db: Path) -> None:
    with sqlite3.connect(db) as conn:
        conn.execute(
            """CREATE TABLE publish_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform_type INTEGER, platform_name TEXT, account_name TEXT,
                content_type TEXT, title TEXT, content TEXT, tags TEXT, files TEXT,
                tieba_fid TEXT, tieba_kw TEXT, product_id INTEGER,
                status TEXT, error_msg TEXT, published_url TEXT,
                platform_item_id TEXT, screenshot_dir TEXT,
                topic TEXT, published_at TEXT, created_at TEXT
            )"""
        )
    pr.ensure_publish_history_schema(db)


def _add(db: Path, ptype: int, name: str, status: str, *, episode: str = "48",
         line: str = "general", tieba_kw: str | None = None) -> None:
    pr.create_record(
        db, platform_type=ptype, platform_name=name, account_name="测试",
        content_type="article", title="测试", status=status,
        episode=episode, content_line=line, tieba_kw=tieba_kw,
    )


def _auto_args(**over):
    base = dict(platforms="auto", count=4, seed=1, tieba_kw="", content_line="general")
    base.update(over)
    return SimpleNamespace(**base)


def test_retry_after_tieba_only_fills_platform_slots():
    """首轮 4 平台失败 + 1 贴吧成功：第二轮只能补 4 个平台，不能再加贴吧。"""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "publish.db"
        _init_db(db)
        for ptype in (14, 11, 15, 7):
            _add(db, ptype, f"平台{ptype}", pr.STATUS_FAILED)
        _add(db, 10, "百度贴吧·建筑", pr.STATUS_PUBLISHED, tieba_kw="建筑")
        _add(db, 10, "百度贴吧·土木工程", pr.STATUS_PUBLISHED, tieba_kw="土木工程")
        _add(db, 10, "百度贴吧·市政工程", pr.STATUS_PUBLISHED, tieba_kw="市政工程")

        original_db, original_pick = pe.DB_PATH, pe.preflight.pick_random_platforms
        captured = {}

        def fake_pick(*args, **kwargs):
            captured.update(kwargs)
            return [5, 9, 11, 15][: kwargs["count"]]

        try:
            pe.DB_PATH = db
            pe.preflight.pick_random_platforms = fake_pick
            jobs = pe.resolve_jobs(_auto_args(), "48")
        finally:
            pe.DB_PATH, pe.preflight.pick_random_platforms = original_db, original_pick

        assert captured["count"] == 4, captured
        assert [j["platform_type"] for j in jobs] == [5, 9, 11, 15], jobs
        assert all(j["platform_type"] != 10 for j in jobs), "贴吧已发满，不应再补"
        assert captured["exclude"] == (), "失败平台不占配额，仍可重抽"


def test_published_platforms_are_excluded_and_only_remaining_slots_filled():
    """已发 1 平台 + 1 贴吧：只补 3 个平台，已发平台不进随机池；贴吧不重复。"""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "publish.db"
        _init_db(db)
        _add(db, 9, "知乎", pr.STATUS_PUBLISHED)
        _add(db, 10, "百度贴吧·建筑", pr.STATUS_PUBLISHED, tieba_kw="建筑")
        _add(db, 14, "大鱼号", pr.STATUS_DRAFT)

        original_db, original_pick = pe.DB_PATH, pe.preflight.pick_random_platforms
        captured = {}

        def fake_pick(*args, **kwargs):
            captured.update(kwargs)
            return [5, 11, 15][: kwargs["count"]]

        try:
            pe.DB_PATH = db
            pe.preflight.pick_random_platforms = fake_pick
            jobs = pe.resolve_jobs(_auto_args(), "48")
        finally:
            pe.DB_PATH, pe.preflight.pick_random_platforms = original_db, original_pick

        assert captured["count"] == 3, captured
        assert 9 in captured["exclude"], "已发布的知乎不能再进随机池"
        assert [j["platform_type"] for j in jobs] == [5, 11, 15], jobs
        assert len(jobs) == 3, "1+1 已发，最多再补 3 篇，凑满 5 篇"


def test_full_quota_returns_no_jobs():
    """已发满 4 平台 + 1 贴吧：再跑不产生任何任务。"""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "publish.db"
        _init_db(db)
        for ptype in (9, 11, 14, 15):
            _add(db, ptype, f"平台{ptype}", pr.STATUS_PUBLISHED)
        _add(db, 10, "百度贴吧·建筑", pr.STATUS_PUBLISHED, tieba_kw="建筑")

        original_db, original_pick = pe.DB_PATH, pe.preflight.pick_random_platforms
        called = []

        def fake_pick(*args, **kwargs):
            called.append(kwargs)
            return []

        try:
            pe.DB_PATH = db
            pe.preflight.pick_random_platforms = fake_pick
            args = _auto_args()
            jobs = pe.resolve_jobs(args, "48")
        finally:
            pe.DB_PATH, pe.preflight.pick_random_platforms = original_db, original_pick

        assert jobs == [], jobs
        assert called == [], "配额已满不应再抽平台"
        assert getattr(args, "_daily_quota_full", False) is True


def test_explicit_platforms_also_capped():
    """显式 --platforms 同样封顶，不能绕过每天 5 篇。"""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "publish.db"
        _init_db(db)
        for ptype in (9, 11, 14):
            _add(db, ptype, f"平台{ptype}", pr.STATUS_PUBLISHED)
        _add(db, 10, "百度贴吧·建筑", pr.STATUS_PUBLISHED, tieba_kw="建筑")

        original_db = pe.DB_PATH
        try:
            pe.DB_PATH = db
            args = SimpleNamespace(platforms="5,9,14,10", count=4, seed=None,
                                   tieba_kw="", content_line="general")
            jobs = pe.resolve_jobs(args, "48")
        finally:
            pe.DB_PATH = original_db

        assert [j["platform_type"] for j in jobs] == [5], jobs
        assert all(j["platform_type"] != 10 for j in jobs), "贴吧配额已满"


def test_random_tieba_bar_excludes_published_and_respects_seed():
    """贴吧每天从候选吧随机抽 1 个，避开本期已发过的吧，seed 可复现。"""
    bars = pe.default_tieba_bars({"建筑", "土木工程"}, seed=7)
    assert len(bars) == 1 and bars[0] == "市政工程", bars
    assert pe.default_tieba_bars(seed=7) == pe.default_tieba_bars(seed=7)
    assert pe.tieba_candidate_bars() == ["建筑", "土木工程", "市政工程"]


def test_db_error_refuses_to_plan_jobs():
    """查不到已发布记录时拒绝选台，不能当成 0 篇已发而超发。"""
    with tempfile.TemporaryDirectory() as tmp:
        bad_db = Path(tmp)  # 目录当数据库路径，sqlite 打不开
        original_db = pe.DB_PATH
        try:
            pe.DB_PATH = bad_db
            try:
                pe.resolve_jobs(_auto_args(), "48")
            except SystemExit as exc:
                assert "拒绝选台" in str(exc), exc
            else:
                raise AssertionError("数据库异常时必须拒绝选台")
        finally:
            pe.DB_PATH = original_db


if __name__ == "__main__":
    test_retry_after_tieba_only_fills_platform_slots()
    test_published_platforms_are_excluded_and_only_remaining_slots_filled()
    test_full_quota_returns_no_jobs()
    test_explicit_platforms_also_capped()
    test_random_tieba_bar_excludes_published_and_respects_seed()
    test_db_error_refuses_to_plan_jobs()
    print("✅ 每天 5 篇配额封顶回归通过（6 项）")
