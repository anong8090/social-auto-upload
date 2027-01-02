# -*- coding: utf-8 -*-
"""个人 IP 三平台运营报告领域层、解析器、48h 控频、异常收口与动态计算回归测试。"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest

OMNIPOST_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = OMNIPOST_DIR / "scripts"
for p in (str(OMNIPOST_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import sync_ip_report  # noqa: E402
from myUtils import content_lines, effect_stats, ip_report, ledger  # noqa: E402


def test_operating_report_config_and_plist_single_source():
    cfg = content_lines.operating_report_config("personal")
    assert cfg["platforms"] == [1, 12, 16]
    assert cfg["targets"]["xhs_min_interval_hours"] == 48
    assert content_lines.daily_reconcile_config("personal")["daily_target"] == 0

    plist_xml = sync_ip_report.render_launchd_plist().decode("utf-8")
    assert cfg["launchd_label"] in plist_xml
    assert "<integer>40</integer>" in plist_xml


def test_parse_xhs_home_rejects_unloaded_async_zero_shell():
    empty_shell = """
    创作服务平台
    Mason 做 AI 落地
    收起侧边栏
    0
    关注数
    0
    粉丝数
    0
    获赞与收藏
    小红书账号:
    你已达成 粉成就
    """
    with pytest.raises(RuntimeError, match="尚未加载完成"):
        ip_report.parse_xhs_creator_home_text(empty_shell)


def test_parse_xhs_and_wechat_preserve_nulls_and_do_not_inherit_stale_extra(tmp_path: Path):
    real_home = """
    收起侧边栏
    Mason 做 AI 落地
    177
    关注数
    110
    粉丝数
    1268
    获赞与收藏
    小红书账号: 1393061279
    统计周期 12-26 至 01-01
    曝光数
    1,800
    观看数
    55
    封面点击率
    5.8%
    净涨粉
    0
    主页访客
    23
    """
    parsed = ip_report.parse_xhs_creator_home_text(real_home)
    assert parsed["followers"] == 110
    assert parsed["ctr_7d"] == 5.8
    assert parsed["profile_visits_7d"] == 23

    rows = [
        ["笔记基础信息", "曝光", "观看", "封面点击率", "点赞", "评论", "收藏", "涨粉", "分享", "人均观看时长"],
        ["AI审合同 发布于2027-01-02 09:05", "-", "6", "-", "0", "0", "2", "-", "0", "-"],
    ]
    notes = ip_report.parse_xhs_notes_table_rows(rows)
    assert "impressions" not in notes[0]["extra"]
    assert notes[0]["metrics"]["collect_count"] == 2

    # 验证隔日快照不把昨日 extra / verified_followers 伪装成今日新数据
    db = tmp_path / "snap.db"
    with sqlite3.connect(str(db)) as conn:
        conn.row_factory = sqlite3.Row
        ip_report.ensure_ip_report_schema(conn, db)
        ip_report.upsert_account_snapshot(
            conn,
            platform_type=16,
            snapshot_date="2027-01-01",
            account_name="@Mason8090",
            followers=51,
            verified_followers=21,
            extra={"old_only": 99},
            fetched_at="2027-01-01 10:00:00",
        )
        ip_report.upsert_account_snapshot(
            conn,
            platform_type=16,
            snapshot_date="2027-01-02",
            account_name="@Mason8090",
            followers=52,
            verified_followers=None,
            extra=None,
            fetched_at="2027-01-02 10:00:00",
        )
        conn.commit()
        r2 = conn.execute(
            "SELECT followers, verified_followers, extra_json FROM ip_account_snapshots WHERE snapshot_date='2027-01-02'"
        ).fetchone()
        assert r2["followers"] == 52
        assert r2["verified_followers"] is None
        assert r2["extra_json"] is None


def test_xhs_30h_interval_triggers_48h_squeeze_and_cadence_warning(tmp_path: Path):
    """回归 Must Fix 3：两篇小红书笔记间隔 30h（24~48h 之间）必须按 48h 配置判定为挤压。"""
    db = tmp_path / "cadence.db"
    now = datetime(2027, 1, 2, 16, 0, 0)
    with sqlite3.connect(str(db)) as conn:
        ip_report.ensure_ip_report_schema(conn, db)
        for idx, (pub_s, imp) in enumerate([("2026-12-31 08:00:00", 360), ("2027-01-01 14:00:00", 190)]):
            effect_stats.apply_snapshots(
                conn,
                platform_type=1,
                platform_name="小红书",
                item_id=f"n_{idx}",
                title=f"笔记 {idx}",
                episode=None,
                published_url=None,
                published_at=datetime.strptime(pub_s, "%Y-%m-%d %H:%M:%S"),
                metrics={"read_count": 10, "like_count": 0, "comment_count": 0, "share_count": 0, "collect_count": 0},
                extra={"impressions": imp, "ctr_pct": 6.0, "avg_duration_sec": 15, "follow_gain": 0},
                note="test",
                now=now,
            )
        conn.commit()

    report = ip_report.build_ip_operating_report(db, now=now)
    xhs_card = next(p for p in report["platforms"] if p["platform_type"] == 1)
    assert xhs_card["badge_text"] == "高频挤压"
    assert "30.0h < 48h" in xhs_card["bottleneck"]
    items = {it["item_id"]: it for it in report["items_by_platform"]["1"]}
    assert items["n_1"]["squeezed"] is True

    # 距上一篇（01-01 14:00 -> 01-02 16:00 = 26h < 48h）机械控频检查必须报警
    warns = ip_report.check_personal_cadence(db, platforms=[1], now=now)
    assert any("26.0h" in w and "48h" in w for w in warns)


def test_dynamic_report_evidence_and_scores_change_with_data(tmp_path: Path):
    """回归 Must Fix 1：诊断文案与效率横评条宽必须随数据库真实数值动态变化，零写死数字。"""
    db = tmp_path / "dyn.db"
    now = datetime(2027, 1, 2, 10, 0, 0)
    with sqlite3.connect(str(db)) as conn:
        ip_report.ensure_ip_report_schema(conn, db)
        ip_report.upsert_account_snapshot(
            conn,
            platform_type=12,
            snapshot_date="2027-01-02",
            account_name="测试号",
            followers=188,
            fetched_at="2027-01-02 09:00:00",
        )
        effect_stats.apply_snapshots(
            conn,
            platform_type=12,
            platform_name="微信公众号",
            item_id="wc_1",
            title="框架清单篇",
            episode=None,
            published_url=None,
            published_at=datetime(2026, 11, 1, 10, 0, 0),
            metrics={"read_count": 1000, "like_count": 10, "comment_count": 0, "share_count": 90},
            extra={"zaikan": 5},
            note="test",
            now=now,
        )
        effect_stats.apply_snapshots(
            conn,
            platform_type=12,
            platform_name="微信公众号",
            item_id="wc_2",
            title="近7日新作",
            episode=None,
            published_url=None,
            published_at=datetime(2027, 1, 1, 10, 0, 0),
            metrics={"read_count": 200, "like_count": 30, "comment_count": 10, "share_count": 20},
            extra={"zaikan": 0},
            note="test",
            now=now,
        )
        conn.commit()

    rep1 = ip_report.build_ip_operating_report(db, now=now)
    wc_card = next(p for p in rep1["platforms"] if p["platform_type"] == 12)
    assert "当前 188 粉" in wc_card["bottleneck"]
    assert "峰值互动率 30.0%" in wc_card["bottleneck"]
    bars1 = {b["label"]: b["score"] for b in rep1["charts"]["efficiency_bars"]}
    score_before = next(v for k, v in bars1.items() if "近7日新作" in k)

    # 更新新作阅读从 200 -> 800，条宽 score 必须随之显著上升
    with sqlite3.connect(str(db)) as conn:
        effect_stats.apply_snapshots(
            conn,
            platform_type=12,
            platform_name="微信公众号",
            item_id="wc_2",
            title="近7日新作",
            episode=None,
            published_url=None,
            published_at=datetime(2027, 1, 1, 10, 0, 0),
            metrics={"read_count": 800, "like_count": 30, "comment_count": 10, "share_count": 20},
            extra={"zaikan": 0},
            note="test",
            now=now,
        )
        conn.commit()

    rep2 = ip_report.build_ip_operating_report(db, now=now)
    bars2 = {b["label"]: b["score"] for b in rep2["charts"]["efficiency_bars"]}
    score_after = next(v for k, v in bars2.items() if "近7日新作" in k)
    assert score_after > score_before


def test_corrupted_x_csv_keeps_xhs_committed_and_closes_run_as_partial_error(tmp_path: Path):
    """回归 Must Fix 2 & Should Fix 6：中途单平台异常不回滚其他平台，且运行状态绝不卡在 running；dry_run 零写库。"""
    db = tmp_path / "sync_fault.db"
    bad_csv = tmp_path / "broken_x.csv"
    bad_csv.write_text("wrong_col_a,wrong_col_b\n1,2\n", encoding="utf-8")

    fake_xhs_payload = {
        "data": {
            "homeText": "Mason 做 AI 落地\n177\n关注数\n112\n粉丝数\n1280\n获赞与收藏\n小红书账号: 1393061279\n曝光数\n900\n",
            "tableRows": [
                ["笔记基础信息", "曝光", "观看", "封面点击率", "点赞", "评论", "收藏", "涨粉", "分享", "人均观看时长"],
                ["测试笔记A 发布于2027-01-01 09:00", "320", "18", "7.5%", "1", "0", "2", "0", "0", "25s"],
            ],
        },
        "warnings": [],
    }
    fake_x_payload = {
        "data": {
            "headerText": "420 帖子",
            "links": [{"href": "/Mason8090/verified_followers", "text": "53 关注者"}],
            "cards": [],
            "analyticsText": "",
        },
        "warnings": [],
    }

    def _fake_ego(ptype: int, x_handle: str, timeout_sec: int = 65):
        return fake_xhs_payload if ptype == 1 else fake_x_payload

    orig_cfg = content_lines.operating_report_config("personal")
    patched_cfg = {**orig_cfg, "x_csv_glob": str(bad_csv)}

    with patch.object(sync_ip_report, "collect_platform_via_ego", side_effect=_fake_ego), patch.object(
        content_lines, "operating_report_config", return_value=patched_cfg
    ):
        # 1) dry_run 不得创建数据库文件与日志
        dry_logs = tmp_path / "dry_logs"
        dry_res = sync_ip_report.run_sync(db_path=db, platforms=[1], dry_run=True, report_log_dir=dry_logs)
        assert dry_res["status"] == "ok"
        assert not db.exists()
        assert not dry_logs.exists()

        # 2) 正式运行：小红书成功 + X CSV 损坏 -> 小红书保留落库，run 状态收口为 partial_error
        res = sync_ip_report.run_sync(
            db_path=db,
            trigger_source="manual",
            platforms=[1, 16],
            dry_run=False,
            report_log_dir=tmp_path / "logs",
        )

    assert res["status"] == "partial_error"
    assert 1 in res["platforms_synced"]
    assert any("缺少『帖子 ID" in e for e in res["errors"])
    assert res["report"]["meta"]["has_errors"] is True
    assert res["report"]["meta"]["last_run"]["status"] == "partial_error"

    with sqlite3.connect(str(db)) as conn:
        xhs_cnt = conn.execute(
            "SELECT COUNT(*) FROM effect_snapshots WHERE platform_type=1 AND snapshot_slot='latest'"
        ).fetchone()[0]
        x_acct_cnt = conn.execute("SELECT COUNT(*) FROM ip_account_snapshots WHERE platform_type=16").fetchone()[0]
        running_cnt = conn.execute("SELECT COUNT(*) FROM ip_report_runs WHERE status='running'").fetchone()[0]
        assert xhs_cnt == 1
        # 原子性断言：X CSV 失败回滚了同事务内的 X 账号快照，库状态与 platforms_synced=[1] 严格一致
        assert x_acct_cnt == 0
        assert running_cnt == 0


def test_empty_db_report_and_report_only_dry_run_are_pure_readonly_without_false_comparisons(tmp_path: Path):
    """回归 R2 边界 1 & 2：空库/旧库 --report-only --dry-run 不建任何表，且空样本显示『样本不足』不出现虚假比较句。"""
    legacy_db = tmp_path / "legacy.db"
    with sqlite3.connect(str(legacy_db)) as conn:
        conn.execute("CREATE TABLE dummy (id INTEGER PRIMARY KEY)")
        conn.commit()

    res = sync_ip_report.run_sync(db_path=legacy_db, report_only=True, dry_run=True, report_log_dir=tmp_path / "logs")
    assert res["status"] == "ok"
    with sqlite3.connect(str(legacy_db)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert tables == {"dummy"}

    rep = res["report"]
    for plat in rep["platforms"]:
        assert plat["primary_metric_value"] == "样本不足"
    for diag in rep["diagnoses"]:
        assert "远高于" not in diag["evidence"]
        assert "样本不足" in diag["evidence"]


def test_audit_cadence_does_not_false_alarm_on_compliant_72h_publish_day(tmp_path: Path):
    """回归 R2 边界 3：合规间隔 72h 在发布日当天跑每日对账（mode='audit'）绝不误报间隔过短。"""
    db = tmp_path / "audit_ok.db"
    with sqlite3.connect(str(db)) as conn:
        ip_report.ensure_ip_report_schema(conn, db)
        for idx, pub_s in enumerate(["2026-12-30 09:00:00", "2027-01-02 09:05:00"]):
            effect_stats.apply_snapshots(
                conn,
                platform_type=1,
                platform_name="小红书",
                item_id=f"ok_{idx}",
                title=f"合规笔记 {idx}",
                episode=None,
                published_url=None,
                published_at=datetime.strptime(pub_s, "%Y-%m-%d %H:%M:%S"),
                metrics={"read_count": 10, "like_count": 1, "comment_count": 0, "share_count": 0, "collect_count": 2},
                extra={"impressions": 300, "ctr_pct": 7.5, "avg_duration_sec": 25, "follow_gain": 0},
                note="test",
                now=datetime(2027, 1, 2, 10, 0, 0),
            )
        conn.commit()

    ref_dt = datetime(2027, 1, 2, 23, 59, 59)
    audit_warns = ip_report.check_personal_cadence(db, platforms=[1], mode="audit", now=ref_dt)
    assert audit_warns == []

    # 同时验证补录同名帖子（pre_publish）不会把自己算成上一篇误报 0h
    self_warns = ip_report.check_personal_cadence(
        db, platforms=[1], title="合规笔记 1", mode="pre_publish", now=datetime(2027, 1, 2, 10, 0, 0)
    )
    assert self_warns == []
