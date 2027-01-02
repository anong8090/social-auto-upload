# -*- coding: utf-8 -*-
"""个人 IP 三平台（小红书 / 微信公众号 / X）运营报告聚合、控频核验与诊断生成层。

铁律约束：
- 所有阈值、目标频次与默认账号标识全部从 `content_lines.json` 的 `personal.operating_report` 读取；
- 报告中的每个指标、效率条宽度（`score`）、诊断实测证据均由 SQLite 实时快照动态算出，样本为空时明示『样本不足』，零硬编码数字冒充实测。
"""
from __future__ import annotations

import json
import sqlite3
import statistics
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from myUtils import content_lines, effect_stats, ip_topics
from myUtils.ip_report_parsers import (
    parse_wechat_mp_home_text,
    parse_x_live_payload,
    parse_xhs_creator_home_text,
    parse_xhs_notes_table_rows,
)
from myUtils.ip_report_store import (
    IP_PLATFORMS,
    PLATFORM_WECHAT,
    PLATFORM_X,
    PLATFORM_XHS,
    decode_json_dict,
    ensure_ip_report_schema,
    finish_report_run,
    ingest_x_csv_files,
    merge_x_live_items,
    start_report_run,
    upsert_account_snapshot,
)

__all__ = [
    "IP_PLATFORMS",
    "PLATFORM_WECHAT",
    "PLATFORM_X",
    "PLATFORM_XHS",
    "build_ip_operating_report",
    "check_personal_cadence",
    "ensure_ip_report_schema",
    "finish_report_run",
    "ingest_x_csv_files",
    "merge_x_live_items",
    "parse_wechat_mp_home_text",
    "parse_x_live_payload",
    "parse_xhs_creator_home_text",
    "parse_xhs_notes_table_rows",
    "render_ip_report_markdown",
    "start_report_run",
    "upsert_account_snapshot",
]


def _median_int(values: Sequence[int]) -> float:
    return round(float(statistics.median(values)), 1) if values else 0.0


def _mean_num(values: Sequence[float]) -> float:
    return round(float(statistics.mean(values)), 1) if values else 0.0


def _norm_score(value: float, ceiling: float) -> int:
    if value <= 0 or ceiling <= 0:
        return 4
    return max(5, min(100, int(round(value / ceiling * 96.0))))


