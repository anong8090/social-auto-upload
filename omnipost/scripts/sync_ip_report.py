#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""个人 IP 三平台（小红书 / 微信公众号 / X）数据同步、LaunchAgent 生成与运营报告更新统一入口。"""
from __future__ import annotations

import argparse
import fcntl
import glob
import json
import os
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = OMNIPOST_DIR.parent
if str(OMNIPOST_DIR) not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR))

from conf import BASE_DIR  # noqa: E402
from myUtils import content_lines, effect_stats, ip_report  # noqa: E402

DEFAULT_DB = Path(BASE_DIR) / "db" / "database.db"
REPORT_LOG_DIR = PROJECT_DIR / "logs" / "ip_report"
LOCK_FILE = REPORT_LOG_DIR / ".sync.lock"
MARKER_BEGIN = "__IP_REPORT_JSON_BEGIN__"
MARKER_END = "__IP_REPORT_JSON_END__"


class IpReportSyncBusyError(Exception):
    """同步互斥锁被占用（供 Web 接口精确映射为 HTTP 409）。"""


def _find_ego_binary() -> str:
    env_bin = os.environ.get("EGO_BROWSER_BIN")
    if env_bin and Path(env_bin).is_file():
        return env_bin
    which_bin = shutil.which("ego-browser")
    if which_bin:
        return which_bin
    for candidate in (
        Path.home() / ".local" / "bin" / "ego-browser",
        Path("/usr/local/bin/ego-browser"),
        Path("/opt/homebrew/bin/ego-browser"),
    ):
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError("未找到 ego-browser 可执行文件，请检查 PATH")


