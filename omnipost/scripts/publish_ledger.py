#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发布台账统一 CLI（个人 IP 草稿 / 排期 / 发布回填与 JSON 种子幂等导入）。

用法示例：
  omnipost/.venv/bin/python omnipost/scripts/publish_ledger.py upsert-draft \
      --draft-key personal:2026-12-28_8层:12:tietu \
      --platform 12 --title "8层AI闭环跑4个月：压成4层，补2层" \
      --external-ref "appmsgid=100001330" --planned-at "2026-12-29 20:00"

  omnipost/.venv/bin/python omnipost/scripts/publish_ledger.py set-plan \
      --draft-key personal:2026-12-28_8层:12:tietu --planned-at "2026-12-30 20:00"

  omnipost/.venv/bin/python omnipost/scripts/publish_ledger.py record-published \
      --platform 1 --title "8层AI闭环跑4个月：压成4层，补2层" \
      --status under_review --published-at "2026-12-28 07:30:00" \
      --external-ref "noteId=6b319f87000000002a00cc41"

  omnipost/.venv/bin/python omnipost/scripts/publish_ledger.py seed-json --file seed.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
OMNIPOST_DIR = PROJECT_DIR / "omnipost"
if str(OMNIPOST_DIR) not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR))

from myUtils import ledger  # noqa: E402

DEFAULT_DB = OMNIPOST_DIR / "db" / "database.db"


def _cmd_upsert_draft(args: argparse.Namespace) -> int:
    res = ledger.upsert_draft(
        Path(args.db),
        draft_key=args.draft_key,
        platform_type=args.platform,
        title=args.title,
        content_line=args.content_line,
        content_type=args.content_type,
        body=args.body,
        status=args.status,
        planned_at=args.planned_at if args.planned_at != "" else None,
        external_ref=args.external_ref or None,
        completion_note=args.note or None,
    )
    print(json.dumps(res, ensure_ascii=False))
    return 0


def _cmd_set_plan(args: argparse.Namespace) -> int:
    planned_arg = ... if args.planned_at is None else args.planned_at
    ref_arg = ... if args.external_ref is None else args.external_ref
    res = ledger.set_draft_plan(
        Path(args.db),
        draft_id=args.draft_id,
        draft_key=args.draft_key,
        planned_at=planned_arg,
        external_ref=ref_arg,
        status=args.status,
    )
    print(json.dumps(res, ensure_ascii=False))
    return 0


def _cmd_record_published(args: argparse.Namespace) -> int:
    from myUtils import ip_report

    cadence_warnings = ip_report.check_personal_cadence(
        Path(args.db), platforms=[args.platform], title=args.title
    )
    for w in cadence_warnings:
        print(f"⚠️ [控频预警] {w}", file=sys.stderr)
    res = ledger.record_personal_published(
        Path(args.db),
        platform_type=args.platform,
        title=args.title,
        published_url=args.url or "",
        published_at=args.published_at or None,
        status=args.status,
        draft_key=args.draft_key or None,
        external_ref=args.external_ref or None,
        content=args.body or "",
        content_type=args.content_type,
        account_name=args.account_name,
    )
    print(json.dumps(res, ensure_ascii=False))
    return 0


def _cmd_seed_json(args: argparse.Namespace) -> int:
    seed_path = Path(args.file)
    data = json.loads(seed_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("seed JSON 顶层必须是对象，含 drafts / published 列表")
    db_path = Path(args.db)
    drafts = data.get("drafts") or []
    published = data.get("published") or []
    if args.dry_run:
        print(f"DRY RUN: 将导入草稿 {len(drafts)} 条，已发/审核中 {len(published)} 条")
        return 0
    draft_results = []
    for item in drafts:
        draft_results.append(ledger.upsert_draft(db_path, **item))
    pub_results = []
    for item in published:
        pub_results.append(ledger.record_personal_published(db_path, **item))
    print(
        json.dumps(
            {
                "drafts_total": len(draft_results),
                "drafts_inserted": sum(1 for r in draft_results if r["action"] == "inserted"),
                "drafts_updated": sum(1 for r in draft_results if r["action"] == "updated"),
                "published_total": len(pub_results),
                "published_inserted": sum(1 for r in pub_results if r["action"] == "inserted"),
                "published_updated": sum(1 for r in pub_results if r["action"] == "updated"),
            },
            ensure_ascii=False,
        )
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="发布台账统一 CLI")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="SQLite 数据库路径")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_up = sub.add_parser("upsert-draft", help="按 draft_key 幂等新增/更新草稿")
    p_up.add_argument("--draft-key", required=True)
    p_up.add_argument("--platform", type=int, required=True)
    p_up.add_argument("--title", required=True)
    p_up.add_argument("--content-line", default="personal")
    p_up.add_argument("--content-type", default="article")
    p_up.add_argument("--body", default="")
    p_up.add_argument("--status", default="draft", choices=("draft", "scheduled", "published"))
    p_up.add_argument("--planned-at", default="")
    p_up.add_argument("--external-ref", default="")
    p_up.add_argument("--note", default="")
    p_up.set_defaults(func=_cmd_upsert_draft)

    p_plan = sub.add_parser("set-plan", help="更新草稿计划时间/备注/状态")
    p_plan.add_argument("--draft-id", type=int, default=None)
    p_plan.add_argument("--draft-key", default=None)
    p_plan.add_argument("--planned-at", default=None, help="YYYY-MM-DD HH:MM，传空串清空")
    p_plan.add_argument("--external-ref", default=None)
    p_plan.add_argument("--status", default=None, choices=("draft", "scheduled"))
    p_plan.set_defaults(func=_cmd_set_plan)

    p_pub = sub.add_parser("record-published", help="个人 IP 已发布/审核中幂等入库并自动关闭匹配草稿")
    p_pub.add_argument("--platform", type=int, required=True)
    p_pub.add_argument("--title", required=True)
    p_pub.add_argument("--url", default="")
    p_pub.add_argument("--published-at", default="")
    p_pub.add_argument("--status", default="published", choices=("published", "under_review"))
    p_pub.add_argument("--draft-key", default="")
    p_pub.add_argument("--external-ref", default="")
    p_pub.add_argument("--body", default="")
    p_pub.add_argument("--content-type", default="article")
    p_pub.add_argument("--account-name", default="个人IP")
    p_pub.set_defaults(func=_cmd_record_published)

    p_seed = sub.add_parser("seed-json", help="幂等导入 JSON 种子清单")
    p_seed.add_argument("--file", required=True)
    p_seed.add_argument("--dry-run", action="store_true")
    p_seed.set_defaults(func=_cmd_seed_json)

    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ValueError, LookupError, FileNotFoundError, RuntimeError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
