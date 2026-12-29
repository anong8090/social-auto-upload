# -*- coding: utf-8 -*-
"""发布台账统一领域层（复用于 CLI、发布脚本与 Flask 后端）。

职责：
1. 统一 `publish_drafts`（草稿 + 排期）与 `publish_history`（已发/审核中）的幂等写入与校验；
2. 统一 `contentLine` 分组筛选 SQL（`general` 兼容历史 `yishu` / `zhishu` / `NULL`）；
3. 聚合输出「平台总览」（平台列表由 `content_lines.json` 与个人 IP 固定平台推导）。
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from myUtils import content_lines, ip_topics, preflight, publish_record

DRAFT_STATUSES = ("draft", "scheduled", "published")
ACTIVE_DRAFT_STATUSES = ("draft", "scheduled")
PERSONAL_PLATFORMS: Tuple[int, ...] = (1, 12, 16)  # 小红书 / 微信公众号 / X

_PLANNED_AT_FULL_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})(?::\d{2})?$")
_PLANNED_AT_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})$")


def normalize_timestamp(value: Optional[str]) -> Optional[str]:
    """将 ISO 'T' 分隔时间统一规范为空格分隔；空值返回 None。"""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    raw = raw.replace("T", " ")
    if _PLANNED_AT_DATE_RE.match(raw):
        datetime.strptime(raw, "%Y-%m-%d")
        return f"{raw} 00:00:00"
    m = _PLANNED_AT_FULL_RE.match(raw)
    if not m:
        raise ValueError(f"时间格式非法（支持 YYYY-MM-DD 或 YYYY-MM-DD HH:MM）: {value!r}")
    normalized = f"{m.group(1)} {m.group(2)}"
    datetime.strptime(normalized, "%Y-%m-%d %H:%M")
    return f"{normalized}:00"


def normalize_planned_at(value: Optional[str]) -> Optional[str]:
    """规范化 planned_at 为 'YYYY-MM-DD HH:MM'；空值返回 None，非法值直接抛错。"""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    raw = raw.replace("T", " ")
    if _PLANNED_AT_DATE_RE.match(raw):
        datetime.strptime(raw, "%Y-%m-%d")
        return f"{raw} 00:00"
    m = _PLANNED_AT_FULL_RE.match(raw)
    if not m:
        raise ValueError(f"planned_at 格式非法（需 YYYY-MM-DD HH:MM 或 YYYY-MM-DD）: {value!r}")
    normalized = f"{m.group(1)} {m.group(2)}"
    datetime.strptime(normalized, "%Y-%m-%d %H:%M")
    return normalized


def validate_platform_type(platform_type: Any) -> int:
    try:
        ptype = int(platform_type)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"platform_type 必须为正整数，收到: {platform_type!r}") from exc
    if ptype <= 0 or ptype not in preflight.PLATFORM_NAMES:
        raise ValueError(f"未注册的 platform_type: {ptype}")
    return ptype


def line_group_sql(content_line: str, column: str = "content_line") -> Tuple[str, List[Any]]:
    """根据声明式分组返回 SQL 条件与参数。

    - `general`（及别名 `lanxu`）命中 `general`、`yishu`、`zhishu` 及历史 `NULL`/空。
    - `personal` 仅命中 `personal`。
    - 其它具体标记（如 `yishu`、`zhishu`）精确匹配。
    """
    raw = (content_line or "").strip()
    if not raw:
        return "", []
    resolved = content_lines.normalize_line(raw)
    grp = content_lines.line_group(resolved)
    if grp == "general":
        all_general = [resolved]
        for marker_id, entry in (content_lines.product_markers() or {}).items():
            if isinstance(entry, dict) and entry.get("group") == "product" and marker_id not in all_general:
                all_general.append(marker_id)
        placeholders = ",".join("?" for _ in all_general)
        return f"(COALESCE(NULLIF(TRIM({column}), ''), 'general') IN ({placeholders}))", all_general
    return f"({column} = ?)", [resolved]


def make_general_draft_key(episode: str | int, ptype: int, tieba_kw: str = "") -> str:
    ep = str(episode).strip()
    kw = (tieba_kw or "").strip()
    if ptype == 10 and kw:
        return f"general:ep{ep}:{ptype}:{kw}"
    return f"general:ep{ep}:{ptype}"


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def _serialize_tags(tags: Iterable[str] | str) -> str:
    if isinstance(tags, str):
        return tags.strip()
    return ",".join(str(t).strip() for t in tags if str(t).strip())


def _serialize_files(files: Iterable[str] | str) -> str:
    if isinstance(files, str):
        raw = files.strip()
        if not raw:
            return "[]"
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return json.dumps(parsed, ensure_ascii=False)
        except json.JSONDecodeError:
            pass
        return json.dumps([raw], ensure_ascii=False)
    return json.dumps([str(f) for f in files if f], ensure_ascii=False)


def upsert_draft(
    db_path: Path,
    *,
    draft_key: str,
    platform_type: int,
    title: str,
    content_line: str = "personal",
    content_type: str = "article",
    body: str = "",
    tags: Iterable[str] | str = (),
    files: Iterable[str] | str = (),
    status: str = "draft",
    planned_at: Optional[str] = None,
    external_ref: Optional[str] = None,
    completion_note: Optional[str] = None,
    account_name: Optional[str] = None,
    platform_name: Optional[str] = None,
) -> Dict[str, Any]:
    """按 draft_key 幂等新增或更新草稿（不产生重复镜像行）。"""
    key = (draft_key or "").strip()
    if not key:
        raise ValueError("draft_key 不能为空")
    ptype = validate_platform_type(platform_type)
    clean_status = (status or "draft").strip().lower()
    if clean_status not in DRAFT_STATUSES:
        raise ValueError(f"非法草稿状态: {status!r}（仅允许 {', '.join(DRAFT_STATUSES)}）")
    clean_planned = normalize_planned_at(planned_at) if planned_at is not None else None
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("草稿标题不能为空")

    line_val = content_lines.normalize_line(content_line)
    pname = (platform_name or preflight.PLATFORM_NAMES[ptype]).strip()
    tags_str = _serialize_tags(tags)
    files_json = _serialize_files(files)
    account_json = json.dumps([account_name] if account_name else [], ensure_ascii=False)

    publish_record.ensure_publish_drafts_schema(db_path)
    with _connect(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM publish_drafts WHERE draft_key = ?", (key,)
        ).fetchone()
        if existing:
            next_planned = clean_planned if planned_at is not None else existing["planned_at"]
            next_ref = external_ref if external_ref is not None else existing["external_ref"]
            next_note = completion_note if completion_note is not None else existing["completion_note"]
            next_body = body if body else (existing["body"] or "")
            next_tags = tags_str if tags_str else (existing["tags"] or "")
            next_files = files_json if files_json != "[]" else (existing["files_json"] or "[]")
            conn.execute(
                """
                UPDATE publish_drafts
                   SET title = ?, platform_type = ?, platform_name = ?, content_type = ?,
                       body = ?, tags = ?, files_json = ?,
                       status = ?, planned_at = ?, external_ref = ?,
                       completion_note = ?, content_line = ?,
                       updated_at = datetime('now', 'localtime')
                 WHERE id = ?
                """,
                (
                    clean_title, ptype, pname, content_type or existing["content_type"] or "article",
                    next_body, next_tags, next_files,
                    clean_status, next_planned, next_ref,
                    next_note, line_val, existing["id"],
                ),
            )
            draft_id = int(existing["id"])
            action = "updated"
        else:
            cur = conn.execute(
                """
                INSERT INTO publish_drafts
                    (draft_key, title, platform_type, platform_name, content_type,
                     body, tags, files_json, account_ids_json,
                     ai_generated, dry_run, status, planned_at, external_ref,
                     completion_note, synced_platforms, content_line,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, ?,
                        datetime('now', 'localtime'), datetime('now', 'localtime'))
                """,
                (
                    key, clean_title, ptype, pname, content_type or "article",
                    body or "", tags_str, files_json, account_json,
                    clean_status, clean_planned, external_ref,
                    completion_note, json.dumps([pname], ensure_ascii=False), line_val,
                ),
            )
            draft_id = int(cur.lastrowid)
            action = "inserted"
        conn.commit()

        saved = conn.execute(
            "SELECT id, draft_key, platform_type, platform_name, content_line, title, status, planned_at, external_ref, updated_at "
            "FROM publish_drafts WHERE id = ?",
            (draft_id,),
        ).fetchone()
    if not saved:
        raise RuntimeError(f"publish_drafts 回读失败 (id={draft_id})")
    out = dict(saved)
    out["action"] = action
    return out


def set_draft_plan(
    db_path: Path,
    *,
    draft_id: Optional[int] = None,
    draft_key: Optional[str] = None,
    planned_at: Any = ...,
    external_ref: Any = ...,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    """更新草稿的 planned_at / external_ref / status（draft|scheduled）。"""
    if draft_id is None and not (draft_key or "").strip():
        raise ValueError("必须指定 draft_id 或 draft_key")
    if status is not None and status not in ACTIVE_DRAFT_STATUSES:
        raise ValueError(f"排期状态仅允许 {', '.join(ACTIVE_DRAFT_STATUSES)}，收到: {status!r}")

    publish_record.ensure_publish_drafts_schema(db_path)
    with _connect(db_path) as conn:
        if draft_id is not None:
            row = conn.execute("SELECT * FROM publish_drafts WHERE id = ?", (int(draft_id),)).fetchone()
        else:
            row = conn.execute("SELECT * FROM publish_drafts WHERE draft_key = ?", (draft_key.strip(),)).fetchone()
        if not row:
            raise LookupError("未找到目标草稿记录")

        next_planned = row["planned_at"] if planned_at is ... else normalize_planned_at(planned_at)
        next_ref = row["external_ref"] if external_ref is ... else (str(external_ref).strip() if external_ref else None)
        next_status = status if status is not None else row["status"]
        if status is None and next_status == "draft" and next_planned:
            # 填了计划时间且未显式指定状态时，保持 draft 即可（云端预排期显式标 scheduled）
            next_status = "draft"

        conn.execute(
            """
            UPDATE publish_drafts
               SET planned_at = ?, external_ref = ?, status = ?,
                   updated_at = datetime('now', 'localtime')
             WHERE id = ?
            """,
            (next_planned, next_ref, next_status, row["id"]),
        )
        conn.commit()
        saved = conn.execute(
            "SELECT id, draft_key, platform_type, platform_name, content_line, title, status, planned_at, external_ref, updated_at "
            "FROM publish_drafts WHERE id = ?",
            (row["id"],),
        ).fetchone()
    return dict(saved)


def record_personal_published(
    db_path: Path,
    *,
    platform_type: int,
    title: str,
    published_url: str = "",
    published_at: Optional[str] = None,
    status: str = "published",
    draft_key: Optional[str] = None,
    external_ref: Optional[str] = None,
    content: str = "",
    content_type: str = "article",
    account_name: str = "个人IP",
    files: Iterable[str] | str = (),
    tags: Iterable[str] | str = (),
    topic: Optional[str] = None,
) -> Dict[str, Any]:
    """个人 IP 平台发布/审核中幂等入库，并自动将匹配草稿转为 published。"""
    ptype = validate_platform_type(platform_type)
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("标题不能为空")
    norm_status = publish_record.normalize_status(status)
    if norm_status not in (publish_record.STATUS_PUBLISHED, publish_record.STATUS_UNDER_REVIEW):
        raise ValueError(f"状态仅允许 published 或 under_review，收到: {status!r}")
    clean_url = (published_url or "").strip()
    clean_published_at = normalize_timestamp(published_at)
    pname = preflight.PLATFORM_NAMES[ptype]
    files_json = _serialize_files(files)
    tags_str = _serialize_tags(tags)

    publish_record.ensure_publish_history_schema(db_path)
    publish_record.ensure_publish_drafts_schema(db_path)

    with _connect(db_path) as conn:
        existing = None
        if clean_url:
            existing = conn.execute(
                """
                SELECT * FROM publish_history
                 WHERE content_line = 'personal' AND platform_type = ? AND published_url = ?
                 ORDER BY id DESC LIMIT 1
                """,
                (ptype, clean_url),
            ).fetchone()
        if not existing:
            date_key = (clean_published_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))[:10]
            existing = conn.execute(
                """
                SELECT * FROM publish_history
                 WHERE content_line = 'personal' AND platform_type = ? AND title = ?
                   AND substr(COALESCE(published_at, created_at), 1, 10) = ?
                 ORDER BY id DESC LIMIT 1
                """,
                (ptype, clean_title, date_key),
            ).fetchone()

        if existing:
            history_id = int(existing["id"])
            conn.execute(
                """
                UPDATE publish_history
                   SET platform_name = ?, title = ?, content = COALESCE(NULLIF(?, ''), content),
                       status = ?, published_url = COALESCE(NULLIF(?, ''), published_url),
                       published_at = COALESCE(?, published_at, datetime('now', 'localtime')),
                       topic = COALESCE(?, topic),
                       error_msg = NULL
                 WHERE id = ?
                """,
                (pname, clean_title, content, norm_status, clean_url, clean_published_at, topic or external_ref, history_id),
            )
            action = "updated"
        else:
            ts_expr = "?" if clean_published_at else "datetime('now', 'localtime')"
            params: List[Any] = [
                ptype, pname, account_name or "个人IP", content_type or "article",
                clean_title, content or "", tags_str, files_json, norm_status,
                clean_url or None, topic or external_ref, "personal",
            ]
            if clean_published_at:
                params.append(clean_published_at)
                params.append(clean_published_at)
            cur = conn.execute(
                f"""
                INSERT INTO publish_history
                    (platform_type, platform_name, account_name, content_type,
                     title, content, tags, files, status, published_url,
                     topic, content_line, created_at, published_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, {ts_expr}, {ts_expr})
                """,
                params,
            )
            history_id = int(cur.lastrowid)
            action = "inserted"

        # 关联草稿自动闭环：优先按 draft_key，其次按同平台+同标题+personal 活跃草稿
        draft_closed_id: Optional[int] = None
        draft_row = None
        if draft_key and draft_key.strip():
            draft_row = conn.execute(
                "SELECT id FROM publish_drafts WHERE draft_key = ?", (draft_key.strip(),)
            ).fetchone()
        if not draft_row:
            draft_row = conn.execute(
                """
                SELECT id FROM publish_drafts
                 WHERE content_line = 'personal' AND platform_type = ? AND title = ?
                   AND status IN ('draft', 'scheduled')
                 ORDER BY id DESC LIMIT 1
                """,
                (ptype, clean_title),
            ).fetchone()
        if draft_row:
            draft_closed_id = int(draft_row["id"])
            note_suffix = f"：{clean_url}" if clean_url else ""
            note = f"已{('提交审核' if norm_status == 'under_review' else '发布')}{note_suffix}"
            conn.execute(
                """
                UPDATE publish_drafts
                   SET status = 'published',
                       external_ref = COALESCE(?, external_ref),
                       completion_note = ?,
                       updated_at = datetime('now', 'localtime')
                 WHERE id = ?
                """,
                (external_ref, note, draft_closed_id),
            )

        conn.commit()
        saved = conn.execute(
            "SELECT id, platform_type, platform_name, content_line, title, status, published_url, published_at "
            "FROM publish_history WHERE id = ?",
            (history_id,),
        ).fetchone()
    if not saved:
        raise RuntimeError(f"publish_history 回读校验失败 (id={history_id})")
    out = dict(saved)
    out["action"] = action
    out["draft_closed_id"] = draft_closed_id
    return out


def _build_platform_summary(
    conn: sqlite3.Connection,
    *,
    group: str,
    platform_types: List[int],
    now_str: str,
) -> List[Dict[str, Any]]:
    cond_sql, cond_params = line_group_sql(group, "content_line")
    now_minute = now_str[:16]

    hist_rows = conn.execute(
        f"""
        SELECT platform_type, status, title, published_url,
               COALESCE(published_at, created_at) AS ts
          FROM publish_history
         WHERE {cond_sql}
           AND status IN ('published', 'under_review')
         ORDER BY COALESCE(published_at, created_at) DESC, id DESC
        """,
        cond_params,
    ).fetchall()

    draft_rows = conn.execute(
        f"""
        SELECT id, platform_type, title, status, planned_at, external_ref, updated_at
          FROM publish_drafts
         WHERE {cond_sql}
           AND status IN ('draft', 'scheduled')
         ORDER BY
           CASE WHEN planned_at IS NULL OR TRIM(planned_at) = '' THEN 1 ELSE 0 END ASC,
           planned_at ASC, updated_at DESC, id DESC
        """,
        cond_params,
    ).fetchall()

    hist_map: Dict[int, Dict[str, Any]] = {}
    for r in hist_rows:
        pt = int(r["platform_type"] or 0)
        if pt <= 0:
            continue
        bucket = hist_map.setdefault(
            pt, {"published_count": 0, "under_review_count": 0, "latest": None}
        )
        if r["status"] == "published":
            bucket["published_count"] += 1
        elif r["status"] == "under_review":
            bucket["under_review_count"] += 1
        if bucket["latest"] is None:
            bucket["latest"] = {
                "title": r["title"] or "",
                "status": r["status"],
                "published_at": r["ts"] or "",
                "published_url": r["published_url"] or "",
            }

    draft_map: Dict[int, Dict[str, Any]] = {}
    for r in draft_rows:
        pt = int(r["platform_type"] or 0)
        if pt <= 0:
            continue
        bucket = draft_map.setdefault(
            pt,
            {"draft_count": 0, "scheduled_count": 0, "overdue_count": 0, "next_plan": None},
        )
        bucket["draft_count"] += 1
        p_at = (r["planned_at"] or "").strip()
        if p_at:
            bucket["scheduled_count"] += 1
            if p_at < now_minute:
                bucket["overdue_count"] += 1
            if bucket["next_plan"] is None:
                bucket["next_plan"] = {
                    "id": int(r["id"]),
                    "title": r["title"] or "",
                    "planned_at": p_at,
                    "status": r["status"],
                    "overdue": p_at < now_minute,
                }

    ordered_types: List[int] = list(dict.fromkeys(platform_types))
    for pt in sorted(set(hist_map.keys()) | set(draft_map.keys())):
        if pt not in ordered_types:
            ordered_types.append(pt)

    items: List[Dict[str, Any]] = []
    for pt in ordered_types:
        h = hist_map.get(pt) or {}
        d = draft_map.get(pt) or {}
        items.append(
            {
                "platform_type": pt,
                "platform_name": preflight.PLATFORM_NAMES.get(pt, f"平台{pt}"),
                "group": group,
                "published_count": int(h.get("published_count", 0)),
                "under_review_count": int(h.get("under_review_count", 0)),
                "latest_published": h.get("latest"),
                "draft_count": int(d.get("draft_count", 0)),
                "scheduled_count": int(d.get("scheduled_count", 0)),
                "overdue_count": int(d.get("overdue_count", 0)),
                "next_plan": d.get("next_plan"),
            }
        )
    return items


def get_ledger_overview(db_path: Path) -> Dict[str, Any]:
    """返回通用宣发、个人 IP 与视频线三组的平台总览聚合统计。"""
    publish_record.ensure_publish_history_schema(db_path)
    publish_record.ensure_publish_drafts_schema(db_path)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    rcfg = content_lines.daily_reconcile_config("general")
    general_types = list(rcfg.get("candidate_platforms") or [])
    tieba_pt = int(rcfg.get("tieba_platform") or 10)
    if tieba_pt not in general_types:
        general_types.append(tieba_pt)
    vcfg = content_lines.daily_reconcile_config("video")
    video_types = [int(p) for p in vcfg.get("platforms") or []]

    with _connect(db_path) as conn:
        general = _build_platform_summary(
            conn, group="general", platform_types=general_types, now_str=now_str
        )
        personal = _build_platform_summary(
            conn, group="personal", platform_types=list(PERSONAL_PLATFORMS), now_str=now_str
        )
        video = _build_platform_summary(
            conn, group="video", platform_types=video_types, now_str=now_str
        )
    return {
        "server_time": now_str,
        "general": general,
        "personal": personal,
        "video": video,
    }


_TERMINAL_TOPIC_STATUSES = {
    "作废": ("archived", "作废"),
    "暂缓": ("paused", "暂缓"),
    "已合并": ("merged", "已合并"),
}

# 各平台真实内容形态声明式映射（唯一真源，不硬编码散落各处）
PLATFORM_CONTENT_FORMS: Dict[int, Dict[str, str]] = {
    12: {"article": "文章", "tietu": "贴图"},
    16: {"article": "文章", "thread": "串推", "short": "短贴", "quote": "引用转发"},
    1: {"note": "图文", "longform": "长文", "video": "视频"},
    10: {"post": "帖子", "article": "帖子"},
    11: {"weibo": "微博", "short": "微博", "article": "微博"},
}

_PLATFORM_DEFAULT_FORM: Dict[int, Tuple[str, str]] = {
    12: ("article", "文章"),
    16: ("short", "短贴"),
    1: ("note", "图文"),
    10: ("post", "帖子"),
    11: ("weibo", "微博"),
    2: ("video", "视频"),
    3: ("video", "视频"),
    4: ("video", "视频"),
    6: ("video", "视频"),
}


def resolve_content_form(
    platform_type: Any,
    content_type: Optional[str] = None,
    draft_key: Optional[str] = None,
    title: Optional[str] = None,
) -> Tuple[str, str]:
    """根据平台、content_type 与 draft_key 解析真实内容形态 (form_code, form_label)。"""
    try:
        pt = int(platform_type or 0)
    except (TypeError, ValueError):
        pt = 0

    _, key_form = ip_topics.parse_draft_key(draft_key)
    raw = (content_type or "").strip().lower()
    # 优先使用 draft_key 中显式携带的形态（如果 content_type 只是历史默认值 article）
    cand = key_form.lower() if (key_form and (not raw or raw == "article")) else raw

    # 按平台规范化历史别名
    if pt == 12:
        if cand in ("longform", "article", ""):
            return "article", "文章"
        if cand == "tietu":
            return "tietu", "贴图"
    elif pt == 1:
        if cand in ("note", "tietu", "article", ""):
            return "note", "图文"
        if cand == "longform":
            return "longform", "长文"
        if cand == "video":
            return "video", "视频"
    elif pt == 16:
        if cand in ("thread", "short", "article", "quote"):
            return cand, PLATFORM_CONTENT_FORMS[16][cand]
        t = (title or "")
        if "串推" in t:
            return "thread", "串推"
        if "短帖" in t or "短贴" in t:
            return "short", "短贴"
        if "引用" in t:
            return "quote", "引用转发"
        if "文章" in t:
            return "article", "文章"
        return "short", "短贴"

    elif pt == 10:
        return "post", "帖子"
    elif pt == 11:
        return "weibo", "微博"

    forms = PLATFORM_CONTENT_FORMS.get(pt)
    if forms and cand in forms:
        return cand, forms[cand]
    if pt in _PLATFORM_DEFAULT_FORM:
        return _PLATFORM_DEFAULT_FORM[pt]
    if cand == "video":
        return "video", "视频"
    return (cand or "article"), "文章"


def _derive_topic_status(
    manual_status: str, linked_drafts: List[Dict[str, Any]]
) -> Tuple[str, str]:
    """根据人工终态与关联草稿自动推导选题状态（不写死重复状态）。"""
    raw = (manual_status or "").strip()
    if raw in _TERMINAL_TOPIC_STATUSES:
        return _TERMINAL_TOPIC_STATUSES[raw]
    if "已删除" in raw:
        return "archived", "已删除"
    if linked_drafts:
        if any(d["status"] == "published" for d in linked_drafts):
            return "published", "已分发"
        return "in_progress", "制作中"
    if "已发表" in raw or "已发布" in raw:
        return "published", "已分发"
    if "已存草稿" in raw or "已写" in raw or "草稿" in raw:
        return "in_progress", "制作中"
    return "todo", "待写"


def get_topic_board(
    db_path: Path, registry_path: Optional[Path] = None
) -> Dict[str, Any]:
    """只读汇总个人 IP 选题库（TOPICS.md 真源）与 SQLite 草稿/发布进度。"""
    publish_record.ensure_publish_drafts_schema(db_path)
    reg_path = Path(registry_path) if registry_path is not None else ip_topics.DEFAULT_REGISTRY
    topic_rows = ip_topics.load_topic_rows(reg_path)

    with _connect(db_path) as conn:
        draft_rows = conn.execute(
            """
            SELECT id, platform_type, platform_name, content_type, title, status,
                   planned_at, draft_key, external_ref, updated_at
              FROM publish_drafts
             WHERE content_line = 'personal'
             ORDER BY updated_at DESC, id DESC
            """
        ).fetchall()

    drafts_by_key: Dict[str, List[Dict[str, Any]]] = {}
    no_key_drafts: List[Dict[str, Any]] = []
    for r in draft_rows:
        tkey, _ = ip_topics.parse_draft_key(r["draft_key"])
        pt = int(r["platform_type"] or 0)
        form_code, form_label = resolve_content_form(
            pt, r["content_type"], r["draft_key"], r["title"]
        )
        entry = {
            "id": int(r["id"]),
            "platform_type": pt,
            "platform_name": r["platform_name"] or preflight.PLATFORM_NAMES.get(pt, f"平台{pt}"),
            "title": r["title"] or "",
            "status": (r["status"] or "draft").strip(),
            "planned_at": (r["planned_at"] or "").strip(),
            "draft_key": (r["draft_key"] or "").strip(),
            "form": form_code,
            "form_label": form_label,
            "topic_key": tkey,
        }
        if tkey:
            drafts_by_key.setdefault(tkey, []).append(entry)
        else:
            no_key_drafts.append(entry)

    matched_keys: set[str] = set()
    items: List[Dict[str, Any]] = []
    counts = {"todo": 0, "in_progress": 0, "published": 0, "archived": 0}

    for idx, row in enumerate(topic_rows, start=1):
        raw_dir = (row.get("目录") or "").strip()
        tkey = ip_topics.extract_topic_key(raw_dir)
        linked = drafts_by_key.get(tkey, []) if tkey else []
        if tkey and linked:
            matched_keys.add(tkey)

        status_code, status_label = _derive_topic_status(row.get("状态", ""), linked)
        if status_code in ("archived", "paused", "merged"):
            counts["archived"] += 1
        else:
            counts[status_code] = counts.get(status_code, 0) + 1

        items.append(
            {
                "row_index": idx,
                "date": (row.get("日期") or "").strip(),
                "title": (row.get("标题") or "").strip(),
                "judgment": (row.get("一句话判断") or "").strip(),
                "pillar": (row.get("支柱") or "").strip(),
                "usage": (row.get("层级") or "").strip(),
                "manual_status": (row.get("状态") or "").strip(),
                "directory": raw_dir,
                "topic_key": tkey,
                "status_code": status_code,
                "status_label": status_label,
                "draft_count": sum(1 for d in linked if d["status"] == "draft"),
                "scheduled_count": sum(1 for d in linked if d["status"] == "scheduled"),
                "published_count": sum(1 for d in linked if d["status"] == "published"),
                "linked_drafts": linked,
            }
        )

    unlinked_drafts: List[Dict[str, Any]] = list(no_key_drafts)
    for tkey, dlist in drafts_by_key.items():
        if tkey not in matched_keys:
            unlinked_drafts.extend(dlist)

    # 排序：待写优先放最前，其次制作中，再已分发，最后归档/合并；同组按日期倒序，同日按登记先后
    status_order = {"todo": 0, "in_progress": 1, "published": 2, "paused": 3, "merged": 4, "archived": 5}
    items.sort(key=lambda x: (status_order.get(x["status_code"], 9), -(int(x["date"].replace("-", "")) if x["date"].replace("-", "").isdigit() else 0), int(x["row_index"])))

    return {
        "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "registry_path": str(reg_path),
        "summary": {
            "total": len(items),
            "todo": counts["todo"],
            "in_progress": counts["in_progress"],
            "published": counts["published"],
            "archived": counts["archived"],
            "unlinked_drafts_count": len(unlinked_drafts),
        },
        "items": items,
        "unlinked_drafts": unlinked_drafts,
    }