def _script_for_platform(ptype: int, x_handle: str) -> str:
    safe_handle = re.sub(r"[^A-Za-z0-9_]", "", x_handle)
    if not safe_handle:
        raise ValueError("operating_report.x_handle 非法或为空")
    space_name = f"omnipost-ip-sync-{ptype}"

    if ptype == ip_report.PLATFORM_XHS:
        body = """
  await p1.goto("https://creator.xiaohongshu.com/new/home");
  await p1.waitForFunction(() => {
    const t = document.body?.innerText || "";
    return (t.includes("小红书账号:") && !t.includes("小红书账号:\\n你已达成")) || t.includes("扫码登录") || t.includes("手机号登录");
  }, undefined, { timeout: 12000 }).catch(() => {});
  const homeText = await p1.evaluate(() => document.body?.innerText || "");

  await p1.goto("https://creator.xiaohongshu.com/statistics/data-analysis");
  await p1.waitForFunction(() => document.querySelectorAll("table tr").length > 2, undefined, { timeout: 12000 }).catch(() => {});
  const extractRows = () => p1.evaluate(() =>
    [...document.querySelectorAll("table tr")].map(tr =>
      [...tr.querySelectorAll("th, td")].map(td => td.innerText.trim().replace(/\\s+/g, " "))
    )
  );
  const allRows = [...(await extractRows())];
  for (let pageNo = 2; pageNo <= 5; pageNo++) {
    const clicked = await p1.evaluate((targetPage) => {
      const items = [...document.querySelectorAll("li, button, span, div")].filter(
        el => el.innerText.trim() === String(targetPage) && el.closest("[class*=pag], [class*=Pag]")
      );
      if (items.length > 0) { items[items.length - 1].click(); return true; }
      return false;
    }, pageNo);
    if (!clicked) break;
    await p1.waitForFunction((prevFirst) => {
      const r1 = document.querySelectorAll("table tr")[1]?.innerText?.trim()?.replace(/\\s+/g, " ") || "";
      return r1 && !r1.includes(prevFirst.slice(0, 12));
    }, allRows[1]?.[0] || "", { timeout: 6000 }).catch(() => {});
    const nextRows = await extractRows();
    if (nextRows.length <= 1) break;
    for (const r of nextRows.slice(1)) allRows.push(r);
  }
  payload.data = { homeText, tableRows: allRows };
"""
    elif ptype == ip_report.PLATFORM_WECHAT:
        body = """
  await p1.goto("https://mp.weixin.qq.com/");
  await p1.waitForFunction(() => {
    const t = document.body?.innerText || "";
    return t.includes("总用户数") || t.includes("扫码登录") || t.includes("使用账号登录");
  }, undefined, { timeout: 12000 }).catch(() => {});
  const mpUrl = await p1.url();
  const homeText = await p1.evaluate(() => document.body?.innerText || "");
  const tm = mpUrl.match(/[?&]token=(\\d+)/);
  if (!tm) {
    payload.warnings.push("微信公众号后台未获取到登录 token（可能登录态失效需扫码）");
    payload.data = { homeText, publishPages: [] };
  } else {
    const publishPages = await p1.evaluate(async (tk) => {
      const pages = [];
      let begin = 0, total = 1;
      while (begin < total && pages.length < 6) {
        const u = `/cgi-bin/appmsgpublish?sub=list&begin=${begin}&count=20&token=${tk}&lang=zh_CN&f=json&ajax=1`;
        const resp = await fetch(u, { credentials: "include" });
        const data = await resp.json();
        pages.push(data);
        let pg = {};
        try { pg = JSON.parse(data.publish_page || "{}"); } catch (e) { pg = {}; }
        total = Number(pg.total_count || 0);
        if (!(pg.publish_list || []).length) break;
        begin += 20;
      }
      return pages;
    }, tm[1]);
    payload.data = { homeText, publishPages };
  }
"""
    else:
        body = f"""
  await p1.goto("https://x.com/{safe_handle}");
  await p1.waitForFunction(() => {{
    const t = document.body?.innerText || "";
    return t.includes("关注者") || t.includes("Followers");
  }}, undefined, {{ timeout: 14000 }}).catch(() => {{}});
  const prof = await p1.evaluate(() => {{
    const main = document.querySelector("main");
    const headerText = (main?.innerText || "").slice(0, 1200);
    const links = [...document.querySelectorAll('a[href*="/{safe_handle}/"]')].map(a => ({{
      href: a.getAttribute("href") || "",
      text: (a.innerText || "").trim()
    }}));
    const cards = [...document.querySelectorAll("article")].slice(0, 15).map(art => {{
      let statusId = "";
      for (const a of art.querySelectorAll('a[href*="/status/"]')) {{
        const m = (a.getAttribute("href") || "").match(/\\/status\\/(\\d+)/);
        if (m) {{ statusId = m[1]; break; }}
      }}
      const timeEl = art.querySelector("time");
      const analyticsAnchor = art.querySelector('a[href*="/analytics"]');
      const aria = [...art.querySelectorAll("[aria-label]")].map(e => e.getAttribute("aria-label")).filter(Boolean);
      const text = (art.innerText || "").replace(/\\s+/g, " ").trim();
      return {{
        statusId,
        datetime: timeEl ? (timeEl.getAttribute("datetime") || "") : "",
        views: analyticsAnchor ? (analyticsAnchor.innerText || "").trim() : "",
        isArticle: text.includes(" 文章 ") || Boolean(art.querySelector('[data-testid*="article"]')),
        text: text.slice(0, 260),
        aria
      }};
    }}).filter(c => c.statusId);
    return {{ headerText, links, cards }};
  }});
  let analyticsText = "";
  try {{
    await p1.goto("https://x.com/i/account_analytics");
    await p1.waitForFunction(() => {{
      const t = document.body?.innerText || "";
      return t.includes("展示量") || t.includes("Impressions") || t.includes("个人资料访问");
    }}, undefined, {{ timeout: 8000 }}).catch(() => {{}});
    analyticsText = await p1.evaluate(() => (document.querySelector("main")?.innerText || "").slice(0, 3000));
  }} catch (err) {{
    payload.warnings.push("X 分析概览页读取失败: " + String(err?.message || err));
  }}
  payload.data = {{ ...prof, analyticsText }};
"""

    return f"""
const SPACE = "{space_name}";
const spaces = await listTaskSpaces();
const entry = spaces.find((s) => s.name === SPACE);
const task = !entry
  ? await createTaskSpace(SPACE)
  : entry.ownership === "user"
    ? await claimTaskSpace(SPACE)
    : entry.ownership === "agentDelegatedToUser"
      ? await takeOverTaskSpace(SPACE)
      : await useTaskSpace(SPACE);
const payload = {{ data: null, warnings: [] }};
try {{
  const p1 = task.page("p1");
  {body}
}} finally {{
  await task.finish({{ keep: [] }}).catch(() => {{}});
}}
console.log("{MARKER_BEGIN}");
console.log(JSON.stringify(payload));
console.log("{MARKER_END}");
"""


