# -*- coding: utf-8 -*-
"""通用宣发 Ego 发布完结回填：剥离待发包内文锚点、原子更新本地库并回填回读飞书台账。"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from myUtils import content_lines, daily_reconcile, preflight, publish_record
from myUtils.link_collector import (
    _is_public_dayu_url,
    _is_public_qiehao_url,
    _item_id_from_url,
)

PROJECT_DIR = Path(__file__).resolve().parents[2]
_MARKER_RE = re.compile(r"\[\[插图(\d+)\]\]")

# 绝不可冒充公开链接的各平台后台编辑/写稿/管理页特征
_NON_PUBLIC_URL_PATTERNS: Tuple[str, ...] = (
    r"mp\.dayu\.com/dashboard/article/(?:write|list)",
    r"mp\.dayu\.com/dashboard/index",
    r"om\.qq\.com/main/",
    r"baijiahao\.baidu\.com/builder/",
    r"mp\.toutiao\.com/",
    r"zhuanlan\.zhihu\.com/write",
    r"zhihu\.com/creator/",
    r"mp\.sohu\.com/",
    r"mp\.163\.com/",
    r"creator\.xiaohongshu\.com/",
)

# 通用宣发各平台公开链接域名+路径白名单（防止跨平台串填或把首页/吧列表页误当文章详情页）
_PUBLIC_PLATFORM_URL_PATTERNS: Dict[int, re.Pattern[str]] = {
    5: re.compile(r"^https?://baijiahao\.baidu\.com/s\?(?:[^#\s]*&)?id=\d+", re.IGNORECASE),
    7: re.compile(r"^https?://(?:www\.|m\.)?toutiao\.com/(?:(?:article|item)/\d+|[ia]\d+)", re.IGNORECASE),
    8: re.compile(r"^https?://(?:www\.|m\.)?sohu\.com/a/\d+_\d+", re.IGNORECASE),
    9: re.compile(r"^https?://zhuanlan\.zhihu\.com/p/\d+", re.IGNORECASE),
    10: re.compile(r"^https?://tieba\.baidu\.com/p/\d+", re.IGNORECASE),
    11: re.compile(
        r"^https?://(?:www\.|m\.)?weibo\.(?:com|cn)/(?:\d+/[A-Za-z0-9]{6,}|(?:status|detail)/\d+)",
        re.IGNORECASE,
    ),
    13: re.compile(
        r"^https?://(?:www\.|3g\.|c\.m\.)?163\.com/(?:dy|news)/article/[A-Za-z0-9_-]+",
        re.IGNORECASE,
    ),
}


def strip_inline_markers_with_hints(body: str) -> Tuple[str, List[str]]:
    """剥离待发正文中的 [[插图N]] 内部锚点，并提取前文段落末尾提示供发布说明定位。"""
    raw = (body or "").replace("\r\n", "\n")
    hints: List[str] = []
    for match in _MARKER_RE.finditer(raw):
        idx = int(match.group(1))
        before = raw[:match.start()]
        clean_before = _MARKER_RE.sub("", before).strip()
        paragraphs = [p.strip() for p in clean_before.split("\n\n") if p.strip()]
        anchor_tail = paragraphs[-1][-22:] if paragraphs else "正文开头"
        hints.append(f"插图{idx}：插在段落「…{anchor_tail}」之后")

    cleaned = _MARKER_RE.sub("", raw)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, hints


def validate_public_episode_url(ptype: int, url: str) -> str:
    """按平台类型码严格校验公开文章链接（拦截跨平台串填、创作者后台、首页与贴吧列表页）。"""
    cleaned = (url or "").strip()
    if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
        raise ValueError(f"公开链接必须以 http:// 或 https:// 开头，收到: {cleaned!r}")
    for pat in _NON_PUBLIC_URL_PATTERNS:
        if re.search(pat, cleaned, flags=re.IGNORECASE):
            raise ValueError(f"拒绝回填后台编辑/管理页地址（必须填读者可访问的公开链接）: {cleaned}")

    pname = preflight.PLATFORM_NAMES.get(ptype, f"type={ptype}")
    if ptype == 14:
        if not _is_public_dayu_url(cleaned):
            raise ValueError(f"{pname} 公开链接格式不匹配（需 mparticle.uc.cn/article.html?wm_aid=... 或公开详情页）: {cleaned}")
        return cleaned
    if ptype == 15:
        if not _is_public_qiehao_url(cleaned.split("?", 1)[0]):
            raise ValueError(f"{pname} 公开链接格式不匹配（需 https://page.om.qq.com/page/<id>）: {cleaned}")
        return cleaned.split("?", 1)[0]

    pattern = _PUBLIC_PLATFORM_URL_PATTERNS.get(ptype)
    if pattern is None:
        raise ValueError(f"通用宣发完结回填不支持平台类型码 type={ptype} ({pname})")
    if not pattern.search(cleaned):
        raise ValueError(f"链接域名或路径不属于 {pname} (type={ptype}) 的公开文章详情页: {cleaned}")
    return cleaned


def _slot_matches_platform(slot_val: str, platform_label: str) -> bool:
    """判断飞书台账 D~H 某单元格是否归属当前平台（兼容『百度贴吧：已存草稿』升级为具体吧链接，且不误伤另一吧）。"""
    val = (slot_val or "").strip()
    if not val:
        return False
    if val == platform_label or any(val.startswith(platform_label + sep) for sep in ("\n", "：", ":")):
        return True
    if "·" in platform_label and "http://" not in val and "https://" not in val:
        base_plat = platform_label.split("·", 1)[0]
        if val == base_plat or any(val.startswith(base_plat + sep) for sep in ("：", ":")):
            return True
    return False


def _merge_ledger_notes(*parts: str) -> str:
    items: List[str] = []
    for raw in parts:
        for seg in re.split(r"[；;\n]+", (raw or "").strip()):
            clean = seg.strip()
            if clean and clean not in items:
                items.append(clean)
    merged = "；".join(items)
    if "http://" in merged or "https://" in merged:
        raise ValueError("飞书台账备注列（J 列）严禁包含任何 URL 链接；公开链接只填 D~H 平台槽位")
    return merged


def _find_episode_record_for_update(
    db_path: Path, episode: str, ptype: int, tieba_kw: str, content_line: str,
) -> Optional[Dict[str, Any]]:
    norm_line = content_lines.normalize_line(content_line)
    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        if ptype == 10 and tieba_kw:
            row = conn.execute(
                """
                SELECT * FROM publish_history
                 WHERE episode = ? AND platform_type = ?
                   AND (tieba_kw = ? OR platform_name LIKE ?)
                   AND COALESCE(content_line, 'general') = ?
                 ORDER BY id DESC LIMIT 1
                """,
                (str(episode).strip(), ptype, tieba_kw, f"%{tieba_kw}%", norm_line),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT * FROM publish_history
                 WHERE episode = ? AND platform_type = ?
                   AND COALESCE(content_line, 'general') = ?
                 ORDER BY id DESC LIMIT 1
                """,
                (str(episode).strip(), ptype, norm_line),
            ).fetchone()
    return dict(row) if row else None


