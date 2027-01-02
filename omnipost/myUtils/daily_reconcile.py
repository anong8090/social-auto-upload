# -*- coding: utf-8 -*-
"""每日双线发稿对账与已绑账号选台容量核验（纯领域逻辑层）。

所有配额、工作日规则、候选池与台账地址均从 content_lines.json 声明式读取，不写死平台与数量。
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from myUtils import content_lines, preflight, publish_record

PROJECT_DIR = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"

WEEKDAY_NAMES = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_ROW_PREFIX_RE = re.compile(r"^\[row=(\d+)\]\s*(.*)$", re.DOTALL)
_CELL_ROW_RE = re.compile(r"^[A-Z]+(\d+)$")
_EXPLICIT_PUB_DATE_RE = re.compile(
    r"(?:已发布|已发表)\s*[（(]\s*(\d{4}-\d{2}-\d{2})|(\d{4}-\d{2}-\d{2})(?:\s+\d{1,2}:\d{2})?\s*首发"
)
_RETIRED_IP_MARKERS = ("已合并", "已删除", "作废")


def weekday_label(target_date: str) -> str:
    return WEEKDAY_NAMES[date.fromisoformat(target_date).weekday()]


def _validate_cookie_json(cookie_path: Path) -> Tuple[bool, str]:
    try:
        payload = json.loads(cookie_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, f"cookie 文件 JSON 解析失败 ({cookie_path.name}): {type(exc).__name__}"
    if not isinstance(payload, dict):
        return False, f"cookie 文件顶层不是对象: {cookie_path.name}"
    cookies, origins = payload.get("cookies"), payload.get("origins")
    if not ((isinstance(cookies, list) and cookies) or (isinstance(origins, list) and origins)):
        return False, f"cookie 文件无有效登录凭据项: {cookie_path.name}"
    return True, "ok"


def check_bound_accounts_and_capacity(db_path: Path, base_dir: Path) -> Dict[str, Any]:
    """只检查 user_info 已启用账号的凭据完整性，并按声明式配额核对通用选台容量。"""
    general_cfg = content_lines.daily_reconcile_config("general")
    daily_random = int(general_cfg["daily_random_platforms"])
    daily_tieba = int(general_cfg["daily_tieba_bars"])
    candidate_platforms = tuple(int(p) for p in general_cfg["candidate_platforms"])
    tieba_platform = int(general_cfg["tieba_platform"])

    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, type, userName, filePath, status "
            "FROM user_info WHERE status = 1 ORDER BY type ASC, id DESC"
        ).fetchall()

    seen_types: set[int] = set()
    bound_types: List[int] = []
    for row in rows:
        ptype = int(row["type"])
        if ptype not in seen_types:
            seen_types.add(ptype)
            bound_types.append(ptype)

    results: List[Dict[str, Any]] = []
    for ptype in bound_types:
        ok, reason, account = preflight.check_account_file(db_path, base_dir, ptype)
        cookie_path: Optional[Path] = None
        if ok and account:
            cookie_path = preflight.resolve_cookie_path(base_dir, str(account.get("filePath") or ""))
            ok, reason = _validate_cookie_json(cookie_path)
        results.append({
            "platform_type": ptype,
            "platform_name": preflight.PLATFORM_NAMES.get(ptype, f"平台{ptype}"),
            "ok": ok, "reason": reason,
            "account": (account or {}).get("userName"),
            "cookie_path": str(cookie_path) if cookie_path else None,
        })

    healthy_types = {r["platform_type"] for r in results if r["ok"]}
    available_random = [p for p in candidate_platforms if p in healthy_types]
    tieba_ready = (daily_tieba <= 0) or (tieba_platform in healthy_types)

    capacity_issues: List[str] = []
    if len(available_random) < daily_random:
        names = "、".join(preflight.PLATFORM_NAMES.get(p, str(p)) for p in available_random) or "无"
        capacity_issues.append(
            f"通用随机选台可用账号仅 {len(available_random)} 个（{names}），不足每日配额 {daily_random} 个"
        )
    if not tieba_ready and not any(r["platform_type"] == tieba_platform and not r["ok"] for r in results):
        tname = preflight.PLATFORM_NAMES.get(tieba_platform, f"平台{tieba_platform}")
        capacity_issues.append(f"{tname}（每日必发 {daily_tieba} 吧）未绑定有效账号")

    return {
        "results": results, "available_random_platforms": available_random,
        "required_random_platforms": daily_random, "tieba_ready": tieba_ready,
        "required_tieba_bars": daily_tieba, "capacity_issues": capacity_issues,
    }


def _resolve_lark_cli() -> Optional[str]:
    found = shutil.which("lark-cli")
    if found:
        return found
    for candidate in (
        Path.home() / ".local" / "bin" / "lark-cli",
        Path("/opt/homebrew/bin/lark-cli"),
        Path("/usr/local/bin/lark-cli"),
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _run_lark_json(lark_bin: str, sub_args: List[str]) -> Tuple[Optional[Dict[str, Any]], str]:
    sub_env = dict(os.environ)
    bin_dir = str(Path(lark_bin).resolve().parent)
    cur_path = sub_env.get("PATH", "")
    if bin_dir not in cur_path.split(os.pathsep):
        sub_env["PATH"] = f"{bin_dir}{os.pathsep}{cur_path}" if cur_path else bin_dir
    try:
        proc = subprocess.run(
            [lark_bin, *sub_args, "--as", "user", "--format", "json"],
            capture_output=True, text=True, timeout=30, cwd=str(PROJECT_DIR), env=sub_env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"lark-cli 调用异常: {type(exc).__name__}"
    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        snippet = ((proc.stderr or "") + " " + (proc.stdout or "")).strip()[:200]
        return None, f"lark-cli 输出非 JSON (exit={proc.returncode}): {snippet}"
    if proc.returncode != 0 or not isinstance(payload, dict) or not payload.get("ok"):
        err_detail = payload.get("error") if isinstance(payload, dict) else None
        reason = str(err_detail or (proc.stderr or "").strip() or "未知错误")[:240]
        return None, f"lark-cli 返回失败 (exit={proc.returncode}): {reason}"
    return payload, ""


def parse_feishu_ledger_csv(annotated_csv: str, target_date: str) -> Dict[str, Any]:
    """解析 lark-cli sheets +csv-get 的 annotated_csv（兼容单元格内多行换行）。"""
    reader = csv.reader(io.StringIO(annotated_csv or ""))
    header_map: Dict[str, int] = {}
    platform_cols: List[int] = []
    matched_rows: List[Dict[str, Any]] = []

    for raw_row in reader:
        if not raw_row:
            continue
        row_num: Optional[int] = None
        hit = _ROW_PREFIX_RE.match(raw_row[0].strip())
        if hit:
            row_num = int(hit.group(1))
            cells = [hit.group(2).strip(), *(c.strip() for c in raw_row[1:])]
        else:
            cells = [c.strip() for c in raw_row]
        if not any(cells):
            continue

        if not header_map and (cells[0] == "日期" or row_num == 1):
            for idx, col_name in enumerate(cells):
                if not col_name:
                    continue
                if col_name.startswith("平台"):
                    platform_cols.append(idx)
                elif col_name.startswith("备注"):
                    header_map["备注"] = idx
                else:
                    header_map[col_name] = idx
            continue
        if not header_map:
            continue

        date_idx = header_map.get("日期", 0)
        row_date = cells[date_idx] if date_idx < len(cells) else ""
        if row_date != target_date:
            continue

        topic_idx, done_idx, note_idx = header_map.get("今日主题"), header_map.get("完成数"), header_map.get("备注")
        url_slots = draft_slots = 0
        for idx in platform_cols:
            val = cells[idx] if idx < len(cells) else ""
            if "http://" in val or "https://" in val:
                url_slots += 1
            elif "草稿" in val:
                draft_slots += 1

        completed_raw = cells[done_idx] if (done_idx is not None and done_idx < len(cells)) else ""
        completed_count: Optional[int] = None
        if completed_raw:
            try:
                completed_count = int(float(completed_raw))
            except ValueError:
                completed_count = None

        note_text = cells[note_idx] if (note_idx is not None and note_idx < len(cells)) else ""
        matched_rows.append({
            "row_number": row_num, "date": row_date,
            "topic": cells[topic_idx] if (topic_idx is not None and topic_idx < len(cells)) else "",
            "url_slot_count": url_slots, "draft_slot_count": draft_slots,
            "completed_count": completed_count, "note": note_text,
            "note_has_url": ("http://" in note_text or "https://" in note_text),
        })

    if not header_map:
        return {"ok": False, "error": "飞书台账表头解析失败（未找到「日期」表头行）"}
    if not platform_cols:
        return {"ok": False, "error": "飞书台账表头缺少「平台 1..N」列"}
    if not matched_rows:
        return {
            "ok": True, "found": False, "duplicate_rows": False,
            "url_slot_count": 0, "draft_slot_count": 0, "completed_count": 0,
            "topic": "", "note": "", "note_has_url": False, "row_number": None,
        }
    return {"ok": True, "found": True, "duplicate_rows": len(matched_rows) > 1, **matched_rows[-1]}


def read_feishu_general_ledger(
    target_date: str, ledger_cfg: Dict[str, Any], *, env_values: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """用 +cells-search 精准定位日期行号，只读取表头行与目标行，避免全表拉取随行数增长截断。"""
    file_values = env_values or {}
    token = (
        os.environ.get("LARK_LEDGER_SPREADSHEET_TOKEN")
        or file_values.get("LARK_LEDGER_SPREADSHEET_TOKEN")
        or str(ledger_cfg.get("spreadsheet_token") or "")
    ).strip()
    sheet_id = (
        os.environ.get("LARK_LEDGER_SHEET_ID")
        or file_values.get("LARK_LEDGER_SHEET_ID")
        or str(ledger_cfg.get("sheet_id") or "")
    ).strip()
    url = (
        os.environ.get("LARK_LEDGER_URL")
        or file_values.get("LARK_LEDGER_URL")
        or str(ledger_cfg.get("url") or "")
    ).strip()
    if not url and token:
        url = f"https://my.feishu.cn/sheets/{token}" + (f"?sheet={sheet_id}" if sheet_id else "")
    if not token or not sheet_id:
        return {"ok": False, "url": url, "error": "未配置通用宣发飞书台账 spreadsheet_token 或 sheet_id"}

    lark_bin = _resolve_lark_cli()
    if not lark_bin:
        return {"ok": False, "url": url, "error": "未找到 lark-cli 可执行文件，无法核对飞书台账"}

    header_res, err = _run_lark_json(
        lark_bin, ["sheets", "+csv-get", "--spreadsheet-token", token, "--sheet-id", sheet_id, "--range", "A1:K1"]
    )
    if err or not header_res:
        return {"ok": False, "url": url, "error": err}
    header_csv = str((header_res.get("data") or {}).get("annotated_csv") or "")

    search_res, err = _run_lark_json(
        lark_bin,
        ["sheets", "+cells-search", "--spreadsheet-token", token, "--sheet-id", sheet_id,
         "--find", target_date, "--match-entire-cell", "--range", "A:A"],
    )
    if err or not search_res:
        return {"ok": False, "url": url, "error": err}
    matches = (search_res.get("data") or {}).get("matches") or []
    row_nums = sorted({
        int(m.group(1))
        for item in matches if isinstance(item, dict)
        for m in [_CELL_ROW_RE.match(str(item.get("address") or ""))] if m
    })
    if not row_nums:
        parsed = parse_feishu_ledger_csv(header_csv, target_date)
        parsed["url"] = url
        return parsed

    csv_chunks = [header_csv]
    for rnum in row_nums:
        row_res, err = _run_lark_json(
            lark_bin,
            ["sheets", "+csv-get", "--spreadsheet-token", token, "--sheet-id", sheet_id, "--range", f"A{rnum}:K{rnum}"],
        )
        if err or not row_res:
            return {"ok": False, "url": url, "error": err}
        csv_chunks.append(str((row_res.get("data") or {}).get("annotated_csv") or ""))

    parsed = parse_feishu_ledger_csv("\n".join(csv_chunks), target_date)
    parsed["url"] = url
    return parsed


def _load_target_date_general_rows(db_path: Path, target_date: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """以首次立项日为期数锚点加载该期全部终态记录，保证次日补发草稿归回原期且不污染次日。"""
    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        all_rows = conn.execute(
            """
            SELECT id, platform_type, platform_name, status, published_url,
                   episode, topic, title, tieba_kw, content_line, error_msg,
                   created_at, published_at
              FROM publish_history
             WHERE (
                 TRIM(COALESCE(episode, '')) != ''
                 AND episode IN (
                     SELECT episode FROM publish_history
                      WHERE TRIM(COALESCE(episode, '')) != ''
                      GROUP BY episode
                     HAVING MIN(date(COALESCE(created_at, published_at))) = ?
                 )
             ) OR (
                 TRIM(COALESCE(episode, '')) = ''
                 AND date(COALESCE(created_at, published_at)) = ?
             )
             ORDER BY id ASC
            """,
            (target_date, target_date),
        ).fetchall()

    general_rows: List[Dict[str, Any]] = []
    unknown_line_rows: List[str] = []
    for row in all_rows:
        group = content_lines.line_group(row["content_line"])
        if group in ("general", "product"):
            general_rows.append(dict(row))
        elif group == "":
            unknown_line_rows.append(f"id={row['id']}({row['content_line']})")
    return general_rows, unknown_line_rows


def reconcile_general_line(
    db_path: Path, target_date: str,
    *, ledger_reader: Callable[[str, Dict[str, Any]], Dict[str, Any]] = read_feishu_general_ledger,
) -> Dict[str, Any]:
    """核对通用宣发线昨日所属期数入库状态与飞书台账回填一致性。"""
    cfg = content_lines.daily_reconcile_config("general")
    daily_target = int(cfg["daily_random_platforms"]) + int(cfg["daily_tieba_bars"])
    workdays_only = bool(cfg["workdays_only"])
    tieba_platform = int(cfg["tieba_platform"])
    is_workday = date.fromisoformat(target_date).weekday() < 5

    general_rows, unknown_line_rows = _load_target_date_general_rows(db_path, target_date)

    def _slot_key(item: Dict[str, Any]) -> Tuple[str, int, str]:
        ep = str(item.get("episode") or "").strip()
        ptype = int(item.get("platform_type") or 0)
        bar = str(item.get("tieba_kw") or item.get("platform_name") or "").strip() if ptype == tieba_platform else ""
        return (ep, ptype, bar)

    published_by_key: Dict[Tuple[str, int, str], Dict[str, Any]] = {}
    missing_url_platforms: List[str] = []
    episodes: List[str] = []
    for item in general_rows:
        ep = str(item.get("episode") or "").strip()
        if ep and ep not in episodes:
            episodes.append(ep)
        norm_status = publish_record.normalize_status(item.get("status"))
        item["_norm_status"] = norm_status
        if norm_status == publish_record.STATUS_PUBLISHED:
            published_by_key[_slot_key(item)] = item
            if not str(item.get("published_url") or "").strip():
                missing_url_platforms.append(str(item.get("platform_name") or item.get("platform_type")))

    published_items = list(published_by_key.values())
    published_count = len(published_items)
    stuck_drafts: List[str] = []
    raw_failures: List[str] = []
    seen_drafts: set[Tuple[str, int, str]] = set()
    seen_fails: set[Tuple[str, int, str]] = set()

    for item in general_rows:
        key = _slot_key(item)
        if key in published_by_key:
            continue
        norm_status = item["_norm_status"]
        pname = str(item.get("platform_name") or preflight.PLATFORM_NAMES.get(int(item["platform_type"]), ""))
        if norm_status in (
            publish_record.STATUS_DRAFT, publish_record.STATUS_PREVIEW,
            publish_record.STATUS_PUBLISHING, publish_record.STATUS_PENDING,
        ) and key not in seen_drafts:
            seen_drafts.add(key)
            stuck_drafts.append(f"{pname}({norm_status})")
        elif norm_status == publish_record.STATUS_FAILED and key not in seen_fails:
            seen_fails.add(key)
            raw_failures.append(pname)

    quota_met = published_count >= daily_target
    replaced_failures = raw_failures if quota_met else []
    unresolved_failures = [] if quota_met else raw_failures

    ledger = ledger_reader(target_date, cfg.get("feishu_ledger") or {})
    expect_publish = (not workdays_only) or is_workday or bool(general_rows) or bool(ledger.get("found"))

    issues: List[str] = []
    if unknown_line_rows:
        issues.append(f"通用宣发发现未知 content_line 记录：{', '.join(unknown_line_rows[:5])}")
    if expect_publish:
        if published_count < daily_target:
            parts = [f"本地已公开 {published_count}/{daily_target} 篇" + (f"（第 {'/'.join(episodes)} 期）" if episodes else "")]
            if stuck_drafts:
                parts.append(f"卡在草稿/代填未转公开：{'、'.join(stuck_drafts)}")
            if unresolved_failures:
                parts.append(f"发布失败未补：{'、'.join(unresolved_failures)}")
            if ledger.get("ok") and ledger.get("found") and int(ledger.get("url_slot_count") or 0) >= daily_target:
                parts.append(f"飞书台账已填 {ledger['url_slot_count']} 个链接（请将本地 OmniPost 草稿状态同步为 published）")
            issues.append("通用宣发未满配额：" + "；".join(parts))
        if missing_url_platforms:
            issues.append(f"通用宣发本地已标 published 但缺少公开链接：{'、'.join(missing_url_platforms)}")

    if not ledger.get("ok"):
        issues.append(f"通用宣发飞书台账核对失败：{ledger.get('error')}")
    else:
        if ledger.get("duplicate_rows"):
            issues.append(f"通用宣发飞书台账存在重复日期行：{target_date}")
        if ledger.get("note_has_url"):
            issues.append(f"通用宣发飞书台账备注列违规含链接（链接须填平台槽位列）：{target_date}")
        if published_count > 0 and not ledger.get("found"):
            issues.append(f"通用宣发飞书台账漏回填：本地已公开 {published_count} 篇，台账缺少 {target_date} 行（{ledger.get('url')}）")
        elif ledger.get("found"):
            expected_slots = min(published_count, daily_target)
            url_slots = int(ledger.get("url_slot_count") or 0)
            done_val = ledger.get("completed_count")
            effective_done = url_slots if done_val is None else int(done_val)
            if effective_done > url_slots:
                issues.append(f"通用宣发飞书台账完成数虚高：完成数记 {effective_done}，但公开链接槽仅 {url_slots} 个")
            if published_count > 0 and (url_slots < expected_slots or effective_done < expected_slots):
                issues.append(
                    f"通用宣发飞书台账未回填完整：本地公开 {published_count} 篇，"
                    f"台账链接槽 {url_slots} 个、完成数 {effective_done}（{ledger.get('url')}）"
                )
            elif published_count == 0 and (url_slots > 0 or effective_done > 0):
                issues.append(f"通用宣发数据不一致：飞书台账已记 {effective_done} 篇，但本地 OmniPost 为 0 篇")

    rest_day = (not expect_publish) and published_count == 0
    if rest_day:
        brief = "休更日（0 篇，符合工作日排期）"
    else:
        ep_tag = f"（第 {'/'.join(episodes)} 期）" if episodes else ""
        ledger_tag = (
            f"台账 {ledger.get('url_slot_count', 0)}/{daily_target} 已同步"
            if (ledger.get("ok") and ledger.get("found"))
            else ("台账未回填" if ledger.get("ok") else "台账核对失败")
        )
        brief = f"{'✅' if not issues else '⚠️'} 公开 {published_count}/{daily_target} 篇{ep_tag}｜{ledger_tag}"
        if stuck_drafts:
            brief += f"｜待转公开：{'、'.join(stuck_drafts)}"

    return {
        "date": target_date, "is_workday": is_workday, "expect_publish": expect_publish,
        "rest_day": rest_day, "daily_target": daily_target, "episodes": episodes,
        "published_count": published_count,
        "published_platforms": [str(r.get("platform_name") or "") for r in published_items],
        "stuck_drafts": stuck_drafts, "unresolved_failures": unresolved_failures,
        "replaced_failures": replaced_failures, "missing_url_platforms": missing_url_platforms,
        "ledger": ledger, "quota_met": quota_met, "issues": issues, "brief": brief,
    }


def _explicit_first_publish_dates(row: Dict[str, str]) -> set[str]:
    combined = f"{row.get('状态', '')}；{row.get('平台链接', '')}"
    return {m.group(1) or m.group(2) for m in _EXPLICIT_PUB_DATE_RE.finditer(combined)}


def _top_dir_segment(raw_dir: str, material_root: Optional[Path]) -> str:
    cleaned = raw_dir.strip().strip("/")
    if not cleaned:
        return ""
    if material_root:
        root_name = material_root.name
        if cleaned.startswith(root_name + "/"):
            cleaned = cleaned[len(root_name) + 1:]
    parts = Path(cleaned).parts
    return parts[0] if parts else ""


def reconcile_personal_line(db_path: Path, project_dir: Path, target_date: str) -> Dict[str, Any]:
    """核对个人 IP 线昨日发布情况、待发草稿与素材目录登记。"""
    import sys as _sys
    if str(SCRIPTS_DIR) not in _sys.path:
        _sys.path.insert(0, str(SCRIPTS_DIR))
    import ip_sequence_status

    cfg = content_lines.daily_reconcile_config("personal")
    daily_target = int(cfg["daily_target"])
    expect_publish = (not bool(cfg["workdays_only"])) or (date.fromisoformat(target_date).weekday() < 5)

    registry_rel = str(cfg.get("registry_path") or "")
    registry_path = Path(registry_rel) if Path(registry_rel).is_absolute() else project_dir / registry_rel
    if not registry_path.is_file():
        return {
            "date": target_date, "daily_target": daily_target, "expect_publish": expect_publish,
            "published_count": 0, "published_titles": [], "draft_titles": [], "unregistered_dirs": [],
            "issues": [f"个人 IP 选题台账不存在或不可读：{registry_path}"], "brief": "⚠️ 选题台账不可读",
        }
    try:
        rows = ip_sequence_status._parse_table(registry_path, ip_sequence_status.REGISTRY_HEADER)
    except OSError as exc:
        return {
            "date": target_date, "daily_target": daily_target, "expect_publish": expect_publish,
            "published_count": 0, "published_titles": [], "draft_titles": [], "unregistered_dirs": [],
            "issues": [f"个人 IP 选题台账读取失败：{exc}"], "brief": "⚠️ 选题台账读取失败",
        }

    ip_root_rel = str(content_lines.get_content_line("personal").get("ip_material_root") or "")
    material_root = (Path(ip_root_rel) if Path(ip_root_rel).is_absolute() else project_dir / ip_root_rel) if ip_root_rel else None

    same_day_published: List[str] = []
    cross_day_published: List[str] = []
    draft_titles: List[str] = []
    registered_dirs: set[str] = set()
    for row in rows:
        top_seg = _top_dir_segment(row.get("目录", ""), material_root)
        if top_seg:
            registered_dirs.add(top_seg)
        status = row.get("状态", "")
        if any(marker in status for marker in _RETIRED_IP_MARKERS):
            continue
        title = row.get("标题", "").strip() or top_seg or "未命名选题"
        row_date = row.get("日期", "").strip()
        pub_dates = _explicit_first_publish_dates(row)

        if row_date == target_date:
            if ("已发布" in status or "已发表" in status) and (not pub_dates or target_date in pub_dates):
                same_day_published.append(title)
            elif not pub_dates:
                draft_titles.append(title)
        elif target_date in pub_dates:
            cross_day_published.append(title)

    published_titles: List[str] = [*same_day_published, *cross_day_published]

    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        db_rows = conn.execute(
            "SELECT title, status, content_line FROM publish_history "
            "WHERE date(COALESCE(published_at, created_at)) = ?",
            (target_date,),
        ).fetchall()
    for row in db_rows:
        if content_lines.line_group(row["content_line"]) != "personal":
            continue
        norm_status = publish_record.normalize_status(row["status"])
        title = str(row["title"] or "未命名个人IP稿").strip()
        if norm_status == publish_record.STATUS_PUBLISHED and title not in published_titles:
            published_titles.append(title)
        elif norm_status in (publish_record.STATUS_DRAFT, publish_record.STATUS_PREVIEW) and title not in draft_titles:
            draft_titles.append(title)

    unregistered_dirs: List[str] = []
    if material_root and material_root.is_dir():
        for day_dir in ip_sequence_status._iter_day_dirs(material_root):
            if day_dir.name.startswith(target_date) and day_dir.name not in registered_dirs:
                unregistered_dirs.append(day_dir.name)

    issues: List[str] = []
    if unregistered_dirs:
        issues.append(f"个人 IP 素材目录未登记到 PERSONAL_IP_TOPICS.md：{'、'.join(unregistered_dirs)}")
    try:
        from myUtils import ip_report
        ref_dt = datetime.strptime(f"{target_date} 23:59:59", "%Y-%m-%d %H:%M:%S")
        for warn in ip_report.check_personal_cadence(db_path, mode="audit", now=ref_dt):
            issues.append(f"个人 IP 控频提醒：{warn}")
    except Exception as exc:
        issues.append(f"个人 IP 控频核验异常：{exc}")

    published_count = len(published_titles)
    if expect_publish and published_count < daily_target:
        if draft_titles:
            preview_names = "、".join(f"《{t[:18]}》" for t in draft_titles[:3])
            issues.append(f"个人 IP 昨日未公开发布（有 {len(draft_titles)} 篇草稿待发：{preview_names}）")
        else:
            issues.append(f"个人 IP 昨日无发布记录（目标每日 {daily_target} 条）")

    if not expect_publish and published_count == 0:
        brief = "休更日（0 条）"
    else:
        sample = f"（《{published_titles[0][:16]}》等）" if published_titles else ""
        brief = f"{'✅' if not issues else '⚠️'} 已发布 {published_count} 项{sample}"
        if draft_titles and published_count < daily_target:
            brief += f"｜待发草稿 {len(draft_titles)} 篇"

    return {
        "date": target_date, "daily_target": daily_target, "expect_publish": expect_publish,
        "published_count": published_count, "published_titles": published_titles,
        "draft_titles": draft_titles, "unregistered_dirs": unregistered_dirs,
        "issues": issues, "brief": brief,
    }


def build_reconcile_report(
    *, reconcile_date: str, account_check: Dict[str, Any],
    general_report: Optional[Dict[str, Any]], personal_report: Optional[Dict[str, Any]],
    error_reason: str = "", streak: int = 1, escalation_after_days: int = 2,
) -> Tuple[str, List[str]]:
    """生成极简可读的对账与异常清单。返回 (报告全文, 待处理问题列表)。"""
    results = account_check.get("results") or []
    failed_accounts = [r for r in results if not r.get("ok")]
    capacity_issues = list(account_check.get("capacity_issues") or [])

    action_items: List[str] = []
    if error_reason:
        action_items.append(f"巡检运行故障：{error_reason}")
    for item in failed_accounts:
        action_items.append(
            f"已绑账号凭据异常：{item['platform_name']}（{item.get('account') or '未知'}）— {item.get('reason')}"
        )
    action_items.extend(capacity_issues)
    if general_report:
        action_items.extend(general_report.get("issues") or [])
    if personal_report:
        action_items.extend(personal_report.get("issues") or [])

    wday = weekday_label(reconcile_date)
    ok_accounts = sum(1 for r in results if r.get("ok"))
    avail_random = len(account_check.get("available_random_platforms") or [])
    req_random = account_check.get("required_random_platforms", 4)
    tieba_tag = "贴吧就绪" if account_check.get("tieba_ready", True) else "贴吧未就绪"
    acc_icon = "✅" if (not failed_accounts and not capacity_issues) else "⚠️"
    account_brief = (
        f"{acc_icon} 已启用 {ok_accounts}/{len(results)} 个平台配置"
        f"（通用可选 {avail_random}≥{req_random}，{tieba_tag}；在线登录态由 Ego 维护）"
    )

    header = (
        f"⚠️ 自媒体每日对账预警（核对：{reconcile_date} {wday}）"
        if action_items
        else f"✅ 自媒体每日对账正常（核对：{reconcile_date} {wday}）"
    )
    lines = [
        header, "",
        f"- 通用宣发：{general_report['brief'] if general_report else '⚠️ 未执行对账'}",
        f"- 个人 IP：{personal_report['brief'] if personal_report else '⚠️ 未执行对账'}",
        f"- 账号状态：{account_brief}",
    ]
    if action_items:
        lines.extend(["", "待处理："])
        for idx, issue in enumerate(action_items, 1):
            lines.append(f"{idx}. {issue}")
        if streak >= escalation_after_days:
            lines.append(f"（注：同一问题已连续 {streak} 天未解决）")
    return "\n".join(lines), action_items
