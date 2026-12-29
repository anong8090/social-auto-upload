# -*- coding: utf-8 -*-
"""视频线（publish_video.py）回归测试。

说明：成片时长/分辨率依赖外部 ffprobe；precheck 相关用例在外部工具边界桩化
probe_video（外部依赖已桩化，线上 ffprobe 实测效果未验证），其余链路走真实文件与真实 SQLite。
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

OMNIPOST_DIR = Path(__file__).resolve().parents[1]
if str(OMNIPOST_DIR) not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR))

from myUtils import publish_record  # noqa: E402
from scripts import publish_episode, publish_video  # noqa: E402


def _make_episode(root: Path, name: str = "01_AI建单怎么做", title: str = "AI 建单怎么做", notes: str | None = None) -> Path:
    ep = root / name
    ep.mkdir(parents=True)
    (ep / "脚本.md").write_text(f"# {title}\n\n## 口播稿\n\n真人口播：开场。\n", encoding="utf-8")
    (ep / "成片.mp4").write_bytes(b"fake-mp4-bytes")
    (ep / "封面.png").write_bytes(b"fake-png-bytes")
    if notes is not None:
        (ep / "发布说明.md").write_text(notes, encoding="utf-8")
    return ep


def _init_db(tmp_path: Path) -> Path:
    db = tmp_path / "video_ledger.db"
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
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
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
    publish_record.ensure_publish_history_schema(db)
    return db


@pytest.fixture(autouse=True)
def _stub_probe(monkeypatch):
    monkeypatch.setattr(
        publish_video,
        "probe_video",
        lambda path: ({"duration": 42.5, "width": 1080, "height": 1920}, None),
    )


def test_resolve_platforms_pool_and_explicit():
    assert publish_video.resolve_platforms("auto") == [2, 3, 4, 6]
    assert publish_video.resolve_platforms("2, 4,2") == [2, 4]
    with pytest.raises(ValueError):
        publish_video.resolve_platforms("1")
    with pytest.raises(ValueError):
        publish_video.resolve_platforms(",")


def test_parse_release_notes_title_tags_description(tmp_path: Path):
    notes = "# 覆盖标题\n\n第一段简介\n\n标签：AI, 建单、工程\n\n第二段简介\n"
    path = tmp_path / "发布说明.md"
    path.write_text(notes, encoding="utf-8")
    title, desc, tags = publish_video.parse_release_notes(path)
    assert title == "覆盖标题"
    assert tags == ["AI", "建单", "工程"]
    assert desc == "第一段简介\n\n第二段简介"


def test_precheck_pass_and_release_notes_override(tmp_path: Path):
    ep = _make_episode(
        tmp_path,
        notes="# 发布标题\n\n简介正文\n\n标签：AI落地, 工程\n",
    )
    report = publish_video.precheck_episode(ep, [2, 3, 4, 6])
    assert report["problems"] == []
    assert report["title"] == "发布标题"
    assert report["tags"] == ["AI落地", "工程"]
    assert report["video_meta"]["duration"] == 42.5
    assert report["ai_declare"] is True


def test_precheck_missing_files_and_title_problems(tmp_path: Path):
    ep = tmp_path / "02_空目录"
    ep.mkdir()
    report = publish_video.precheck_episode(ep, [2])
    joined = "\n".join(report["problems"])
    assert "缺少脚本文件" in joined
    assert "缺少成片" in joined
    assert "缺少封面" in joined
    assert "未解析出视频标题" in joined


def test_precheck_title_limit_and_compliance(tmp_path: Path):
    long_title = "这是一个超过三十个字上限的短视频标题用来校验视频号抖音快手标题长度限制是否生效"
    ep = _make_episode(tmp_path, title=long_title, notes="简介里有免费试跑和瑞信\n\n标签：蓝枢\n")
    report = publish_video.precheck_episode(ep, [2, 6])
    joined = "\n".join(report["problems"])
    assert "视频号(2) 上限 30 字" in joined
    assert "零容忍词：免费试跑" in joined
    assert "视频线禁提品牌词：瑞信" in joined
    assert "视频线禁提品牌词：蓝枢" in joined
    # B站上限 80 字，标题本身未超
    assert "B站(6)" not in joined


def test_record_published_and_duplicate_skip(tmp_path: Path):
    ep = _make_episode(tmp_path, notes="简介正文\n\n标签：AI\n")
    db = _init_db(tmp_path)
    args = [
        "--episode", "1", "--dir", str(ep), "--db", str(db),
        "--record-published", "--platforms", "3",
        "--url", "https://www.douyin.com/video/123",
    ]
    assert publish_video.main(args) == 0
    with sqlite3.connect(str(db)) as conn:
        row = conn.execute(
            "SELECT platform_type, content_type, content_line, status, published_url, episode FROM publish_history"
        ).fetchone()
    assert row == (3, "video", "video", "published", "https://www.douyin.com/video/123", "1")

    # 同「期数 + 平台」再次回填 → 跳过，不重复写
    assert publish_video.main(args) == 0
    with sqlite3.connect(str(db)) as conn:
        count = conn.execute("SELECT COUNT(*) FROM publish_history").fetchone()[0]
    assert count == 1


def test_record_published_respects_daily_target(tmp_path: Path):
    ep1 = _make_episode(tmp_path, name="01_第一期", title="第一期")
    ep2 = _make_episode(tmp_path, name="02_第二期", title="第二期")
    db = _init_db(tmp_path)
    assert publish_video.main([
        "--episode", "1", "--dir", str(ep1), "--db", str(db),
        "--record-published", "--platforms", "2", "--url", "https://example.com/1",
    ]) == 0
    # 当日已发布 1 条（daily_target=1），再记录另一期另一平台被拒
    rc = publish_video.main([
        "--episode", "2", "--dir", str(ep2), "--db", str(db),
        "--record-published", "--platforms", "4", "--url", "https://example.com/2",
    ])
    assert rc == 1
    with sqlite3.connect(str(db)) as conn:
        count = conn.execute("SELECT COUNT(*) FROM publish_history").fetchone()[0]
    assert count == 1


def test_record_published_rejects_auto_platforms(tmp_path: Path):
    ep = _make_episode(tmp_path)
    db = _init_db(tmp_path)
    rc = publish_video.main([
        "--episode", "1", "--dir", str(ep), "--db", str(db), "--record-published",
    ])
    assert rc == 2


def test_publish_episode_rejects_video_line():
    with pytest.raises(SystemExit) as exc:
        publish_episode.main(["--episode", "1", "--content-line", "video", "--check-only"])
    assert exc.value.code == 2