def _episode_anchor_date(db_path: Path, episode: str) -> str:
    with sqlite3.connect(str(db_path)) as conn:
        row = conn.execute(
            "SELECT MIN(date(COALESCE(created_at, published_at))) FROM publish_history WHERE episode = ?",
            (str(episode).strip(),),
        ).fetchone()
    if row and row[0]:
        return str(row[0])
    return date.today().isoformat()


def _lark_run(lark_bin: str, args: List[str]) -> Dict[str, Any]:
    sub_env = dict(os.environ)
    bin_dir = str(Path(lark_bin).resolve().parent)
    cur_path = sub_env.get("PATH", "")
    if bin_dir not in cur_path.split(os.pathsep):
        sub_env["PATH"] = f"{bin_dir}{os.pathsep}{cur_path}" if cur_path else bin_dir
    proc = subprocess.run(
        [lark_bin, *args, "--as", "user", "--format", "json"],
        capture_output=True, text=True, timeout=30, cwd=str(PROJECT_DIR), env=sub_env,
    )
    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"lark-cli 输出非 JSON (exit={proc.returncode}): {proc.stderr[:200]}") from exc
    if proc.returncode != 0 or not isinstance(payload, dict) or not payload.get("ok"):
        detail = payload.get("error") if isinstance(payload, dict) else None
        raise RuntimeError(f"lark-cli 执行失败 (exit={proc.returncode}): {detail or proc.stderr[:240]}")
    return payload