def collect_platform_via_ego(ptype: int, x_handle: str, timeout_sec: int = 65) -> Dict[str, Any]:
    """按单平台独立调用 ego-browser，单台超时不影响其他平台且确保释放任务空间。"""
    ego_bin = _find_ego_binary()
    proc = subprocess.run(
        [ego_bin, "nodejs"],
        input=_script_for_platform(ptype, x_handle),
        text=True,
        capture_output=True,
        timeout=timeout_sec,
    )
    out = proc.stdout or ""
    m = re.search(rf"{re.escape(MARKER_BEGIN)}\s*(\{{.*?\}})\s*{re.escape(MARKER_END)}", out, re.DOTALL)
    if not m:
        tail = ((proc.stderr or "") + "\n" + out).strip()[-500:]
        raise RuntimeError(f"ego-browser 未返回结构化结果 (exit={proc.returncode}): {tail}")
    return json.loads(m.group(1))


def render_launchd_plist() -> bytes:
    """从 content_lines.json 的 schedule_times 与 launchd_label 单一真源生成 plist。"""
    cfg = content_lines.operating_report_config("personal")
    label = str(cfg.get("launchd_label") or "com.omnipost.ip_report")
    intervals = []
    for raw_t in cfg["schedule_times"]:
        hh, mm = raw_t.strip().split(":", 1)
        intervals.append({"Hour": int(hh), "Minute": int(mm)})

    doc = {
        "Label": label,
        "ProgramArguments": [
            str(OMNIPOST_DIR / ".venv" / "bin" / "python"),
            str(Path(__file__).resolve()),
            "--trigger",
            "launchd",
        ],
        "WorkingDirectory": str(PROJECT_DIR),
        "StartCalendarInterval": intervals,
        "StandardOutPath": str(REPORT_LOG_DIR / "launchd-out.log"),
        "StandardErrorPath": str(REPORT_LOG_DIR / "launchd-err.log"),
        "EnvironmentVariables": {
            "PATH": f"{Path.home() / '.local' / 'bin'}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": str(Path.home()),
            "PYTHONUNBUFFERED": "1",
        },
        "RunAtLoad": False,
        "KeepAlive": False,
        "ProcessType": "Background",
        "AbandonProcessGroup": True,
    }
    return plistlib.dumps(doc, fmt=plistlib.FMT_XML, sort_keys=False)


def is_launchd_loaded(label: str) -> bool:
    try:
        return subprocess.run(["launchctl", "list", label], capture_output=True, timeout=5).returncode == 0
    except Exception:
        return False


def _known_xhs_title_lookup(conn: sqlite3.Connection) -> Dict[str, Tuple[str, str]]:
    out: Dict[str, Tuple[str, str]] = {}
    for r in conn.execute("SELECT title, published_url, platform_item_id FROM publish_history WHERE platform_type=1"):
        t = effect_stats.normalize_title(str(r["title"] or ""))
        if not t:
            continue
        url = str(r["published_url"] or "").strip()
        nid = str(r["platform_item_id"] or "").strip()
        if not nid and url:
            m = re.search(r"/explore/([0-9a-fA-F]+)", url)
            if m:
                nid = m.group(1)
        if nid or url:
            out[t] = (nid, url)
    return out