def _connect_readonly(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def check_personal_cadence(
    db_path: Path,
    *,
    platforms: Sequence[int] = IP_PLATFORMS,
    title: str = "",
    mode: str = "pre_publish",
    now: Optional[datetime] = None,
) -> List[str]:
    """机械检查个人 IP 三端发布节奏与标题字数甜区。

    mode:
      - 'pre_publish': 拟新发/补录前检查（排除同名自身记录后，比较距上一篇间隔与周累计）；
      - 'audit': 事后对账检查（只检查窗口内已发相邻两篇之间的实际间隔与周超额，不在发布日误报）。
    """
    if not Path(db_path).is_file():
        return []
    cfg = content_lines.operating_report_config("personal")
    targets = cfg["targets"]
    now_dt = now or datetime.now()
    d_7_ago = (now_dt.date() - timedelta(days=6)).isoformat()
    norm_self = effect_stats.normalize_title(title) if title else ""
    warnings: List[str] = []

    with _connect_readonly(Path(db_path)) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for ptype in platforms:
            recent_times: List[datetime] = []
            if "effect_snapshots" in tables:
                for row in conn.execute(
                    "SELECT title, published_at, note FROM effect_snapshots WHERE platform_type=? AND snapshot_slot='latest'",
                    (int(ptype),),
                ):
                    if "后台标记已删除" in str(row["note"] or ""):
                        continue
                    if norm_self and effect_stats.normalize_title(str(row["title"] or "")) == norm_self:
                        continue
                    dt = effect_stats.parse_timestamp(row["published_at"])
                    if dt and dt.date().isoformat() <= now_dt.date().isoformat():
                        recent_times.append(dt)
            if "publish_history" in tables:
                for row in conn.execute(
                    "SELECT title, published_at, created_at FROM publish_history WHERE platform_type=? AND status IN ('published','under_review')",
                    (int(ptype),),
                ):
                    if norm_self and effect_stats.normalize_title(str(row["title"] or "")) == norm_self:
                        continue
                    dt = effect_stats.parse_timestamp(row["published_at"] or row["created_at"])
                    if dt and dt.date().isoformat() <= now_dt.date().isoformat():
                        recent_times.append(dt)

            dedup_all = sorted({dt.strftime("%Y-%m-%d %H:%M"): dt for dt in recent_times}.values())
            dedup_7d = [dt for dt in dedup_all if dt.date().isoformat() >= d_7_ago]

            if ptype == PLATFORM_XHS:
                max_wk = int(targets["xhs_weekly_max_posts"])
                min_gap_h = float(targets["xhs_min_interval_hours"])
                if mode == "audit":
                    if len(dedup_7d) > max_wk:
                        warnings.append(
                            f"小红书近 7 日已发 {len(dedup_7d)} 篇（超出周上限 {max_wk} 篇）"
                        )
                    for idx in range(1, len(dedup_all)):
                        if dedup_all[idx].date().isoformat() < d_7_ago:
                            continue
                        gap_h = round((dedup_all[idx] - dedup_all[idx - 1]).total_seconds() / 3600.0, 1)
                        if 0 <= gap_h < min_gap_h:
                            warnings.append(
                                f"小红书相邻两篇间隔仅 {gap_h}h（低于安全间隔 {int(min_gap_h)}h）"
                            )
                            break
                else:
                    if len(dedup_7d) >= max_wk:
                        warnings.append(
                            f"小红书近 7 日已发 {len(dedup_7d)} 篇（已达周上限 {max_wk} 篇），继续连发易触发高频挤压降权"
                        )
                    if dedup_all:
                        gap_h = round((now_dt - dedup_all[-1]).total_seconds() / 3600.0, 1)
                        if 0 <= gap_h < min_gap_h:
                            warnings.append(
                                f"小红书距上一篇仅 {gap_h}h（低于安全间隔 {int(min_gap_h)}h），建议压后排期防限频"
                            )
            elif ptype == PLATFORM_WECHAT:
                wk_target = int(targets["wechat_weekly_target_posts"])
                sweet_chars = int(targets["wechat_title_sweet_max_chars"])
                if (mode == "audit" and len(dedup_7d) > wk_target) or (
                    mode != "audit" and len(dedup_7d) >= wk_target
                ):
                    warnings.append(
                        f"公众号近 7 日已发 {len(dedup_7d)} 篇（精品周频目标 {wk_target} 篇），日更易稀释打开率与推荐池"
                    )
                if title and len(title.strip()) > sweet_chars:
                    warnings.append(
                        f"公众号标题 {len(title.strip())} 字（超过订阅流免折叠甜区 {sweet_chars} 字），建议精简直击反常冲突"
                    )
    return warnings


def build_ip_operating_report(
    db_path: Path,
    *,
    now: Optional[datetime] = None,
    launchd_loaded: Optional[bool] = None,
) -> Dict[str, Any]:
    """从 SQLite 真源与 content_lines.json 声明式阈值实时计算三端运营报告。"""
    now_dt = now or datetime.now()
    today_d = now_dt.date()
    d_7_ago = (today_d - timedelta(days=6)).isoformat()
    d_14_ago = (today_d - timedelta(days=13)).isoformat()

    cfg = content_lines.operating_report_config("personal")
    targets = cfg["targets"]
    acct_defaults = cfg.get("account_defaults") or {}
    data_warnings: List[str] = []

    run_history: List[Dict[str, Any]] = []
    last_run: Optional[Dict[str, Any]] = None
    acct_latest: Dict[int, Dict[str, Any]] = {}
    acct_prev: Dict[int, Dict[str, Any]] = {}
    snap_rows: List[sqlite3.Row] = []
    pending_drafts: List[Dict[str, Any]] = []

    if Path(db_path).is_file():
        with _connect_readonly(Path(db_path)) as conn:
            tables = {
                r[0]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "ip_report_runs" in tables:
                run_rows = conn.execute(
                    """
                    SELECT id, trigger_source, started_at, finished_at, status,
                           platforms_synced_json, items_upserted, errors_json
                      FROM ip_report_runs
                     ORDER BY id DESC
                     LIMIT 10
                    """
                ).fetchall()
                for r in run_rows:
                    run_history.append(
                        {
                            "id": r["id"],
                            "trigger_source": r["trigger_source"],
                            "started_at": r["started_at"],
                            "finished_at": r["finished_at"],
                            "status": r["status"],
                            "platforms_synced": json.loads(r["platforms_synced_json"] or "[]"),
                            "items_upserted": r["items_upserted"],
                            "errors": json.loads(r["errors_json"] or "[]"),
                        }
                    )
                last_run = run_history[0] if run_history else None

            if "ip_account_snapshots" in tables:
                for ptype in IP_PLATFORMS:
                    arows = conn.execute(
                        "SELECT * FROM ip_account_snapshots WHERE platform_type=? ORDER BY snapshot_date DESC, id DESC LIMIT 2",
                        (ptype,),
                    ).fetchall()
                    for idx, target_map in ((0, acct_latest), (1, acct_prev)):
                        if len(arows) > idx:
                            d_row = dict(arows[idx])
                            try:
                                d_row["extra"] = decode_json_dict(d_row.get("extra_json"), f"acct[{ptype}].extra_json")
                            except ValueError as exc:
                                data_warnings.append(str(exc))
                                d_row["extra"] = {}
                            target_map[ptype] = d_row

            if "effect_snapshots" in tables:
                snap_rows = conn.execute(
                    """
                    SELECT platform_type, platform_name, item_id, title, published_url,
                           published_at, read_count, like_count, comment_count,
                           share_count, collect_count, extra_json, fetched_at, note
                      FROM effect_snapshots
                     WHERE platform_type IN (1, 12, 16) AND snapshot_slot = 'latest'
                     ORDER BY COALESCE(published_at, '') DESC, id DESC
                    """
                ).fetchall()

            if "publish_drafts" in tables:
                draft_cols = {
                    r[1] for r in conn.execute("PRAGMA table_info(publish_drafts)").fetchall()
                }
                if {"content_line", "status", "planned_at"}.issubset(draft_cols):
                    pending_drafts = [
                        dict(r)
                        for r in conn.execute(
                            """
                            SELECT id, platform_type, platform_name, title, content_type, status, planned_at, updated_at
                              FROM publish_drafts
                             WHERE content_line = 'personal' AND status IN ('draft', 'scheduled')
                             ORDER BY CASE WHEN COALESCE(planned_at, '') = '' THEN 1 ELSE 0 END,
                                      planned_at ASC, updated_at DESC
                             LIMIT 8
                            """
                        ).fetchall()
                    ]

    xhs_items: List[Dict[str, Any]] = []
    wechat_items: List[Dict[str, Any]] = []
    x_items: List[Dict[str, Any]] = []
    for r in snap_rows:
        if "后台标记已删除" in str(r["note"] or ""):
            continue
        try:
            extra = decode_json_dict(r["extra_json"], f"item[{r['item_id']}].extra_json")
        except ValueError as exc:
            data_warnings.append(str(exc))
            extra = {}
        pub_at = str(r["published_at"] or "")
        item = {
            "item_id": r["item_id"],
            "title": r["title"] or "（无标题）",
            "published_url": r["published_url"] or "",
            "published_at": pub_at,
            "pub_date": pub_at[:10] if len(pub_at) >= 10 else "",
            "read_count": r["read_count"],
            "like_count": r["like_count"],
            "comment_count": r["comment_count"],
            "share_count": r["share_count"],
            "collect_count": r["collect_count"],
            "fetched_at": r["fetched_at"],
            "extra": extra,
        }
        ptype = int(r["platform_type"])
        if ptype == PLATFORM_XHS:
            xhs_items.append(item)
        elif ptype == PLATFORM_WECHAT:
            wechat_items.append(item)
        elif ptype == PLATFORM_X:
            x_items.append(item)

    # --- A. 小红书（严格按配置 xhs_min_interval_hours=48h 判定连发挤压） ---
    cold_line = int(targets["xhs_cold_start_impressions"])
    floor_imp = int(targets["xhs_floor_impressions"])
    target_ctr = float(targets["xhs_target_ctr_pct"])
    low_ctr = float(targets["xhs_low_ctr_pct"])
    target_dur = int(targets["xhs_target_duration_sec"])
    high_stay = int(targets["xhs_high_stay_sec"])
    short_stay = int(targets["xhs_short_stay_sec"])
    min_gap_h = float(targets["xhs_min_interval_hours"])
    max_xhs_wk = int(targets["xhs_weekly_max_posts"])

    xhs_sorted_asc = sorted([it for it in xhs_items if it["published_at"]], key=lambda x: x["published_at"])
    short_gap_ids: set[str] = set()
    min_observed_gap_7d: Optional[float] = None
    for idx in range(1, len(xhs_sorted_asc)):
        prev_dt = effect_stats.parse_timestamp(xhs_sorted_asc[idx - 1]["published_at"])
        curr_dt = effect_stats.parse_timestamp(xhs_sorted_asc[idx]["published_at"])
        if prev_dt and curr_dt:
            gap_h = round((curr_dt - prev_dt).total_seconds() / 3600.0, 1)
            if gap_h < min_gap_h:
                short_gap_ids.add(xhs_sorted_asc[idx]["item_id"])
            if xhs_sorted_asc[idx]["pub_date"] >= d_7_ago:
                if min_observed_gap_7d is None or gap_h < min_observed_gap_7d:
                    min_observed_gap_7d = gap_h

    for it in xhs_items:
        ex = it["extra"]
        imp, ctr, dur = ex.get("impressions"), ex.get("ctr_pct"), ex.get("avg_duration_sec")
        cols, lks = int(it["collect_count"] or 0), int(it["like_count"] or 0)
        it.update({"impressions": imp, "ctr_pct": ctr, "avg_duration_sec": dur, "follow_gain": ex.get("follow_gain")})
        it["squeezed"] = (it["item_id"] in short_gap_ids) or (imp is not None and imp < floor_imp)
        if imp is None:
            it["funnel_tag"], it["funnel_level"] = "冷启动结算中", "info"
        elif imp >= cold_line and (ctr or 0) >= target_ctr and (dur or 0) >= target_dur and (cols + lks) > 0:
            it["funnel_tag"], it["funnel_level"] = "双优起量", "success"
        elif (dur or 0) >= high_stay and (cols + lks) == 0:
            it["funnel_tag"], it["funnel_level"] = "高停留零收藏（缺通用口令）", "warning"
        elif it["squeezed"] and imp < cold_line:
            it["funnel_tag"], it["funnel_level"] = "连发挤压/窄切口", "danger"
        elif (ctr or 0) >= target_ctr and (dur or 0) < short_stay:
            it["funnel_tag"], it["funnel_level"] = "进门秒退（缺抄作业卡）", "warning"
        elif (ctr or 0) < low_ctr:
            it["funnel_tag"], it["funnel_level"] = "封面/黑话吃亏", "danger"
        else:
            it["funnel_tag"], it["funnel_level"] = "常规样本", "info"

    xhs_settled = [it for it in xhs_items if it["impressions"] is not None]
    xhs_7d_posts = [it for it in xhs_items if it["pub_date"] >= d_7_ago]
    xhs_imps = [int(it["impressions"]) for it in xhs_settled]
    xhs_ctrs = [float(it["ctr_pct"]) for it in xhs_settled if it["ctr_pct"] is not None]
    xhs_durs = [int(it["avg_duration_sec"]) for it in xhs_settled if it["avg_duration_sec"] is not None]
    xhs_note_follows = sum(int(it["follow_gain"] or 0) for it in xhs_settled)
    xhs_acc = acct_latest.get(PLATFORM_XHS, {})
    xhs_over_freq = len(xhs_7d_posts) > max_xhs_wk or (
        min_observed_gap_7d is not None and min_observed_gap_7d < min_gap_h
    )

    # --- B. 微信公众号 ---
    high_share_pct = float(targets["wechat_high_share_rate_pct"])
    viral_reads = int(targets["wechat_viral_reads"])
    cold_reads = int(targets["wechat_cold_reads"])
    high_eng_pct = float(targets["wechat_high_engage_pct"])
    rec_drop_warn = float(targets["wechat_rec_drop_warn_pct"])
    wc_wk_target = int(targets["wechat_weekly_target_posts"])
    wc_sweet_chars = int(targets["wechat_title_sweet_max_chars"])

    for it in wechat_items:
        rd, sh = int(it["read_count"] or 0), int(it["share_count"] or 0)
        lk, cm = int(it["like_count"] or 0), int(it["comment_count"] or 0)
        zk = int(it["extra"].get("zaikan") or 0)
        it["zaikan"] = zk
        it["share_rate_pct"] = round(sh / rd * 100.0, 1) if rd > 0 else 0.0
        it["engage_rate_pct"] = round((sh + lk + cm + zk) / rd * 100.0, 1) if rd > 0 else 0.0
        if rd >= viral_reads and it["share_rate_pct"] >= high_share_pct:
            it["funnel_tag"], it["funnel_level"] = "工具书裂变爆款", "success"
        elif rd >= cold_reads and it["engage_rate_pct"] >= high_eng_pct:
            it["funnel_tag"], it["funnel_level"] = "高赞好文（缺首波点火）", "warning"
        elif rd < cold_reads:
            it["funnel_tag"], it["funnel_level"] = "标题黑话/冷启动未破", "danger"
        else:
            it["funnel_tag"], it["funnel_level"] = "常规沉淀", "info"

    wc_reads = [int(it["read_count"] or 0) for it in wechat_items]
    wc_shares = [int(it["share_count"] or 0) for it in wechat_items]
    wc_7d_posts = [it for it in wechat_items if it["pub_date"] >= d_7_ago]
    wc_7d_reads = [int(it["read_count"] or 0) for it in wc_7d_posts]
    wc_7d_peak_eng = max((it["engage_rate_pct"] for it in wc_7d_posts), default=0.0)
    wc_long_titles_7d = [it for it in wc_7d_posts if len(it["title"]) > wc_sweet_chars]
    wc_acc = acct_latest.get(PLATFORM_WECHAT, {})
    wc_weekly_recs = wc_acc.get("extra", {}).get("weekly_recommend_reports") or []
    rec_trend_text, rec_dropping = "", False
    if len(wc_weekly_recs) >= 2:
        cur_rec = int(wc_weekly_recs[0].get("recommend_reads") or 0)
        prv_rec = int(wc_weekly_recs[1].get("recommend_reads") or 0)
        if prv_rec > 0:
            pct_chg = round((cur_rec - prv_rec) / prv_rec * 100.0, 1)
            rec_dropping = pct_chg < -rec_drop_warn
            rec_trend_text = f"{prv_rec} → {cur_rec} ({pct_chg:+.0f}%)"

    # --- C. X ---
    hot_reply_imp = int(targets["x_hot_reply_impressions"])
    eff_reply_imp = int(targets["x_effective_reply_impressions"])
    min_7d_replies = int(targets["x_min_7d_hot_replies"])
    good_art_imp = int(targets["x_good_article_impressions"])
    low_post_imp = int(targets["x_low_post_impressions"])
    x_wk_art_target = int(targets["x_weekly_target_articles"])

    x_replies, x_originals, x_articles, x_threads_shorts = [], [], [], []
    for it in x_items:
        kind = str(it["extra"].get("post_kind") or "short")
        it["post_kind"] = kind
        it["profile_visits"] = it["extra"].get("profile_visits")
        it["new_follows"] = it["extra"].get("new_follows")
        imp = int(it["read_count"] or 0)
        if kind == "reply":
            x_replies.append(it)
            it["funnel_tag"] = "爆款破圈热评" if imp >= hot_reply_imp else "对外互动回复"
            it["funnel_level"] = "success" if imp >= hot_reply_imp else "info"
        else:
            x_originals.append(it)
            if kind == "article":
                x_articles.append(it)
                it["funnel_tag"] = "原生长文货架"
                it["funnel_level"] = "success" if imp >= good_art_imp else "primary"
            else:
                x_threads_shorts.append(it)
                it["funnel_tag"] = "多帖串推" if kind == "thread" else "短帖/引用"
                it["funnel_level"] = "info" if imp >= low_post_imp else "warning"

    x_total_imp = sum(int(it["read_count"] or 0) for it in x_items)
    x_reply_imp = sum(int(it["read_count"] or 0) for it in x_replies)
    x_reply_share_pct = round(x_reply_imp / x_total_imp * 100.0, 1) if x_total_imp > 0 else 0.0
    x_7d_ext_replies = [it for it in x_replies if it["pub_date"] >= d_7_ago and int(it["read_count"] or 0) >= eff_reply_imp]
    x_7d_articles = [it for it in x_articles if it["pub_date"] >= d_7_ago]
    x_7d_imp = sum(int(it["read_count"] or 0) for it in x_items if it["pub_date"] >= d_7_ago)
    x_total_pv = sum(int(it.get("profile_visits") or 0) for it in x_items)
    x_total_nf = sum(int(it.get("new_follows") or 0) for it in x_items)
    x_art_mean = int(_mean_num([int(i["read_count"] or 0) for i in x_articles]))
    x_ts_mean = int(_mean_num([int(i["read_count"] or 0) for i in x_threads_shorts]))
    x_acc = acct_latest.get(PLATFORM_X, {})
    x_replies_stalled = len(x_7d_ext_replies) < min_7d_replies

    # --- D. 三平台总览卡片（全动态数值） ---
    x_name = x_acc.get("account_name") or acct_defaults.get("16", "X")
    xhs_name = xhs_acc.get("account_name") or acct_defaults.get("1", "小红书")
    wc_name = wc_acc.get("account_name") or acct_defaults.get("12", "微信公众号")
    x_fol, x_prev = x_acc.get("followers"), acct_prev.get(PLATFORM_X, {}).get("followers")
    xhs_fol, xhs_prev = xhs_acc.get("followers"), acct_prev.get(PLATFORM_XHS, {}).get("followers")
    wc_fol, wc_prev = wc_acc.get("followers"), acct_prev.get(PLATFORM_WECHAT, {}).get("followers")

    x_art_label = str(x_art_mean) if x_articles else "样本不足"
    x_ts_label = str(x_ts_mean) if x_threads_shorts else "样本不足"
    xhs_ctr_label = f"{_median_int(xhs_ctrs)}%" if xhs_ctrs else "样本不足"
    xhs_dur_label = f"{_mean_num(xhs_durs)}s" if xhs_durs else "样本不足"

    platforms_summary = [
        {
            "platform_type": PLATFORM_X,
            "platform_name": f"X ({x_name})",
            "account_name": x_name,
            "followers": x_fol,
            "followers_delta": (x_fol - x_prev) if (x_fol is not None and x_prev is not None) else None,
            "sub_follower_label": f"认证蓝V {x_acc['verified_followers']}/{int(targets['x_verified_followers_goal'])}"
            if x_acc.get("verified_followers") is not None
            else f"总帖 {x_acc.get('total_posts') or '—'}",
            "badge_text": "待采集" if not x_items else ("入口断流" if x_replies_stalled else "对话破冰中"),
            "badge_type": "info" if not x_items else ("danger" if x_replies_stalled else "success"),
            "primary_metric_label": "样本总展示 / 近7日",
            "primary_metric_value": f"{x_total_imp:,} / {x_7d_imp:,}" if x_items else "样本不足",
            "secondary_metrics": [
                {"label": "对外回复占比", "value": f"{x_reply_share_pct}%" if x_items else "样本不足"},
                {"label": "长文 vs 短帖串推均曝", "value": f"{x_art_label} vs {x_ts_label}"},
                {"label": "主页访问 → 归因新粉", "value": f"{x_total_pv} → {x_total_nf}" if x_items else "样本不足"},
            ],
            "cadence_status": f"近7日高曝外发热评 {len(x_7d_ext_replies)} 条、长文 {len(x_7d_articles)}/{x_wk_art_target} 篇（目标每日 {int(targets['x_daily_manual_replies_min'])}~{int(targets['x_daily_manual_replies_max'])} 条手写热评）",
            "bottleneck": (
                "暂无 X 作品快照，请点击右上角同步最新数据。"
                if not x_items
                else f"{x_reply_share_pct}% 曝光来自对外回复，近 7 日达标外发热评 {len(x_7d_ext_replies)} 条；原生长文均曝 {x_art_label}，短帖/串推均曝 {x_ts_label}。"
            ),
            "fetched_at": x_acc.get("fetched_at"),
        },
        {
            "platform_type": PLATFORM_XHS,
            "platform_name": f"小红书 ({xhs_name})",
            "account_name": xhs_name,
            "followers": xhs_fol,
            "followers_delta": (xhs_fol - xhs_prev)
            if (xhs_fol is not None and xhs_prev is not None)
            else xhs_acc.get("net_follows_7d"),
            "sub_follower_label": f"获赞与收藏 {xhs_acc.get('extra', {}).get('total_likes_and_collects') or '—'}",
            "badge_text": "待采集" if not xhs_items else ("高频挤压" if xhs_over_freq else ("0转粉断层" if xhs_note_follows == 0 else "稳步起量")),
            "badge_type": "info" if not xhs_items else ("warning" if (xhs_over_freq or xhs_note_follows == 0) else "success"),
            "primary_metric_label": f"{len(xhs_items)}篇总曝光 / 中位",
            "primary_metric_value": f"{sum(xhs_imps):,} / {int(_median_int(xhs_imps))}" if xhs_settled else "样本不足",
            "secondary_metrics": [
                {"label": "封面 CTR 中位", "value": xhs_ctr_label},
                {"label": "人均停留均值", "value": xhs_dur_label},
                {"label": "近7日访客 → 笔记涨粉", "value": f"{xhs_acc.get('profile_visits_7d') if xhs_acc.get('profile_visits_7d') is not None else '—'} → {xhs_note_follows}" if xhs_settled else "样本不足"},
            ],
            "cadence_status": f"近7日已发 {len(xhs_7d_posts)} 篇（上限 ≤{max_xhs_wk} 篇，安全间隔 ≥{int(min_gap_h)}h）",
            "bottleneck": (
                "暂无小红书已结算笔记样本，请同步创作者后台。"
                if not xhs_settled
                else f"CTR 中位 {xhs_ctr_label}，近 7 日发 {len(xhs_7d_posts)} 篇"
                + (f"（最短间隔 {min_observed_gap_7d}h < {int(min_gap_h)}h）触发连发挤压，" if min_observed_gap_7d is not None and min_observed_gap_7d < min_gap_h else "，")
                + f"{len(xhs_settled)} 篇已结算笔记单篇直接涨粉合计 {xhs_note_follows}。"
            ),
            "fetched_at": xhs_acc.get("fetched_at"),
        },
        {
            "platform_type": PLATFORM_WECHAT,
            "platform_name": f"微信公众号 ({wc_name})",
            "account_name": wc_name,
            "followers": wc_fol,
            "followers_delta": (wc_fol - wc_prev)
            if (wc_fol is not None and wc_prev is not None)
            else wc_acc.get("extra", {}).get("recent_followers_delta"),
            "sub_follower_label": f"原创 {wc_acc.get('total_posts') or '—'} 篇 · 在架 {len(wechat_items)} 篇",
            "badge_text": "待采集" if not wechat_items else ("高质缺火" if (rec_dropping or len(wc_7d_posts) > wc_wk_target) else "深度沉淀"),
            "badge_type": "info" if not wechat_items else ("warning" if (rec_dropping or len(wc_7d_posts) > wc_wk_target) else "success"),
            "primary_metric_label": "累计阅读 / 中位阅读",
            "primary_metric_value": f"{sum(wc_reads):,} / {int(_median_int(wc_reads))}" if wechat_items else "样本不足",
            "secondary_metrics": [
                {"label": "累计分享数", "value": f"{sum(wc_shares)}" if wechat_items else "样本不足"},
                {"label": "近7日篇均阅读", "value": f"{_mean_num(wc_7d_reads)} ({len(wc_7d_posts)}篇)" if wc_7d_posts else "近7日无新作"},
                {"label": "周系统推荐趋势", "value": rec_trend_text or "待周报更新"},
            ],
            "cadence_status": f"近7日已发 {len(wc_7d_posts)} 篇（目标每周 {wc_wk_target} 篇，超 {wc_sweet_chars} 字长标题 {len(wc_long_titles_7d)} 篇）",
            "bottleneck": (
                "暂无公众号发表快照，请同步公众号后台。"
                if not wechat_items
                else f"当前 {wc_fol if wc_fol is not None else '未采集'} 粉，近 7 日峰值互动率 {wc_7d_peak_eng}%、已发 {len(wc_7d_posts)} 篇"
                + (f"，周系统推荐 {rec_trend_text}" if rec_trend_text else "")
                + f"；需控频在每周 {wc_wk_target} 篇并配合发后 2h 首波人工社交点火。"
            ),
            "fetched_at": wc_acc.get("fetched_at"),
        },
    ]

    # --- E. 图表序列与全动态归一化效率条 ---
    x_by_day = {
        (today_d - timedelta(days=offset)).isoformat(): {"reply_imp": 0, "orig_imp": 0, "count": 0}
        for offset in range(13, -1, -1)
    }
    for it in x_items:
        if it["pub_date"] in x_by_day:
            imp = int(it["read_count"] or 0)
            key = "reply_imp" if it["post_kind"] == "reply" else "orig_imp"
            x_by_day[it["pub_date"]][key] += imp
            x_by_day[it["pub_date"]]["count"] += 1
    x_daily_chart = [
        {
            "date": d_iso,
            "label": d_iso[5:].replace("-", "/"),
            "reply_impressions": v["reply_imp"],
            "original_impressions": v["orig_imp"],
            "total_impressions": v["reply_imp"] + v["orig_imp"],
            "post_count": v["count"],
        }
        for d_iso, v in x_by_day.items()
        if d_iso >= d_14_ago
    ]

    xhs_recent_chart = [
        {
            "item_id": it["item_id"],
            "title": it["title"],
            "date_label": it["pub_date"][5:].replace("-", "/") if it["pub_date"] else "—",
            "published_at": it["published_at"],
            "impressions": int(it["impressions"]),
            "views": int(it["read_count"] or 0),
            "ctr_pct": it["ctr_pct"],
            "duration_sec": it["avg_duration_sec"],
            "collects": int(it["collect_count"] or 0),
            "likes": int(it["like_count"] or 0),
            "squeezed": bool(it["squeezed"]),
        }
        for it in reversed(xhs_settled[:10])
    ]

    wc_top3 = sorted(wechat_items, key=lambda i: int(i["share_count"] or 0), reverse=True)[:3]
    wc_low = [i for i in wechat_items if int(i["read_count"] or 0) < cold_reads]
    xhs_top3 = sorted(xhs_settled, key=lambda i: int(i["impressions"] or 0), reverse=True)[:3]
    xhs_squeezed_list = [i for i in xhs_settled if i["squeezed"]]
    x_top_rep = sorted(x_replies, key=lambda i: int(i["read_count"] or 0), reverse=True)[:2]

    wc_top3_mean = _mean_num([int(i["read_count"] or 0) for i in wc_top3])
    wc_7d_max = float(max(wc_7d_reads) if wc_7d_reads else 0)
    wc_low_mean = _mean_num([int(i["read_count"] or 0) for i in wc_low])
    wc_ceil = max(wc_top3_mean, wc_7d_max, 1.0)

    xhs_top3_mean = _mean_num([int(i["impressions"] or 0) for i in xhs_top3])
    xhs_sq_mean = _mean_num([int(i["impressions"] or 0) for i in xhs_squeezed_list])
    xhs_ceil = max(xhs_top3_mean, float(cold_line), 1.0)

    x_rep_mean = _mean_num([int(i["read_count"] or 0) for i in x_top_rep])
    x_orig_ceil = max(float(x_art_mean), float(x_ts_mean), 1.0)

    efficiency_bars = [
        {
            "label": f"公众号 · 高转发框架 Top{len(wc_top3)}",
            "metric_text": f"均 {int(wc_top3_mean)}读 / 合 {sum(int(i['share_count'] or 0) for i in wc_top3)}转" if wc_top3 else "样本不足",
            "score": _norm_score(wc_top3_mean, wc_ceil),
            "tone": "success",
        },
        {
            "label": f"公众号 · 近7日新作({len(wc_7d_posts)}篇)",
            "metric_text": f"最高 {int(wc_7d_max)}读 / 峰值互动 {wc_7d_peak_eng}%" if wc_7d_posts else "近7日无新作",
            "score": _norm_score(wc_7d_max, wc_ceil),
            "tone": "primary",
        },
        {
            "label": f"公众号 · 低读长尾(<{cold_reads}读, {len(wc_low)}篇)",
            "metric_text": f"均 {wc_low_mean} 读" if wc_low else "无低读稿",
            "score": _norm_score(wc_low_mean, wc_ceil),
            "tone": "danger",
        },
        {
            "label": f"小红书 · 高曝个体赋能 Top{len(xhs_top3)}",
            "metric_text": f"均 {int(xhs_top3_mean)}曝 / {int(_mean_num([int(i['avg_duration_sec'] or 0) for i in xhs_top3]))}s" if xhs_top3 else "样本不足",
            "score": _norm_score(xhs_top3_mean, xhs_ceil),
            "tone": "success",
        },
        {
            "label": f"小红书 · 连发挤压/低曝({len(xhs_squeezed_list)}篇)",
            "metric_text": f"均 {int(xhs_sq_mean)}曝 / 合 {sum(int(i['follow_gain'] or 0) for i in xhs_squeezed_list)}粉" if xhs_squeezed_list else "无挤压样本",
            "score": _norm_score(xhs_sq_mean, xhs_ceil),
            "tone": "danger",
        },
        {
            "label": f"X · 头部热帖回复 Top{len(x_top_rep)}",
            "metric_text": f"均 {int(x_rep_mean):,} 曝" if x_top_rep else "样本不足",
            "score": _norm_score(x_rep_mean, max(x_rep_mean, x_orig_ceil)),
            "tone": "success",
        },
        {
            "label": f"X · 原生长文 Article ({len(x_articles)}篇)",
            "metric_text": f"均 {x_art_mean} 曝" if x_articles else "样本不足",
            "score": _norm_score(float(x_art_mean), x_orig_ceil),
            "tone": "primary",
        },
        {
            "label": f"X · 串推/短帖 ({len(x_threads_shorts)}条)",
            "metric_text": f"均 {x_ts_mean} 曝" if x_threads_shorts else "样本不足",
            "score": _norm_score(float(x_ts_mean), x_orig_ceil),
            "tone": "warning",
        },
    ]

    # --- F. 全动态实测证据诊断与下一篇选题联动 ---
    next_topic_title = ""
    if pending_drafts:
        next_topic_title = str(pending_drafts[0].get("title") or "").strip()
    if not next_topic_title:
        for trow in reversed(ip_topics.load_topic_rows()):
            if "未写" in str(trow.get("状态") or "") and trow.get("标题"):
                next_topic_title = trow["标题"]
                break
    next_topic_ref = f"《{next_topic_title[:24]}》" if next_topic_title else "下一篇待写选题"

    sq_range_text = (
        f"{min(int(i['impressions']) for i in xhs_squeezed_list)}~{max(int(i['impressions']) for i in xhs_squeezed_list)} 曝"
        if xhs_squeezed_list
        else "无挤压记录"
    )
    top_rep_evidence = (
        "、".join(f"{int(i['read_count'] or 0):,} 曝" for i in x_top_rep)
        if x_top_rep
        else "暂无热评样本"
    )

    has_any_samples = bool(xhs_settled or wechat_items or x_items)
    if not has_any_samples:
        human_voice_evidence = "样本不足（尚未同步作品快照）"
        human_voice_sev = "info"
    else:
        parts_hv = []
        if xhs_settled:
            parts_hv.append(
                f"小红书已结算 {len(xhs_settled)} 篇笔记单篇直接涨粉合计 {xhs_note_follows}"
                f"（近7日访客 {xhs_acc.get('profile_visits_7d') if xhs_acc.get('profile_visits_7d') is not None else '未采集'}）"
            )
        if x_top_rep and x_threads_shorts and x_rep_mean > x_ts_mean:
            parts_hv.append(f"X 头部热评（{top_rep_evidence}）高于短帖/串推均值（{x_ts_mean} 曝）")
        elif x_top_rep:
            parts_hv.append(f"X 头部热评样本：{top_rep_evidence}")
        human_voice_evidence = "；".join(parts_hv) or "当前样本积累中"
        human_voice_sev = "danger" if (xhs_settled and xhs_note_follows == 0) else "warning"

    tam_has_contrast = bool(xhs_top3 and xhs_squeezed_list and xhs_top3_mean > xhs_sq_mean * 1.3) or bool(
        wc_top3 and wc_low and wc_top3_mean > wc_low_mean * 1.5
    )
    tam_parts = []
    if xhs_top3 and xhs_squeezed_list:
        tam_parts.append(f"小红书 Top{len(xhs_top3)} 均曝 {int(xhs_top3_mean)} vs 低曝挤压组均曝 {int(xhs_sq_mean)}")
    if wc_top3 and wc_low:
        tam_parts.append(
            f"公众号高转发 Top{len(wc_top3)} 合 {sum(int(i['share_count'] or 0) for i in wc_top3)} 次分享 vs 低读组({len(wc_low)}篇)均读 {wc_low_mean}"
        )

    diagnoses = [
        {
            "id": "human-voice",
            "severity": human_voice_sev,
            "dimension": "第一性原理 · 信任锚点（去 AI 味）",
            "title": "用活人情绪与具体狼狈细节替代 SOP 符号模具，打通『访客→关注』信任关"
            if has_any_samples
            else "待采集样本后评估『访客→关注』信任转化",
            "evidence": human_voice_evidence,
            "first_principle": "大模型已把『工整结构化总结』的边际成本打到 0；读者关注个人 IP 是在找带情绪毛边、会火大、会砍方案的真人证人。",
            "benchmark": "Zara Zhang：绝不让 AI 代笔正文，像给聪明朋友发微信一样写；归藏 / Simon Willison：先记亲手试错被卡住的狼狈手记，再交可拿走的工具。",
            "action": "执行『3 分钟语音大白话 → AI 只删废话不改口吻 → 文热图硬』：正文废除 01/ 与 Emoji 装甲，把具体翻车细节顶到第一句，干货清单收进最后 1 张图卡。",
        },
        {
            "id": "cadence-backfire",
            "severity": "info"
            if not has_any_samples
            else ("danger" if xhs_over_freq else ("warning" if len(wc_7d_posts) > wc_wk_target else "success")),
            "dimension": "第一性原理 · 算法置信度与频次反噬",
            "title": "高频连发稀释单篇冷启动密度，间隔不足易掉入低曝池"
            if (xhs_over_freq or len(wc_7d_posts) > wc_wk_target)
            else "当前三端发布频次处于合理区间",
            "evidence": "样本不足（尚未同步作品快照）"
            if not has_any_samples
            else (
                f"小红书近 7 日发 {len(xhs_7d_posts)}/{max_xhs_wk} 篇"
                + (f"（最短间隔 {min_observed_gap_7d}h，安全线 ≥{int(min_gap_h)}h）" if min_observed_gap_7d is not None else "")
                + f"，挤压样本({len(xhs_squeezed_list)}篇) {sq_range_text}；公众号近 7 日发 {len(wc_7d_posts)}/{wc_wk_target} 篇"
                + (f"，周推荐 {rec_trend_text}" if rec_trend_text else "")
                + "。"
            ),
            "first_principle": "冷启动赛马看前 2 小时互动密度。小号连续日更或间隔过短会稀释存量打开率，并触发防营销号限频。",
            "benchmark": "Lenny Rachitsky / Hussain Ibarra：深度阵地绝不日更注水，每周只打磨 1~2 篇能转进公司群的工具书级代表作。",
            "action": f"小红书严控每周 ≤{max_xhs_wk} 篇（间隔 ≥{int(min_gap_h)}h）；公众号控制在每周 {wc_wk_target} 篇（标题 ≤{wc_sweet_chars} 字）并配发后 2h 朋友圈/同行群点火。",
        },
        {
            "id": "x-traffic-engine",
            "severity": "info" if not x_items else ("danger" if x_replies_stalled else "success"),
            "dimension": "第一性原理 · 社交图谱借势（X 冷启动）",
            "title": "X 小号主流量来自大 V 热帖真话回复，需保持人工高质量对口互动"
            if x_items
            else "待同步 X 样本后评估回复与原创流量结构",
            "evidence": "样本不足（尚未同步 X 作品快照）"
            if not x_items
            else (
                f"X 样本总展示 {x_total_imp:,} 中对外回复贡献 {x_reply_imp:,}（{x_reply_share_pct}%），"
                f"近 7 日 ≥{eff_reply_imp} 曝的外发回复 {len(x_7d_ext_replies)} 条；原生长文均 {x_art_label} 曝，串推/短帖均 {x_ts_label} 曝。"
            ),
            "first_principle": "小号发短帖等于在空房间演讲（站外曝光打 0.75 折）；大 V 千赞热帖前排评论区才是免费高精准公域流量池。",
            "benchmark": "Justin Fredette（46 天 6→2,209 粉）：停掉自嗨短帖，本人亲手写一条工作真事实回复；向阳乔木：早期靠头部同行互动破冰。",
            "action": f"停掉凑数短帖与无增量引用；每天本人花 15 分钟手写 {int(targets['x_daily_manual_replies_min'])}~{int(targets['x_daily_manual_replies_max'])} 条中文热帖真话回复，每周配 {x_wk_art_target} 篇 X 原生长文承接转粉。",
        },
        {
            "id": "tam-cut",
            "severity": "warning" if tam_has_contrast else "info",
            "dimension": "第一性原理 · 受众盘子（TAM 切口）",
            "title": "『个体超级进化 / 通用避坑』受众基数大于『乙方窄视角 / 内部黑话』"
            if tam_has_contrast
            else "持续追踪『个体赋能切口 vs 窄视角切口』样本分化",
            "evidence": "；".join(tam_parts) if tam_parts else "样本不足（待积累分组对照作品）",
            "first_principle": "卡兹克交集公式：好选题 = 你的工程壁垒 ∩ 广大职场人普遍痛点 ∩ 当下节点。",
            "benchmark": "数字生命卡兹克（做殿堂门童不做甲方架构师）；Yooee（利他钩子 + 系列连载关注理由）。",
            "action": "把 FDE / Autoloop 工程壁垒统一翻译为『产品经理/研发/业务骨干明天上班就能抄的工作流与避坑表』，结尾预告下期连载。",
        },
    ]

    action_plan = [
        {
            "step": "1. X 每日破冰（本人 15 分钟）",
            "detail": f"每天挑 {int(targets['x_daily_manual_replies_min'])}~{int(targets['x_daily_manual_replies_max'])} 条 24h 内中文 AI 千赞热帖，零 Emoji/零外链，手写『一句反常识纠偏 + 一条你亲历的翻车数字/细节』。",
            "tag": "第一流量源",
        },
        {
            "step": "2. 动笔前 3 分钟真人口述（去 AI 味硬门禁）",
            "detail": f"推进 {next_topic_ref} 时先由你口述 3 句大白话（哪刻最火大、试过什么笨招、砍了哪一刀），正文只留真人口语短句，尾图放 1 页检查卡。",
            "tag": "文热图硬",
        },
        {
            "step": f"3. 小红书 ≥{int(min_gap_h)}h 控频 + 补主页置顶导航",
            "detail": f"两篇间隔严格 ≥{int(min_gap_h)} 小时（每周 ≤{max_xhs_wk} 篇），内页混入 1~2 张真实界面红框特写，并补 1 篇置顶『我是谁 + 连载目录』承接访客转粉。",
            "tag": "破 0 转粉",
        },
        {
            "step": f"4. 公众号每周 {wc_wk_target} 篇精品 + 发后 2h 点火",
            "detail": f"固定周二、周五早高峰发布（标题 ≤{wc_sweet_chars} 字），发出后转朋友圈配 2 句真心话 + 1~2 个同行群，凑够前 2h 完读与分享撬开『看一看』。",
            "tag": "撬推荐池",
        },
    ]

    active_errors = list(last_run["errors"]) if (last_run and last_run.get("errors")) else []
    if last_run and last_run.get("status") == "running":
        active_errors.append(f"最近一次同步任务（#{last_run['id']}）仍在运行或异常中断")
    active_errors.extend(data_warnings)

    return {
        "meta": {
            "generated_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "schedule_times": cfg["schedule_times"],
            "launchd_label": cfg.get("launchd_label") or "com.omnipost.ip_report",
            "launchd_loaded": launchd_loaded,
            "last_run": last_run,
            "has_errors": bool(active_errors),
            "active_errors": active_errors,
            "targets": targets,
        },
        "platforms": platforms_summary,
        "charts": {
            "x_daily": x_daily_chart,
            "xhs_recent": xhs_recent_chart,
            "xhs_cold_start_line": cold_line,
            "efficiency_bars": efficiency_bars,
        },
        "diagnoses": diagnoses,
        "action_plan": action_plan,
        "pending_drafts": pending_drafts,
        "items_by_platform": {
            str(PLATFORM_XHS): xhs_items[:30],
            str(PLATFORM_WECHAT): wechat_items[:30],
            str(PLATFORM_X): sorted(x_originals, key=lambda i: i["published_at"], reverse=True)[:25]
            + sorted(x_replies, key=lambda i: int(i["read_count"] or 0), reverse=True)[:10],
        },
        "run_history": run_history,
    }


def render_ip_report_markdown(report: Mapping[str, Any]) -> str:
    """将结构化运营报告渲染为可读 Markdown 快照（供 logs/ip_report/ 落盘留档）。"""
    meta = report.get("meta") or {}
    lines: List[str] = [
        f"# 个人 IP 三平台运营报告（{meta.get('generated_at', '')}）",
        "",
        f"- 自动更新计划：每日 `{' / '.join(meta.get('schedule_times') or [])}`（`{meta.get('launchd_label')}`）",
    ]
    last_run = meta.get("last_run")
    if last_run:
        lines.append(
            f"- 最近同步：`{last_run.get('finished_at') or last_run.get('started_at')}` · 触发源 `{last_run.get('trigger_source')}` · 状态 `{last_run.get('status')}` · 更新条目 `{last_run.get('items_upserted')}`"
        )
    if meta.get("active_errors"):
        lines.append("- ⚠️ 采集告警：" + "；".join(str(e) for e in meta["active_errors"]))
    lines.extend(["", "## 一、三平台核心漏斗总览", ""])
    for p in report.get("platforms") or []:
        lines.append(
            f"### {p['platform_name']} [{p['badge_text']}] — 粉丝：{p['followers'] if p['followers'] is not None else '未采集'}（{p['sub_follower_label']}）"
        )
        lines.append(f"- {p['primary_metric_label']}：**{p['primary_metric_value']}**")
        lines.append("- " + " ｜ ".join(f"{m['label']}：{m['value']}" for m in p.get("secondary_metrics") or []))
        lines.append(f"- 节奏核对：{p['cadence_status']}")
        lines.append(f"- 核心卡点：{p['bottleneck']}")
        lines.append("")
    lines.extend(["## 二、第一性原理 × 大 V 标杆诊断", ""])
    for idx, d in enumerate(report.get("diagnoses") or [], 1):
        lines.append(f"### {idx}. {d['title']}（{d['dimension']}）")
        lines.append(f"- **实测证据**：{d['evidence']}")
        lines.append(f"- **第一性原理**：{d['first_principle']}")
        lines.append(f"- **大 V 标杆**：{d['benchmark']}")
        lines.append(f"- **改法动作**：{d['action']}")
        lines.append("")
    lines.extend(["## 三、本周执行清单", ""])
    for act in report.get("action_plan") or []:
        lines.append(f"- **{act['step']}**（`{act['tag']}`）：{act['detail']}")
    lines.append("")
    return "\n".join(lines)
