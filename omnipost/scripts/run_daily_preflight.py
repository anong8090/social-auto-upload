#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日双线发稿对账 + 已绑账号选台容量预检调度入口。

核心对账逻辑位于 myUtils/daily_reconcile.py；本脚本负责互斥锁、超时预算、
飞书告警去重投递、存活检测（--status-check）与静默效果回收挂接。

退出码：
  0 = 全部正常 / 当日已完成
  1 = 发现待处理缺口或账号异常（已记录并按规则告警）
  2 = 配置或参数错误
  3 = 运行故障或告警投递结果未知
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import signal
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = OMNIPOST_DIR.parent
sys.path.insert(0, str(OMNIPOST_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from conf import BASE_DIR  # noqa: E402
from myUtils import content_lines, daily_reconcile  # noqa: E402
from myUtils.daily_reconcile import (  # noqa: E402,F401
    build_reconcile_report,
    check_bound_accounts_and_capacity,
    parse_feishu_ledger_csv,
    reconcile_general_line,
    reconcile_personal_line,
)
import preflight_notify  # noqa: E402

DB_PATH = Path(BASE_DIR) / "db" / "database.db"
LOGS_DIR = PROJECT_DIR / "logs" / "preflight"
RUN_LOG_PATH = LOGS_DIR / "runs.jsonl"
STATE_DIR = LOGS_DIR / ".state"
CONFIG_PATH = preflight_notify.CONFIG_PATH

WINDOW_TIME = "08:30"
DEADLINE_TIME = "08:45"
MONITOR_GRACE_SECONDS = 600
MAX_RUNTIME_SECONDS = 120
MAX_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = (0, 2, 5)
ESCALATION_AFTER_DAYS = 2
SUCCEEDED_STATES = frozenset({"success", "attention_needed"})

# 每日效果回收只含这三家。贴吧（10）用户明确先不补，也不要每天去撞安全验证。
DAILY_EFFECT_PLATFORMS = (9, 11, 12)
EFFECT_STATS_LOG_DIR = PROJECT_DIR / "logs" / "effect_stats"


def _now() -> datetime:
    return datetime.now()


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError):
        return {"state": "needs_human_check", "reason": "状态文件不可读或格式异常"}
    return payload if isinstance(payload, dict) else {"state": "needs_human_check", "reason": "状态文件格式异常"}


def _append_run_log(record: Dict[str, Any]) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    with open(RUN_LOG_PATH, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def _rule_version() -> str:
    parts = [
        Path(__file__).resolve(),
        Path(daily_reconcile.__file__).resolve(),
        OMNIPOST_DIR / "myUtils" / "preflight.py",
        OMNIPOST_DIR / "myUtils" / "content_lines.py",
        OMNIPOST_DIR / "myUtils" / "content_lines.json",
        Path(preflight_notify.__file__).resolve(),
    ]
    digest = hashlib.sha256()
    for path in parts:
        digest.update(str(path).encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def _dedupe_key(now: datetime, rule_version: str, reconcile_date: str) -> str:
    raw = json.dumps(
        {
            "category": "daily-reconcile-and-preflight",
            "window": f"{now:%Y-%m-%d} {WINDOW_TIME}",
            "reconcile_date": reconcile_date,
            "target": str(DB_PATH),
            "rule_version": rule_version,
        },
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _load_config() -> Tuple[Optional[str], Optional[str]]:
    webhook, secret = preflight_notify.resolve_lark_settings(None, CONFIG_PATH)
    if webhook:
        webhook = preflight_notify.validate_webhook(webhook)
    return webhook, secret


def _validate_reconcile_configs() -> None:
    content_lines.daily_reconcile_config("general")
    content_lines.daily_reconcile_config("personal")


def _always_send_summary(cli_flag: bool) -> bool:
    if cli_flag:
        return True
    file_values = preflight_notify.env_file_values(CONFIG_PATH)
    raw = (os.environ.get("LARK_ALWAYS_SUMMARY") or file_values.get("LARK_ALWAYS_SUMMARY") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _effect_stats_enabled(cli_flag: bool) -> bool:
    """默认关闭基于旧 cookiesFile 的无头浏览器效果回收，避免每日空转 70 秒；支持显式开启。"""
    if cli_flag:
        return True
    file_values = preflight_notify.env_file_values(CONFIG_PATH)
    raw = (os.environ.get("LARK_ENABLE_EFFECT_STATS") or file_values.get("LARK_ENABLE_EFFECT_STATS") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def read_feishu_general_ledger(target_date: str, ledger_cfg: Dict[str, Any]) -> Dict[str, Any]:
    return daily_reconcile.read_feishu_general_ledger(
        target_date, ledger_cfg, env_values=preflight_notify.env_file_values(CONFIG_PATH)
    )


def _needs_attention_exit(failed: List[Dict[str, Any]], summary: Dict[str, Any]) -> bool:
    """退出码 1 只看已绑账号故障、选台容量不足与昨日双线对账异常。效果回收失败不计入。"""
    return bool(
        failed
        or summary.get("capacity_issues_count", 0) > 0
        or summary.get("reconcile_issues_count", 0) > 0
    )


def _write_effect_failure(outcome: Dict[str, Any]) -> None:
    EFFECT_STATS_LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = EFFECT_STATS_LOG_DIR / f"daily_fail_{_now():%Y%m%d_%H%M%S}.json"
    payload = {
        "fetched_at": _now().strftime("%Y-%m-%d %H:%M:%S"),
        "daily": True, "ok": False,
        "platforms": outcome.get("platforms"),
        "exit_code": outcome.get("exit_code"),
        "error": outcome.get("error"),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    outcome["log"] = str(path)


def _run_effect_stats() -> Dict[str, Any]:
    """回收知乎、微博、公众号效果（不打开贴吧、不发飞书、不改退出码）。"""
    import asyncio
    import collect_effect_stats

    started = time.monotonic()
    outcome: Dict[str, Any] = {"ok": False, "platforms": list(DAILY_EFFECT_PLATFORMS), "exit_code": None, "error": None}
    try:
        if 10 in DAILY_EFFECT_PLATFORMS:
            raise RuntimeError("每日效果回收不得包含贴吧")
        outcome["exit_code"] = asyncio.run(collect_effect_stats.collect(list(DAILY_EFFECT_PLATFORMS), False))
        outcome["ok"] = outcome["exit_code"] == 0
        if not outcome["ok"]:
            outcome["error"] = f"collect 退出码 {outcome['exit_code']}"
            _write_effect_failure(outcome)
    except Exception as exc:  # noqa: BLE001
        outcome["error"] = f"{exc.__class__.__name__}: {exc}"[:300]
        _write_effect_failure(outcome)
        print(f"⚠️ 效果回收异常: {outcome['error']}", file=sys.stderr)
    outcome["elapsed_seconds"] = round(time.monotonic() - started, 1)
    return outcome


def _consecutive_failure_days(now: datetime, issue_signature: str) -> int:
    if not issue_signature:
        return 0
    days = 0
    for offset in range(1, 8):
        data = _read_json(LOGS_DIR / f"{(now - timedelta(days=offset)):%Y-%m-%d}.json")
        if not data:
            break
        prior_sig = str(data.get("issue_signature") or "")
        if prior_sig and prior_sig == issue_signature:
            days += 1
        else:
            break
    return days


def _mark_resolved_issues(now: datetime, reconcile_date: str, prior_result: Optional[Dict[str, Any]]) -> None:
    """当日本轮修复跑绿后解除同日同对账日期的告警标记，避免同日再次复发被静默跳过。"""
    if not prior_result:
        return
    prior_sig = str(prior_result.get("issue_signature") or "")
    if prior_sig:
        preflight_notify.mark_issue_resolved(
            STATE_DIR, f"daily-alert|{now:%Y-%m-%d}|{reconcile_date}|{prior_sig}", now=now
        )


def _execute_checks_with_timeout(
    db_path: Path, base_dir: Path, project_dir: Path, reconcile_date: str,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    started = time.monotonic()

    def _timeout(_signum: int, _frame: Any) -> None:
        raise TimeoutError(f"每日对账预检超过 {MAX_RUNTIME_SECONDS}s 预算")

    alarm_armed = False
    previous_handler: Any = None
    try:
        previous_handler = signal.signal(signal.SIGALRM, _timeout)
        signal.setitimer(signal.ITIMER_REAL, MAX_RUNTIME_SECONDS)
        alarm_armed = True
    except (ValueError, AttributeError, OSError):
        alarm_armed = False
    try:
        account_check = check_bound_accounts_and_capacity(db_path, base_dir)
        general_report = reconcile_general_line(db_path, reconcile_date, ledger_reader=read_feishu_general_ledger)
        personal_report = reconcile_personal_line(db_path, project_dir, reconcile_date)
    finally:
        if alarm_armed:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous_handler)
    elapsed = time.monotonic() - started
    if elapsed > MAX_RUNTIME_SECONDS:
        raise TimeoutError(f"每日对账预检耗时 {elapsed:.1f}s，超过 {MAX_RUNTIME_SECONDS}s 预算")
    return account_check, general_report, personal_report


def _run_dry(reconcile_date: str) -> int:
    account_check, general_report, personal_report = _execute_checks_with_timeout(
        DB_PATH, Path(BASE_DIR), PROJECT_DIR, reconcile_date
    )
    report_text, action_items = build_reconcile_report(
        reconcile_date=reconcile_date,
        account_check=account_check,
        general_report=general_report,
        personal_report=personal_report,
        escalation_after_days=ESCALATION_AFTER_DAYS,
    )
    print(report_text)
    return 1 if action_items else 0


def _run_once(args: argparse.Namespace, task_id: str, window: str, now: datetime, reconcile_date: str) -> int:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    # POSIX flock 绑定打开的 inode，死进程由内核自动释放，绝不 unlink 锁文件以免击穿互斥
    lock_path = STATE_DIR / "daily-preflight.lock"

    started_at = now.isoformat(timespec="seconds")
    config_error = ""
    webhook: Optional[str] = None
    secret: Optional[str] = None
    try:
        _validate_reconcile_configs()
        webhook, secret = _load_config()
    except (ValueError, OSError, content_lines.ContentLineConfigError) as exc:
        config_error = preflight_notify.redact_error(exc, None, None)
        print(f"❌ 配置错误: {config_error}", file=sys.stderr)

    record_base = {
        "task_id": task_id, "dedupe_key": task_id,
        "category": "daily-reconcile-and-preflight",
        "window": window, "date": now.strftime("%Y-%m-%d"),
        "reconcile_date": reconcile_date, "target": str(DB_PATH),
        "rule_version": _rule_version(), "evaluation_version": "reconcile-v2",
        "pid": os.getpid(), "config_source": str(CONFIG_PATH),
    }
    result_path = LOGS_DIR / f"{record_base['date']}.json"

    with open(lock_path, "a+", encoding="utf-8") as lock_handle:
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not args.quiet:
                print("已有同一目标每日对账预检正在运行，本次退出")
            return 0
        try:
            os.chmod(lock_path, 0o600)
        except OSError:
            pass
        lock_handle.seek(0)
        lock_handle.truncate()
        lock_handle.write(f"pid={os.getpid()} task_id={task_id} started_at={started_at}\n")
        lock_handle.flush()

        # 先备份覆写前的当日结果，防止本轮意外故障冲掉当日早先已成功的结果文件
        prior_result = _read_json(result_path)

        _atomic_write_json(result_path, {
            **record_base, "state": "running", "attempts": 0,
            "started_at": started_at, "finished_at": None, "error_reason": None,
        })
        _append_run_log({
            **record_base, "state": "running", "attempts": 0, "started_at": started_at,
            "deadline": f"{record_base['date']} {DEADLINE_TIME}",
            "budget_seconds": MAX_RUNTIME_SECONDS, "max_attempts": MAX_ATTEMPTS,
        })

        attempts = 0
        account_check: Dict[str, Any] = {"results": [], "capacity_issues": []}
        general_report: Optional[Dict[str, Any]] = None
        personal_report: Optional[Dict[str, Any]] = None
        error_reason = config_error

        if not config_error:
            for attempt in range(1, MAX_ATTEMPTS + 1):
                attempts = attempt
                try:
                    account_check, general_report, personal_report = _execute_checks_with_timeout(
                        DB_PATH, Path(BASE_DIR), PROJECT_DIR, reconcile_date
                    )
                    error_reason = ""
                    break
                except content_lines.ContentLineConfigError as exc:
                    config_error = preflight_notify.redact_error(exc, webhook, secret)
                    error_reason = config_error
                    break
                except (TimeoutError, OSError, sqlite3.OperationalError) as exc:
                    error_reason = preflight_notify.redact_error(exc, webhook, secret)
                    if attempt < MAX_ATTEMPTS:
                        time.sleep(RETRY_BACKOFF_SECONDS[attempt])
                except Exception as exc:  # noqa: BLE001
                    error_reason = preflight_notify.redact_error(exc, webhook, secret)
                    break

        if config_error:
            effect_result = {
                "ok": False, "skipped": True, "platforms": list(DAILY_EFFECT_PLATFORMS),
                "exit_code": None, "error": "skipped_on_config_error",
            }
        elif _effect_stats_enabled(bool(getattr(args, "with_effect_stats", False))):
            effect_result = _run_effect_stats()
        else:
            effect_result = {
                "ok": None, "skipped": True, "platforms": [],
                "exit_code": None, "error": "disabled_by_default_under_ego",
            }
        results = account_check.get("results") or []
        failed = [r for r in results if not r.get("ok")]

        _, pre_items = build_reconcile_report(
            reconcile_date=reconcile_date, account_check=account_check,
            general_report=general_report, personal_report=personal_report,
            error_reason=error_reason, escalation_after_days=ESCALATION_AFTER_DAYS,
        )
        issue_signature = hashlib.sha256("\n".join(pre_items).encode("utf-8")).hexdigest()[:16] if pre_items else ""
        streak = 1 + _consecutive_failure_days(now, issue_signature) if pre_items else 0
        report_text, action_items = build_reconcile_report(
            reconcile_date=reconcile_date, account_check=account_check,
            general_report=general_report, personal_report=personal_report,
            error_reason=error_reason, streak=max(streak, 1),
            escalation_after_days=ESCALATION_AFTER_DAYS,
        )

        status = "failed" if error_reason else ("attention_needed" if action_items else "success")
        notify_state = "skipped"
        notify_reason = ""
        if bool(action_items) or _always_send_summary(bool(args.send_summary)):
            notify_key = (
                f"daily-alert|{now:%Y-%m-%d}|{reconcile_date}|{issue_signature}"
                if action_items else f"daily-ok|{now:%Y-%m-%d}|{reconcile_date}"
            )
            notify_state, notify_reason = preflight_notify.notify_once(
                STATE_DIR, notify_key, webhook, secret, report_text,
            )
        if not action_items:
            _mark_resolved_issues(now, reconcile_date, prior_result)
        if notify_state == "unknown":
            status = "needs_human_check"
        if notify_state == "not_configured" and action_items:
            print("⚠️ 发现待处理异常，但未配置飞书 Webhook；仅写本地结果", file=sys.stderr)

        reconcile_issues = list((general_report or {}).get("issues") or []) + list((personal_report or {}).get("issues") or [])
        summary = {
            "ok": sum(1 for r in results if r.get("ok")),
            "failed": len(failed),
            "capacity_issues_count": len(account_check.get("capacity_issues") or []),
            "reconcile_date": reconcile_date,
            "reconcile_issues_count": len(reconcile_issues),
            "general_published": (general_report or {}).get("published_count", 0),
            "general_target": (general_report or {}).get("daily_target", 0),
            "general_rest_day": bool((general_report or {}).get("rest_day")),
            "general_stuck_drafts": (general_report or {}).get("stuck_drafts", []),
            "general_ledger_ok": bool(((general_report or {}).get("ledger") or {}).get("ok")),
            "general_ledger_found": bool(((general_report or {}).get("ledger") or {}).get("found")),
            "personal_published": (personal_report or {}).get("published_count", 0),
            "personal_target": (personal_report or {}).get("daily_target", 0),
            "personal_drafts": len((personal_report or {}).get("draft_titles") or []),
            "effect_stats_skipped": bool(effect_result.get("skipped")),
            "effect_stats_ok": effect_result.get("ok"),
            "effect_stats_exit_code": effect_result.get("exit_code"),
            "effect_stats_error": effect_result.get("error"),
            "effect_stats_platforms": effect_result.get("platforms"),
        }
        finished_at = _now().isoformat(timespec="seconds")
        result_payload = {
            **record_base, "state": status, "attempts": attempts,
            "started_at": started_at, "finished_at": finished_at, "checked_at": finished_at,
            "issue_signature": issue_signature or None, "action_items": action_items,
            "report_text": report_text, "summary": summary, "results": results,
            "general_reconcile": general_report, "personal_reconcile": personal_report,
            "artifact": str(result_path), "notification_state": notify_state,
            "notification_sent": notify_state == "sent",
            "notification_reason": notify_reason or None,
            "error_reason": error_reason or None, "access": "readonly-reconcile",
        }
        if not error_reason:
            _atomic_write_json(result_path, result_payload)
        elif prior_result and prior_result.get("state") in SUCCEEDED_STATES:
            _atomic_write_json(result_path, prior_result)
            result_payload["artifact"] = str(STATE_DIR / f"failed-{task_id}.json")
            _atomic_write_json(STATE_DIR / f"failed-{task_id}.json", result_payload)
        else:
            _atomic_write_json(result_path, result_payload)

        _append_run_log({
            **record_base, "state": status, "attempts": attempts,
            "started_at": started_at, "finished_at": finished_at,
            "deadline": f"{record_base['date']} {DEADLINE_TIME}",
            "budget_seconds": MAX_RUNTIME_SECONDS, "max_attempts": MAX_ATTEMPTS,
            "summary": summary, "notification_state": notify_state,
            "notification_sent": notify_state == "sent",
            "notification_reason": notify_reason or None,
            "error_reason": error_reason or None,
            "result_artifact": result_payload["artifact"],
        })
        if status in SUCCEEDED_STATES or status == "failed":
            _atomic_write_json(STATE_DIR / f"last-completed-{record_base['date']}.json", {
                "window": window, "reconcile_date": reconcile_date,
                "task_id": task_id, "state": status,
                "finished_at": finished_at, "result_artifact": result_payload["artifact"],
            })

        if config_error:
            return 2
        if error_reason:
            print(f"❌ 每日对账预检运行失败: {error_reason}", file=sys.stderr)
            return 3
        if notify_state == "unknown":
            print(f"⚠️ 告警投递结果未知，需人工核查: {notify_reason}", file=sys.stderr)
            return 3
        if not args.quiet:
            print(report_text)
        return 1 if _needs_attention_exit(failed, summary) else 0


def _status_check(
    args: argparse.Namespace, task_id: str, window: str, today: datetime, reconcile_date: str,
) -> int:
    deadline = datetime.strptime(f"{today:%Y-%m-%d} {DEADLINE_TIME}", "%Y-%m-%d %H:%M")
    now = _now()
    monitor_state_path = STATE_DIR / "monitor-state.json"
    monitor_state = _read_json(monitor_state_path) or {}
    if monitor_state.get("date") != today.strftime("%Y-%m-%d"):
        monitor_state = {"date": today.strftime("%Y-%m-%d"), "state": "waiting"}
    monitor_started = monitor_state.get("started_at") or now.isoformat(timespec="seconds")
    monitor_state["started_at"] = monitor_started
    if now < deadline and (now - datetime.fromisoformat(monitor_started)).total_seconds() < MONITOR_GRACE_SECONDS and not args.force:
        monitor_state["state"] = "waiting"
        _atomic_write_json(monitor_state_path, monitor_state)
        return 0
    if monitor_state.get("state") == "completed" and not args.force:
        return 0

    config_problem = ""
    webhook: Optional[str] = None
    secret: Optional[str] = None
    try:
        _validate_reconcile_configs()
        webhook, secret = _load_config()
    except (ValueError, OSError, content_lines.ContentLineConfigError) as exc:
        config_problem = f"告警配置不可用: {preflight_notify.redact_error(exc, None, None)}"
    try:
        rule_version = _rule_version()
    except Exception as exc:  # noqa: BLE001
        rule_version = None
        config_problem = config_problem or f"规则版本无法计算: {preflight_notify.redact_error(exc, None, None)}"

    result = _read_json(LOGS_DIR / f"{today:%Y-%m-%d}.json")
    problem = config_problem
    if not problem:
        if result is None:
            problem = "未发现当日对账预检结果，疑似漏跑或任务卡死"
        elif (
            result.get("window") != window
            or result.get("reconcile_date") != reconcile_date
            or result.get("rule_version") != rule_version
        ):
            problem = "当日结果的任务窗口、对账日期或规则版本不匹配"
        elif result.get("state") == "running":
            problem = "当日对账预检仍为 running，疑似任务卡死或崩溃"
        elif result.get("state") in {"failed", "needs_human_check"}:
            problem = f"当日对账预检状态为 {result.get('state')}：{result.get('error_reason') or '需人工核查'}"
        elif not result.get("finished_at"):
            problem = "当日对账预检结果缺少完成时间，疑似卡死"
    if not problem:
        monitor_state["state"] = "completed"
        monitor_state["completed_at"] = now.isoformat(timespec="seconds")
        _atomic_write_json(monitor_state_path, monitor_state)
        if not args.quiet:
            print(f"✅ {today:%Y-%m-%d} {WINDOW_TIME} 每日对账预检已在截止前完成")
        return 0

    state, reason = preflight_notify.notify_once(
        STATE_DIR, f"watchdog|{window}|{problem}", webhook, secret,
        (
            "🚨 每日对账预检存活检测异常\n"
            f"- 问题：{problem}\n"
            f"- 检查窗口：{window}，截止：{deadline:%Y-%m-%d %H:%M}\n"
            f"- 证据：logs/preflight/runs.jsonl、logs/preflight/{today:%Y-%m-%d}.json\n"
            "- 建议：检查 launchctl print gui/$(id -u)/com.helicloud.preflight 与 launchd 日志后人工补跑。\n"
            f"- 任务 ID：{task_id}"
        ),
    )
    _append_run_log({
        "task_id": f"watchdog-{task_id}", "category": "preflight-watchdog",
        "window": window, "state": "attention_needed" if state == "sent" else "needs_human_check",
        "checked_at": now.isoformat(timespec="seconds"), "problem": problem,
        "notification_state": state, "notification_reason": reason or None,
    })
    monitor_state.update(
        state="attention_needed" if state == "sent" else "needs_human_check",
        problem=problem, updated_at=now.isoformat(timespec="seconds"),
    )
    _atomic_write_json(monitor_state_path, monitor_state)
    print(f"⚠️ {problem}；存活检测告警状态：{state}", file=sys.stderr)
    return 3


def _validate_iso_date(raw: str) -> str:
    try:
        date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"日期格式必须为 YYYY-MM-DD，收到: {raw!r}") from exc
    return raw


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="每日 08:30 双线发稿对账与账号容量预检")
    parser.add_argument("--config-check", action="store_true", help="检查飞书 Webhook 与对账配置，不执行预检")
    parser.add_argument("--status-check", action="store_true", help="检查当日窗口是否按时完成")
    parser.add_argument("--force", action="store_true", help="忽略当日去重缓存或 08:45 截止时间重新执行")
    parser.add_argument("--dry-run", action="store_true", help="严格只读预演对账结果，不写文件、不发飞书")
    parser.add_argument("--reconcile-date", default="", help="指定对账日期 YYYY-MM-DD（须配合 --dry-run）")
    parser.add_argument("--send-summary", action="store_true", help="即使全绿无异常也推送 3 行极简对账单")
    parser.add_argument("--with-effect-stats", action="store_true", help="显式附带运行旧 cookiesFile 效果回收（默认关闭）")
    parser.add_argument("--quiet", "-q", action="store_true", help="正常时静默终端输出")
    args = parser.parse_args(argv)

    if args.config_check:
        try:
            _validate_reconcile_configs()
            webhook, secret = _load_config()
            if not webhook:
                print(f"❌ 未配置 LARK_WEBHOOK_URL（配置文件 {CONFIG_PATH}）", file=sys.stderr)
                return 2
        except (ValueError, OSError, content_lines.ContentLineConfigError) as exc:
            print(f"❌ 配置错误: {preflight_notify.redact_error(exc, None, None)}", file=sys.stderr)
            return 2
        if not args.quiet:
            print(f"✅ 对账与 Webhook 配置可用（{'已配置签名密钥' if secret else '未配置签名密钥'}，URL 已隐藏）")
        return 0

    if not DB_PATH.exists():
        print(f"❌ 数据库不存在: {DB_PATH}", file=sys.stderr)
        return 2

    try:
        _validate_reconcile_configs()
    except content_lines.ContentLineConfigError as exc:
        print(f"❌ 内容线对账配置错误: {exc}", file=sys.stderr)
        return 2

    today = _now()
    default_reconcile_date = (today - timedelta(days=1)).strftime("%Y-%m-%d")
    explicit_date = args.reconcile_date.strip()
    try:
        reconcile_date = _validate_iso_date(explicit_date) if explicit_date else default_reconcile_date
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 2

    if explicit_date and not args.dry_run:
        print(
            "❌ --reconcile-date 仅供只读回查，请配合 --dry-run 使用，防止污染当日正式巡检状态与误发历史告警",
            file=sys.stderr,
        )
        return 2

    if args.dry_run:
        try:
            return _run_dry(reconcile_date)
        except content_lines.ContentLineConfigError as exc:
            print(f"❌ 内容线对账配置错误: {exc}", file=sys.stderr)
            return 2
        except Exception as exc:  # noqa: BLE001
            print(f"❌ 只读预演失败: {preflight_notify.redact_error(exc, None, None)}", file=sys.stderr)
            return 3

    try:
        rule_version = _rule_version()
    except Exception as exc:  # noqa: BLE001
        print(f"❌ 规则版本无法计算: {preflight_notify.redact_error(exc, None, None)}", file=sys.stderr)
        return 2

    window = f"{today:%Y-%m-%d} {WINDOW_TIME}"
    task_id = _dedupe_key(today, rule_version, reconcile_date)
    if args.status_check:
        return _status_check(args, task_id, window, today, reconcile_date)

    existing = _read_json(LOGS_DIR / f"{today:%Y-%m-%d}.json")
    if (
        not args.force
        and existing
        and existing.get("state") in SUCCEEDED_STATES
        and existing.get("window") == window
        and existing.get("reconcile_date") == reconcile_date
        and existing.get("rule_version") == rule_version
    ):
        if not args.quiet:
            print(f"当日窗口已完成对账预检（任务 {task_id}），跳过重复执行")
        return 0
    return _run_once(args, task_id, window, today, reconcile_date)


if __name__ == "__main__":
    raise SystemExit(main())
