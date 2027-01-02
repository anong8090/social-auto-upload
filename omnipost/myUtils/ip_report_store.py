# -*- coding: utf-8 -*-
"""个人 IP 运营报告 SQLite 存储、Schema 复用、CSV/实时合并与运行状态持久化。

约束：
- 复用 `publish_record` 的既有表迁移能力，不重复维护第二套业务列迁移；
- 当日账号快照只写当日真实采到的字段，不静默继承前日过期值冒充今日数据；
- JSON 解析失败显式抛出异常或记入告警，严禁 `except JSONDecodeError: pass`。
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

from myUtils import content_lines, effect_stats, preflight, publish_record
from myUtils.ip_report_parsers import (
    extract_x_status_id,
    parse_cn_number,
    parse_x_csv_date,
)

PLATFORM_XHS = 1
PLATFORM_WECHAT = 12
PLATFORM_X = 16
IP_PLATFORMS = (PLATFORM_XHS, PLATFORM_WECHAT, PLATFORM_X)

_REPORT_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS ip_account_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform_type INTEGER NOT NULL,
    platform_name TEXT NOT NULL,
    snapshot_date TEXT NOT NULL,
    account_name TEXT,
    followers INTEGER,
    verified_followers INTEGER,
    following INTEGER,
    total_posts INTEGER,
    impressions_7d INTEGER,
    views_7d INTEGER,
    ctr_7d REAL,
    profile_visits_7d INTEGER,
    net_follows_7d INTEGER,
    extra_json TEXT,
    fetched_at TEXT NOT NULL,
    UNIQUE(platform_type, snapshot_date)
);

CREATE TABLE IF NOT EXISTS ip_report_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger_source TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    platforms_synced_json TEXT NOT NULL,
    items_upserted INTEGER NOT NULL DEFAULT 0,
    errors_json TEXT NOT NULL DEFAULT '[]',
    summary_json TEXT
);
"""

# 仅在全新空测试库上兜底创建基础壳，随后统一委托 publish_record 补齐完整列与索引
_MINIMAL_CORE_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS publish_history (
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
    published_at DATETIME
);