_USER_PREFLIGHT_ENV_PATH = Path.home() / ".config" / "omnipost" / "preflight.env"


def _read_user_preflight_env(path: Path = _USER_PREFLIGHT_ENV_PATH) -> Dict[str, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ValueError(f"配置文件不可读: {path}: {exc}") from exc
    values: Dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in {'"', "'"}:
            v = v[1:-1]
        if k:
            values[k] = v
    return values


def _resolve_feishu_ledger_target(ledger_cfg: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    if ledger_cfg is not None:
        token = str(ledger_cfg.get("spreadsheet_token") or "").strip()
        sheet_id = str(ledger_cfg.get("sheet_id") or "").strip()
    else:
        cfg = content_lines.daily_reconcile_config("general").get("feishu_ledger") or {}
        file_env = _read_user_preflight_env()
        token = (
            os.environ.get("LARK_LEDGER_SPREADSHEET_TOKEN")
            or file_env.get("LARK_LEDGER_SPREADSHEET_TOKEN")
            or str(cfg.get("spreadsheet_token") or "")
        ).strip()
        sheet_id = (
            os.environ.get("LARK_LEDGER_SHEET_ID")
            or file_env.get("LARK_LEDGER_SHEET_ID")
            or str(cfg.get("sheet_id") or "")
        ).strip()
    if not token or not sheet_id:
        raise RuntimeError("未配置通用宣发飞书台账 spreadsheet_token 或 sheet_id")
    return token, sheet_id


def write_and_verify_feishu_ledger(
    *,
    ledger_date: str,
    episode: str,
    topic: str,
    platform_label: str,
    url: str,
    ledger_note: str = "",
    ledger_cfg: Optional[Dict[str, Any]] = None,
    runner: Optional[Callable[[str, List[str]], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """按 D~H 动态槽位写入飞书台账并回读校验（J 列严禁写 URL，保留已有公式）。"""
    weekday_str = daily_reconcile.weekday_label(ledger_date)
    if ledger_note and ("http://" in ledger_note or "https://" in ledger_note):
        raise ValueError("飞书台账备注列（J 列）严禁包含任何 URL 链接；公开链接只填 D~H 平台槽位")

    token, sheet_id = _resolve_feishu_ledger_target(ledger_cfg)
    lark_bin = daily_reconcile._resolve_lark_cli() or "lark-cli"
    exec_lark = runner or _lark_run

    search_res = exec_lark(
        lark_bin,
        ["sheets", "+cells-search", "--spreadsheet-token", token, "--sheet-id", sheet_id,
         "--find", ledger_date, "--match-entire-cell", "--range", "A:A"],
    )
    matches = (search_res.get("data") or {}).get("matches") or []
    row_nums = sorted({
        int(m.group(1))
        for item in matches if isinstance(item, dict)
        for m in [re.match(r"^[A-Z]+(\d+)$", str(item.get("address") or ""))] if m
    })

    is_new_row = False
    if row_nums:
        row_num = row_nums[-1]
    else:
        is_new_row = True
        meta_res = exec_lark(
            lark_bin,
            ["sheets", "+csv-get", "--spreadsheet-token", token, "--sheet-id", sheet_id, "--range", "A1:A2"],
        )
        region = str((meta_res.get("data") or {}).get("current_region") or "A1:J1")
        end_hit = re.search(r":+[A-Z]+(\d+)$", region)
        last_used = max(2, int(end_hit.group(1)) if end_hit else 1)
        # 全量扫描 A2:A{last_used+1}，严禁只截取尾部固定窗口，避免底部预拉 >20 行空公式时误回退到第 2 行覆写历史
        col_a_res = exec_lark(
            lark_bin,
            ["sheets", "+csv-get", "--spreadsheet-token", token, "--sheet-id", sheet_id,
             "--range", f"A2:A{last_used + 1}"],
        )
        col_a_csv = str((col_a_res.get("data") or {}).get("annotated_csv") or "")
        max_filled = 1
        for line in col_a_csv.splitlines():
            m = re.match(r"^\[row=(\d+)\]\s*(.*)$", line.strip())
            if m and m.group(2).strip().strip(","):
                max_filled = max(max_filled, int(m.group(1)))
        row_num = max_filled + 1

    row_get = exec_lark(
        lark_bin,
        ["sheets", "+cells-get", "--spreadsheet-token", token, "--sheet-id", sheet_id,
         "--range", f"A{row_num}:J{row_num}", "--include", "value,formula"],
    )
    ranges = (row_get.get("data") or {}).get("ranges") or []
    row_cells = (ranges[0].get("cells") or [[]])[0] if ranges else []
    while len(row_cells) < 10:
        row_cells.append({})

    if is_new_row and any(str((row_cells[idx] or {}).get("value") or "").strip() for idx in range(0, 8)):
        raise RuntimeError(f"飞书台账新行定位冲突：第 {row_num} 行 A~H 列已有数据，拒绝覆盖历史记录")

    slot_letters = ("D", "E", "F", "G", "H")
    slot_values = [str((row_cells[idx] or {}).get("value") or "").strip() for idx in range(3, 8)]
    cell_text = f"{platform_label}\n{url}"

    # 优先原地升级同平台已有槽位，其次占首个空槽，最后才挤占其他未公开草稿槽并把被挤草稿转记 J 列
    chosen_idx: Optional[int] = None
    evicted_draft = ""
    for i, val in enumerate(slot_values):
        if _slot_matches_platform(val, platform_label):
            chosen_idx = i
            break
    if chosen_idx is None:
        for i, val in enumerate(slot_values):
            if not val:
                chosen_idx = i
                break
    if chosen_idx is None:
        for i, val in enumerate(slot_values):
            if "http://" not in val and "https://" not in val:
                chosen_idx = i
                evicted_draft = val
                break
    if chosen_idx is None:
        raise RuntimeError(f"飞书台账第 {row_num} 行（{ledger_date}）D~H 5 个槽位均已占满公开链接，拒绝溢出")

    slot_values[chosen_idx] = cell_text
    url_count = sum(1 for v in slot_values if "http://" in v or "https://" in v)

    writes: List[Dict[str, Any]] = []
    if is_new_row or not str((row_cells[0] or {}).get("value") or "").strip():
        writes.append({"range": f"A{row_num}", "cells": [[{"value": ledger_date}]]})
    if is_new_row or not str((row_cells[1] or {}).get("value") or "").strip():
        writes.append({"range": f"B{row_num}", "cells": [[{"value": weekday_str}]]})
    if is_new_row or not str((row_cells[2] or {}).get("value") or "").strip():
        clean_topic = topic if f"第{episode}期" in topic else f"河狸云：{topic}（第{episode}期）"
        writes.append({"range": f"C{row_num}", "cells": [[{"value": clean_topic}]]})

    target_col = slot_letters[chosen_idx]
    writes.append({"range": f"{target_col}{row_num}", "cells": [[{"value": cell_text}]]})

    i_cell = row_cells[8] or {}
    if not i_cell.get("formula"):
        writes.append({"range": f"I{row_num}", "cells": [[{"value": url_count}]]})

    existing_j = str((row_cells[9] or {}).get("value") or "").strip()
    merged_j = _merge_ledger_notes(existing_j, evicted_draft, ledger_note)
    if merged_j != existing_j:
        writes.append({"range": f"J{row_num}", "cells": [[{"value": merged_j}]]})

    exec_lark(
        lark_bin,
        ["sheets", "+cells-set", "--spreadsheet-token", token, "--sheet-id", sheet_id,
         "--writes", json.dumps(writes, ensure_ascii=False)],
    )

    # 真实回读核验（铁律第 2/4 条）
    verify_res = exec_lark(
        lark_bin,
        ["sheets", "+csv-get", "--spreadsheet-token", token, "--sheet-id", sheet_id,
         "--range", "A1:K1"],
    )
    verify_row = exec_lark(
        lark_bin,
        ["sheets", "+csv-get", "--spreadsheet-token", token, "--sheet-id", sheet_id,
         "--range", f"A{row_num}:K{row_num}"],
    )
    combined_csv = (
        str((verify_res.get("data") or {}).get("annotated_csv") or "")
        + "\n"
        + str((verify_row.get("data") or {}).get("annotated_csv") or "")
    )
    parsed = daily_reconcile.parse_feishu_ledger_csv(combined_csv, ledger_date)
    if not parsed.get("ok") or not parsed.get("found") or url not in combined_csv:
        raise RuntimeError(f"飞书台账回读校验失败：第 {row_num} 行未命中刚写入的链接 {url}")
    if parsed.get("note_has_url"):
        raise RuntimeError(f"飞书台账回读发现第 {row_num} 行备注列含链接，违反台账红线")

    return {
        "row_number": row_num,
        "slot": f"{target_col}{row_num}",
        "url_slot_count": parsed.get("url_slot_count", url_count),
        "ledger_date": ledger_date,
    }


def record_episode_published(
    *,
    db_path: Path,
    episode: str,
    ptype: int,
    url: str,
    title: str,
    body: str,
    topic: str,
    files: List[str],
    tieba_kw: str = "",
    content_line: str = "general",
    ledger_date: str = "",
    ledger_note: str = "",
    skip_ledger: bool = False,
    under_review: bool = False,
    force: bool = False,
    sync_draft_fn: Optional[Callable[..., None]] = None,
    ledger_writer: Callable[..., Dict[str, Any]] = write_and_verify_feishu_ledger,
) -> Dict[str, Any]:
    """一键完结 Ego 已发稿件：前置全量校验 -> 飞书台账写入回读 -> 本地库写入回读。

    under_review=True 时允许暂未拿到公开链接，记为 status='under_review'，
    跳过飞书公开链接槽位写入，待审核通过补 --url 后再升级为 published。
    """
    clean_url = validate_public_episode_url(ptype, url) if (url.strip() or not under_review) else ""
    if ptype == 10 and not tieba_kw.strip():
        raise ValueError("百度贴吧完结回填必须通过 --tieba-kw 指定吧名（如：建筑）")
    if ledger_note and ("http://" in ledger_note or "https://" in ledger_note):
        raise ValueError("飞书台账备注列（J 列）严禁包含任何 URL 链接；公开链接只填 D~H 平台槽位")

    publish_record.ensure_publish_history_schema(db_path)
    eff_date = ledger_date.strip() or _episode_anchor_date(db_path, episode)
    # 写库前先校验日期合法性，防止非法 --ledger-date 造成本地已提交而飞书抛错的双端分裂
    daily_reconcile.weekday_label(eff_date)

    base_name = preflight.PLATFORM_NAMES.get(ptype, f"平台{ptype}")
    platform_label = f"{base_name}·{tieba_kw.strip()}" if (ptype == 10 and tieba_kw.strip()) else base_name
    clean_body, _ = strip_inline_markers_with_hints(body)
    item_id = _item_id_from_url(ptype, clean_url) if clean_url else ""
    target_status = publish_record.STATUS_UNDER_REVIEW if under_review else publish_record.STATUS_PUBLISHED

    existing = _find_episode_record_for_update(db_path, episode, ptype, tieba_kw.strip(), content_line)
    preserved_published_at = ""
    if existing and str(existing.get("status") or "").strip() == publish_record.STATUS_PUBLISHED:
        old_url = str(existing.get("published_url") or "").strip()
        if old_url and old_url != clean_url and not force:
            raise ValueError(
                f"第 {episode} 期 {platform_label} 已登记公开链接 {old_url}；若确需覆盖请显式加 --force"
            )
        if old_url == clean_url:
            preserved_published_at = str(existing.get("published_at") or "").strip()
    elif existing is None and not force:
        rcfg = content_lines.daily_reconcile_config("general")
        daily_cap = int(rcfg.get("daily_random_platforms", 4)) + int(rcfg.get("daily_tieba_bars", 1))
        counts = publish_record.episode_published_counts(
            db_path, str(episode).strip(), content_line=content_line
        )
        if counts is None:
            raise publish_record.PublishRecordQueryError(f"查询第 {episode} 期已发布计数失败")
        total_published = len(counts.get("platform_types") or ()) + int(counts.get("tieba_count") or 0)
        if total_published >= daily_cap:
            raise ValueError(
                f"第 {episode} 期已满 {total_published}/{daily_cap} 篇封顶，拒绝超额补录 {platform_label}（确需覆盖请加 --force）"
            )

    # 先写远端飞书台账并回读校验，成功后才落本地 SQLite，避免台账满槽/鉴权失败时本地多出孤儿已发记录
    ledger_outcome: Optional[Dict[str, Any]] = None
    if not skip_ledger and not under_review:
        ledger_outcome = ledger_writer(
            ledger_date=eff_date,
            episode=str(episode).strip(),
            topic=topic,
            platform_label=platform_label,
            url=clean_url,
            ledger_note=ledger_note.strip(),
        )

    account_info = preflight.get_account(db_path, ptype) or {}
    account_name = str((existing or {}).get("account_name") or account_info.get("userName") or "Ego账号")

    if existing:
        history_id = int(existing["id"])
        with sqlite3.connect(str(db_path)) as conn:
            conn.execute(
                "UPDATE publish_history SET platform_name = ?, title = ?, content = ?, tieba_kw = COALESCE(?, tieba_kw) WHERE id = ?",
                (platform_label, title, clean_body, tieba_kw.strip() or None, history_id),
            )
            conn.commit()
    else:
        created_id = publish_record.create_record(
            db_path,
            platform_type=ptype,
            platform_name=platform_label,
            account_name=account_name,
            content_type="article",
            title=title,
            content=clean_body,
            files=files,
            status=publish_record.STATUS_PUBLISHING,
            episode=episode,
            topic=topic,
            tieba_kw=tieba_kw.strip() or None,
            content_line=content_line,
        )
        if not created_id:
            raise RuntimeError("创建本地 publish_history 记录失败")
        history_id = created_id

    publish_record.finish_record(
        db_path,
        history_id,
        target_status,
        published_url=clean_url or None,
        platform_item_id=item_id or None,
        error_msg=None,
        screenshot_dir="logs/screenshots",
    )
    if preserved_published_at:
        with sqlite3.connect(str(db_path)) as conn:
            conn.execute(
                "UPDATE publish_history SET published_at = ? WHERE id = ?",
                (preserved_published_at, history_id),
            )
            conn.commit()

    # 真实落库回读（铁律第 2/4 条）
    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        saved = conn.execute(
            "SELECT id, status, published_url, published_at FROM publish_history WHERE id = ?",
            (history_id,),
        ).fetchone()
    if (
        not saved
        or saved["status"] != target_status
        or (not under_review and (saved["published_url"] != clean_url or not saved["published_at"]))
    ):
        raise RuntimeError(f"本地 publish_history 回读校验未通过 (id={history_id})")

    if sync_draft_fn is not None:
        sync_draft_fn(
            episode, ptype, platform_label, title, clean_body,
            files, account_name, clean_url,
            status="published", content_line=content_line,
        )

    return {
        "history_id": history_id,
        "episode": str(episode).strip(),
        "platform_type": ptype,
        "platform_name": platform_label,
        "status": target_status,
        "published_url": clean_url,
        "published_at": str(saved["published_at"] or ""),
        "ledger": ledger_outcome,
    }


def run_record_published_cli(
    *,
    args: Any,
    db_path: Path,
    assets: Dict[str, Any],
    default_title: str,
    forbidden_platforms: Dict[int, str],
    short_form_platforms: Iterable[int],
    long_form_platforms: Iterable[int],
    sync_draft_fn: Optional[Callable[..., None]] = None,
) -> int:
    """供 publish_episode.py 调用的 --record-published 命令行处理入口。"""
    import sys

    raw_plats = [x.strip() for x in str(args.platforms or "").split(",") if x.strip() and x.strip() != "auto"]
    if len(raw_plats) != 1 or not raw_plats[0].isdigit():
        print("❌ --record-published 必须通过 --platforms 指定单个平台类型码（如 --platforms 5）", file=sys.stderr)
        return 2
    ptype = int(raw_plats[0])
    if ptype in forbidden_platforms:
        print(f"❌ 主线平台硬拦截：{forbidden_platforms[ptype]}", file=sys.stderr)
        return 2
    under_review = bool(getattr(args, "under_review", False))
    if not under_review and not str(args.url or "").strip():
        print("❌ --record-published 必须提供 --url <公开链接>（审核中暂未出链接请加 --under-review）", file=sys.stderr)
        return 2
    platform_title = (
        assets["short_title"]
        if ptype in set(short_form_platforms)
        else assets["title_by_platform"].get(ptype, default_title)
    )
    raw_body = (
        assets["long_body_by_platform"].get(ptype, assets["long_body"])
        if ptype in set(long_form_platforms)
        else assets["short_body"]
    )
    try:
        done = record_episode_published(
            db_path=db_path,
            episode=args.episode,
            ptype=ptype,
            url=str(args.url).strip(),
            title=platform_title,
            body=raw_body,
            topic=assets["topic"],
            files=assets["gallery"],
            tieba_kw=args.tieba_kw,
            content_line=args.content_line,
            ledger_date=args.ledger_date,
            ledger_note=args.ledger_note,
            skip_ledger=args.no_ledger,
            under_review=under_review,
            force=bool(getattr(args, "force", False)),
            sync_draft_fn=sync_draft_fn,
        )
    except ValueError as exc:
        print(f"❌ 参数或链接校验未通过: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"❌ 完结回填失败: {exc}", file=sys.stderr)
        return 1
    ledger_info = done.get("ledger")
    if under_review:
        ledger_msg = "；审核中暂未写飞书公开链接槽位"
    elif ledger_info:
        ledger_msg = f"；飞书台账已写入并回读核验（槽位 {ledger_info['slot']}，当日共 {ledger_info['url_slot_count']} 链接）"
    else:
        ledger_msg = "；已跳过飞书台账（--no-ledger）"
    print(
        f"✅ 第 {done['episode']} 期 {done['platform_name']} 已登记为 {done['status']} "
        f"(id={done['history_id']}, published_at={done['published_at']}){ledger_msg}"
    )
    return 0