def _write_report_files(report: Mapping[str, Any], now: datetime, log_dir: Path = REPORT_LOG_DIR) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    md_text = ip_report.render_ip_report_markdown(report)
    (log_dir / "latest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (log_dir / "latest.md").write_text(md_text, encoding="utf-8")
    (log_dir / f"report_{now:%Y-%m-%d}.md").write_text(md_text, encoding="utf-8")


def run_sync(
    *,
    db_path: Path = DEFAULT_DB,
    trigger_source: str = "cli",
    platforms: Optional[Sequence[int]] = None,
    report_only: bool = False,
    dry_run: bool = False,
    report_log_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """执行三端采集与报告重建（--dry-run 绝对零写库/零写盘；正式运行保证 finally 收口运行状态）。"""
    active_log_dir = Path(report_log_dir) if report_log_dir is not None else REPORT_LOG_DIR
    active_lock_file = active_log_dir / ".sync.lock"
    cfg = content_lines.operating_report_config("personal")
    target_platforms = list(platforms) if platforms else list(cfg["platforms"])
    x_handle = str(cfg.get("x_handle") or "").lstrip("@").strip()
    acct_defaults = cfg.get("account_defaults") or {}
    launchd_label = str(cfg.get("launchd_label") or "com.omnipost.ip_report")
    now = datetime.now()
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")
    snap_date = now.strftime("%Y-%m-%d")

    if report_only:
        if dry_run and not Path(db_path).is_file():
            return {"status": "ok", "platforms_synced": [], "items_upserted": 0, "errors": [], "report": None}
        report = ip_report.build_ip_operating_report(
            db_path, now=now, launchd_loaded=is_launchd_loaded(launchd_label)
        )
        if not dry_run:
            _write_report_files(report, now, active_log_dir)
        return {"status": "ok", "platforms_synced": [], "items_upserted": 0, "errors": [], "report": report}

    if dry_run:
        errors: List[str] = []
        synced: List[int] = []
        count = 0
        for ptype in target_platforms:
            try:
                res = collect_platform_via_ego(ptype, x_handle=x_handle)
                errors.extend(str(w) for w in (res.get("warnings") or []) if w)
                data = res.get("data") or {}
                if ptype == ip_report.PLATFORM_XHS:
                    ip_report.parse_xhs_creator_home_text(data.get("homeText") or "", acct_defaults.get("1", ""))
                    count += len(ip_report.parse_xhs_notes_table_rows(data.get("tableRows") or []))
                elif ptype == ip_report.PLATFORM_WECHAT:
                    ip_report.parse_wechat_mp_home_text(data.get("homeText") or "", acct_defaults.get("12", ""))
                    for pg in data.get("publishPages") or []:
                        count += len(effect_stats.parse_wechat_publish_response(pg))
                elif ptype == ip_report.PLATFORM_X:
                    px = ip_report.parse_x_live_payload(data, handle=x_handle)
                    count += len(px["items"])
                synced.append(ptype)
            except Exception as exc:
                errors.append(f"平台 {ptype} 预演采集异常: {exc}")
        status = "failed" if (not synced and errors) else ("partial_error" if errors else "ok")
        return {"status": status, "platforms_synced": synced, "items_upserted": count, "errors": errors, "report": None}

    active_log_dir.mkdir(parents=True, exist_ok=True)
    with active_lock_file.open("w", encoding="utf-8") as lock_fh:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise IpReportSyncBusyError("个人 IP 运营报告正在同步中，请稍候刷新查看") from exc

        errors = []
        synced_platforms: List[int] = []
        items_upserted = 0

        with sqlite3.connect(str(db_path)) as conn:
            conn.row_factory = sqlite3.Row
            ip_report.ensure_ip_report_schema(conn, Path(db_path))
            run_id = ip_report.start_report_run(conn, trigger_source, now_str)

        try:
            for ptype in target_platforms:
                try:
                    ego_res = collect_platform_via_ego(ptype, x_handle=x_handle)
                    errors.extend(str(w) for w in (ego_res.get("warnings") or []) if w)
                    pdata = ego_res.get("data") or {}
                except Exception as exc:
                    pdata = None
                    errors.append(f"平台 {ptype} ego-browser 采集失败: {exc}")

                # 每个平台独立事务提交，单平台异常不回滚其他平台已落库数据
                try:
                    with sqlite3.connect(str(db_path)) as conn:
                        conn.row_factory = sqlite3.Row
                        plat_ok = False
                        if ptype == ip_report.PLATFORM_XHS and isinstance(pdata, dict):
                            home_info = ip_report.parse_xhs_creator_home_text(
                                pdata.get("homeText") or "", acct_defaults.get("1", "")
                            )
                            ip_report.upsert_account_snapshot(
                                conn,
                                platform_type=ip_report.PLATFORM_XHS,
                                snapshot_date=snap_date,
                                account_name=home_info["account_name"],
                                followers=home_info["followers"],
                                following=home_info["following"],
                                impressions_7d=home_info["impressions_7d"],
                                views_7d=home_info["views_7d"],
                                ctr_7d=home_info["ctr_7d"],
                                profile_visits_7d=home_info["profile_visits_7d"],
                                net_follows_7d=home_info["net_follows_7d"],
                                extra=home_info["extra"],
                                fetched_at=now_str,
                            )
                            notes = ip_report.parse_xhs_notes_table_rows(
                                pdata.get("tableRows") or [], _known_xhs_title_lookup(conn)
                            )
                            if not notes:
                                errors.append("小红书笔记列表为空（未提取到已发笔记行）")
                            for n in notes:
                                effect_stats.apply_snapshots(
                                    conn,
                                    platform_type=ip_report.PLATFORM_XHS,
                                    platform_name="小红书",
                                    item_id=n["item_id"],
                                    title=n["title"],
                                    episode=None,
                                    published_url=n["published_url"],
                                    published_at=n["published_at"],
                                    metrics=n["metrics"],
                                    extra=n["extra"],
                                    note=n["note"],
                                    now=now,
                                )
                            items_upserted += len(notes)
                            plat_ok = True

                        elif ptype == ip_report.PLATFORM_WECHAT and isinstance(pdata, dict):
                            mp_home = ip_report.parse_wechat_mp_home_text(
                                pdata.get("homeText") or "", acct_defaults.get("12", "")
                            )
                            ip_report.upsert_account_snapshot(
                                conn,
                                platform_type=ip_report.PLATFORM_WECHAT,
                                snapshot_date=snap_date,
                                account_name=mp_home["account_name"],
                                followers=mp_home["followers"],
                                total_posts=mp_home["total_posts"],
                                extra=mp_home["extra"],
                                fetched_at=now_str,
                            )
                            seen_wc: set[str] = set()
                            for pg in pdata.get("publishPages") or []:
                                if not isinstance(pg, dict):
                                    continue
                                for art in effect_stats.parse_wechat_publish_response(pg):
                                    if art["item_id"] in seen_wc:
                                        continue
                                    seen_wc.add(art["item_id"])
                                    note = effect_stats.PLATFORM_NOTES[12] + ("；后台标记已删除" if art["deleted"] else "")
                                    effect_stats.apply_snapshots(
                                        conn,
                                        platform_type=ip_report.PLATFORM_WECHAT,
                                        platform_name="微信公众号",
                                        item_id=art["item_id"],
                                        title=art["title"],
                                        episode=None,
                                        published_url=art["published_url"],
                                        published_at=art["published_at"],
                                        metrics=art["metrics"],
                                        extra=art["extra"],
                                        note=note,
                                        now=now,
                                    )
                            items_upserted += len(seen_wc)
                            plat_ok = True

                        elif ptype == ip_report.PLATFORM_X:
                            live_kind_map: Dict[str, str] = {}
                            parsed_x: Optional[Dict[str, Any]] = None
                            if isinstance(pdata, dict):
                                parsed_x = ip_report.parse_x_live_payload(pdata, handle=x_handle)
                                for it in parsed_x["items"]:
                                    live_kind_map[it["item_id"]] = it["post_kind"]
                                ip_report.upsert_account_snapshot(
                                    conn,
                                    platform_type=ip_report.PLATFORM_X,
                                    snapshot_date=snap_date,
                                    account_name=parsed_x["account_name"],
                                    followers=parsed_x["followers"],
                                    verified_followers=parsed_x["verified_followers"],
                                    following=parsed_x["following"],
                                    total_posts=parsed_x["total_posts"],
                                    fetched_at=now_str,
                                )
                                plat_ok = True

                            csv_glob = str(cfg.get("x_csv_glob") or "")
                            csv_files = [Path(p) for p in glob.glob(csv_glob)] if csv_glob else []
                            if csv_files:
                                items_upserted += ip_report.ingest_x_csv_files(
                                    conn, csv_files, now=now, live_original_ids=live_kind_map, x_handle=x_handle
                                )
                                plat_ok = True
                            if parsed_x and parsed_x["items"]:
                                items_upserted += ip_report.merge_x_live_items(conn, parsed_x["items"], now=now)
                                plat_ok = True

                        conn.commit()
                        if plat_ok and ptype not in synced_platforms:
                            synced_platforms.append(ptype)
                except Exception as exc:
                    errors.append(f"平台 {ptype} 解析或落库异常: {exc}")
        finally:
            status = "failed" if (not synced_platforms and errors) else ("partial_error" if errors else "ok")
            with sqlite3.connect(str(db_path)) as conn:
                ip_report.finish_report_run(
                    conn,
                    run_id=run_id,
                    finished_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    status=status,
                    platforms_synced=synced_platforms,
                    items_upserted=items_upserted,
                    errors=errors,
                    summary={"platforms_synced": synced_platforms, "items_upserted": items_upserted},
                )

        report = ip_report.build_ip_operating_report(
            db_path, now=datetime.now(), launchd_loaded=is_launchd_loaded(launchd_label)
        )
        _write_report_files(report, now, active_log_dir)
        return {
            "status": status,
            "platforms_synced": synced_platforms,
            "items_upserted": items_upserted,
            "errors": errors,
            "report": report,
        }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="同步个人 IP 三端数据并更新运营报告")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="SQLite 数据库路径")
    parser.add_argument("--platforms", default="", help="逗号分隔平台码（默认读 content_lines.json）")
    parser.add_argument("--trigger", default="cli", choices=("cli", "manual", "launchd"))
    parser.add_argument("--report-only", action="store_true", help="仅基于当前本地库重新生成报告")
    parser.add_argument("--dry-run", action="store_true", help="只读预演采集，零写库零写盘")
    parser.add_argument("--render-plist", default="", help="从 content_lines.json 生成 LaunchAgent plist 到指定路径（传 - 输出到 stdout）")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON")
    args = parser.parse_args(argv)

    if args.render_plist:
        plist_bytes = render_launchd_plist()
        if args.render_plist == "-":
            sys.stdout.buffer.write(plist_bytes)
        else:
            out_p = Path(args.render_plist).expanduser().resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_bytes(plist_bytes)
        return 0

    plats: Optional[List[int]] = None
    if args.platforms.strip():
        try:
            plats = [int(x.strip()) for x in args.platforms.split(",") if x.strip()]
        except ValueError:
            print("❌ --platforms 必须是逗号分隔的整数（如 1,12,16）", file=sys.stderr)
            return 2

    try:
        res = run_sync(
            db_path=Path(args.db),
            trigger_source=args.trigger,
            platforms=plats,
            report_only=args.report_only,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        print(f"❌ 同步失败: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"状态: {res['status']} | 平台: {res.get('platforms_synced', [])} | 更新条目: {res['items_upserted']}")
        for err in res.get("errors") or []:
            print(f"⚠️ {err}", file=sys.stderr)
        if not args.dry_run:
            print(f"报告已落盘: {REPORT_LOG_DIR / 'latest.md'}")
    return 0 if res["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