CREATE TABLE IF NOT EXISTS publish_drafts (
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
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
"""


def decode_json_dict(raw: Optional[str], context: str = "extra_json") -> Dict[str, Any]:
    """解析库内 JSON 对象；损坏时显式抛 ValueError 而非静默吞错。"""
    if not raw:
        return {}
    val = json.loads(raw)
    if not isinstance(val, dict):
        raise ValueError(f"{context} 必须是 JSON 对象，实际为 {type(val).__name__}")
    return val


def ensure_ip_report_schema(conn: sqlite3.Connection, db_path: Optional[Path] = None) -> None:
    """幂等初始化运营报告表，并复用 publish_record 补齐既有表迁移列。"""
    effect_stats.ensure_schema(conn)
    conn.executescript(_REPORT_TABLES_SQL)
    conn.executescript(_MINIMAL_CORE_TABLES_SQL)
    conn.commit()
    resolved_path = db_path
    if resolved_path is None:
        row = conn.execute("PRAGMA database_list").fetchone()
        if row and row[2]:
            resolved_path = Path(row[2])
    if resolved_path and resolved_path.is_file():
        publish_record.ensure_publish_history_schema(resolved_path)
        publish_record.ensure_publish_drafts_schema(resolved_path)


def load_known_x_originals(conn: sqlite3.Connection) -> Dict[str, Dict[str, str]]:
    """从 publish_history 加载已登记的 X 原创帖（status_id -> {kind, title, url}）。"""
    rows = conn.execute(
        """
        SELECT title, content_type, published_url, platform_item_id
          FROM publish_history
         WHERE platform_type = ?
        """,
        (PLATFORM_X,),
    ).fetchall()
    mapping: Dict[str, Dict[str, str]] = {}
    for row in rows:
        title = str(row["title"] or "").strip()
        ctype = str(row["content_type"] or "").strip().lower()
        url = str(row["published_url"] or "").strip()
        sid = str(row["platform_item_id"] or "").strip() or extract_x_status_id(url)
        if not sid:
            continue
        if "串推" in title or ctype == "thread":
            kind = "thread"
        elif "短贴" in title or "短帖" in title or ctype in {"short", "post"}:
            kind = "short"
        else:
            kind = "article"
        mapping[sid] = {"kind": kind, "title": title, "url": url}
    return mapping


def ingest_x_csv_files(
    conn: sqlite3.Connection,
    csv_paths: Sequence[Path],
    now: datetime,
    live_original_ids: Optional[Mapping[str, str]] = None,
    x_handle: Optional[str] = None,
) -> int:
    """幂等导入 X 后台分析 CSV（调用方须先完成建表；本函数不隐式 commit 以保证外层事务原子性）。"""
    cfg = content_lines.operating_report_config("personal")
    handle = (x_handle or str(cfg.get("x_handle") or "")).lstrip("@").strip()
    known = load_known_x_originals(conn)
    live_map = dict(live_original_ids or {})
    upserted = 0

    for csv_path in sorted(csv_paths):
        if not csv_path.is_file():
            continue
        with csv_path.open(encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames or (
                "帖子 ID" not in reader.fieldnames and "Post id" not in reader.fieldnames
            ):
                raise ValueError(f"X CSV 缺少『帖子 ID / Post id』列: {csv_path.name}")
            for row in reader:
                sid = str(row.get("帖子 ID") or row.get("Post id") or "").strip()
                url = str(row.get("帖子链接") or row.get("Post link") or "").strip()
                if not sid and url:
                    sid = extract_x_status_id(url)
                if not sid:
                    continue

                raw_text = str(row.get("帖子文本") or row.get("Post text") or "").strip()
                clean_text = re.sub(r"\s+", " ", raw_text).strip()
                pub_dt = parse_x_csv_date(str(row.get("日期") or row.get("Date") or ""))

                if sid in known:
                    post_kind = known[sid]["kind"]
                    title = known[sid]["title"] or clean_text[:60]
                    url = url or known[sid]["url"]
                elif sid in live_map:
                    post_kind = live_map[sid]
                    title = clean_text[:60] or f"X 原创帖 {sid}"
                elif "x.com/i/article/" in clean_text:
                    post_kind = "article"
                    title = f"X 长文 ({sid[-6:]})"
                else:
                    post_kind = "reply"
                    title = clean_text[:64] if clean_text else f"X 互动/续帖 ({sid[-6:]})"

                metrics: Dict[str, int] = {}
                for csv_keys, dest_col in (
                    (("展示量", "Impressions"), "read_count"),
                    (("喜欢", "Likes"), "like_count"),
                    (("回复", "Replies"), "comment_count"),
                    (("转帖", "Reposts"), "share_count"),
                    (("书签", "Bookmarks"), "collect_count"),
                ):
                    raw_val = next((row.get(k) for k in csv_keys if row.get(k) is not None), None)
                    parsed_v = parse_cn_number(raw_val)
                    if parsed_v is not None:
                        metrics[dest_col] = parsed_v

                extra: Dict[str, Any] = {"post_kind": post_kind}
                for csv_keys, ex_col in (
                    (("个人资料访问量", "Profile visits"), "profile_visits"),
                    (("新关注", "New follows"), "new_follows"),
                    (("详情展开次数", "Detail expands"), "detail_clicks"),
                    (("参与", "Engagements"), "engagements"),
                ):
                    raw_val = next((row.get(k) for k in csv_keys if row.get(k) is not None), None)
                    parsed_v = parse_cn_number(raw_val)
                    if parsed_v is not None:
                        extra[ex_col] = parsed_v
                if clean_text:
                    extra["excerpt"] = clean_text[:140]

                fallback_url = f"https://x.com/{handle}/status/{sid}" if handle else None
                effect_stats.apply_snapshots(
                    conn,
                    platform_type=PLATFORM_X,
                    platform_name="X",
                    item_id=sid,
                    title=title,
                    episode=None,
                    published_url=url or fallback_url,
                    published_at=pub_dt,
                    metrics=metrics,
                    extra=extra,
                    note=f"X 后台分析 CSV ({csv_path.name})",
                    now=now,
                )
                upserted += 1
    return upserted


def merge_x_live_items(conn: sqlite3.Connection, live_items: Sequence[Mapping[str, Any]], now: datetime) -> int:
    """把 X 主页实时抓取的原创帖互动合并入 effect_snapshots（不隐式 commit，保持外层事务原子性）。"""
    known = load_known_x_originals(conn)
    upserted = 0

    for item in live_items:
        sid = str(item.get("item_id") or "").strip()
        if not sid:
            continue
        existing = conn.execute(
            """
            SELECT title, published_at, read_count, like_count, comment_count,
                   share_count, collect_count, extra_json
              FROM effect_snapshots
             WHERE platform_type = ? AND item_id = ? AND snapshot_slot = 'latest'
            """,
            (PLATFORM_X, sid),
        ).fetchone()

        prev_extra = decode_json_dict(existing["extra_json"], f"X[{sid}].extra_json") if existing else {}
        if sid in known:
            kind = known[sid]["kind"]
            title = known[sid]["title"]
            url = known[sid]["url"] or str(item.get("published_url") or "")
        else:
            kind = str(item.get("post_kind") or prev_extra.get("post_kind") or "short")
            title = (existing["title"] if existing and existing["title"] else "") or str(item.get("title") or "")
            url = str(item.get("published_url") or "")

        pub_dt = effect_stats.parse_timestamp(item.get("published_at_iso"))
        if pub_dt is None and existing and existing["published_at"]:
            pub_dt = effect_stats.parse_timestamp(existing["published_at"])

        metrics: Dict[str, int] = {}
        for new_k, col in (
            ("views", "read_count"),
            ("likes", "like_count"),
            ("replies", "comment_count"),
            ("reposts", "share_count"),
            ("bookmarks", "collect_count"),
        ):
            new_val = item.get(new_k)
            old_val = existing[col] if existing else None
            if new_val is not None and old_val is not None:
                metrics[col] = max(int(new_val), int(old_val))
            elif new_val is not None:
                metrics[col] = int(new_val)
            elif old_val is not None:
                metrics[col] = int(old_val)

        extra = dict(prev_extra)
        extra["post_kind"] = kind
        if item.get("excerpt"):
            extra["excerpt"] = item["excerpt"]

        effect_stats.apply_snapshots(
            conn,
            platform_type=PLATFORM_X,
            platform_name="X",
            item_id=sid,
            title=title,
            episode=None,
            published_url=url,
            published_at=pub_dt,
            metrics=metrics,
            extra=extra,
            note="X 主页实时回读合并",
            now=now,
        )
        upserted += 1
    return upserted


def upsert_account_snapshot(
    conn: sqlite3.Connection,
    *,
    platform_type: int,
    snapshot_date: str,
    account_name: str,
    followers: Optional[int] = None,
    verified_followers: Optional[int] = None,
    following: Optional[int] = None,
    total_posts: Optional[int] = None,
    impressions_7d: Optional[int] = None,
    views_7d: Optional[int] = None,
    ctr_7d: Optional[float] = None,
    profile_visits_7d: Optional[int] = None,
    net_follows_7d: Optional[int] = None,
    extra: Optional[Mapping[str, Any]] = None,
    fetched_at: str,
) -> None:
    """幂等写入当日账号快照（严格只记当次真实采到值，不隐式 commit、不继承旧值）。"""
    pname = preflight.PLATFORM_NAMES.get(platform_type, f"平台{platform_type}")
    clean_extra = {k: v for k, v in (extra or {}).items() if v is not None}

    conn.execute(
        """
        INSERT INTO ip_account_snapshots (
            platform_type, platform_name, snapshot_date, account_name,
            followers, verified_followers, following, total_posts,
            impressions_7d, views_7d, ctr_7d, profile_visits_7d, net_follows_7d,
            extra_json, fetched_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(platform_type, snapshot_date) DO UPDATE SET
            account_name = excluded.account_name,
            followers = excluded.followers,
            verified_followers = excluded.verified_followers,
            following = excluded.following,
            total_posts = excluded.total_posts,
            impressions_7d = excluded.impressions_7d,
            views_7d = excluded.views_7d,
            ctr_7d = excluded.ctr_7d,
            profile_visits_7d = excluded.profile_visits_7d,
            net_follows_7d = excluded.net_follows_7d,
            extra_json = excluded.extra_json,
            fetched_at = excluded.fetched_at
        """,
        (
            platform_type,
            pname,
            snapshot_date,
            account_name,
            followers,
            verified_followers,
            following,
            total_posts,
            impressions_7d,
            views_7d,
            ctr_7d,
            profile_visits_7d,
            net_follows_7d,
            json.dumps(clean_extra, ensure_ascii=False) if clean_extra else None,
            fetched_at,
        ),
    )


def start_report_run(conn: sqlite3.Connection, trigger_source: str, started_at: str) -> int:
    cur = conn.execute(
        """
        INSERT INTO ip_report_runs (
            trigger_source, started_at, status, platforms_synced_json, items_upserted, errors_json
        ) VALUES (?, ?, 'running', '[]', 0, '[]')
        """,
        (trigger_source, started_at),
    )
    conn.commit()
    return int(cur.lastrowid)


def finish_report_run(
    conn: sqlite3.Connection,
    *,
    run_id: int,
    finished_at: str,
    status: str,
    platforms_synced: Sequence[int],
    items_upserted: int,
    errors: Sequence[str],
    summary: Mapping[str, Any],
) -> None:
    conn.execute(
        """
        UPDATE ip_report_runs
           SET finished_at = ?,
               status = ?,
               platforms_synced_json = ?,
               items_upserted = ?,
               errors_json = ?,
               summary_json = ?
         WHERE id = ?
        """,
        (
            finished_at,
            status,
            json.dumps(list(platforms_synced), ensure_ascii=False),
            int(items_upserted),
            json.dumps(list(errors), ensure_ascii=False),
            json.dumps(dict(summary), ensure_ascii=False),
            int(run_id),
        ),
    )
    conn.commit()
