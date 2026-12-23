#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""论点级查重闸门：检测「换皮重复」——标题/句子不同，但判断骨架相同。

现有 check_draft.py 只比标题与段落字面相似度，抓不住同一论点换一组说法。
本脚本把常见判断骨架拆成关键词簇，命中同一簇的多篇即报警。

用法：
  omnipost/.venv/bin/python omnipost/scripts/check_argument_overlap.py \
      --dir <本期内容目录>   # 检查本期与历史是否撞骨架
  omnipost/.venv/bin/python omnipost/scripts/check_argument_overlap.py \
      --all                  # 全量扫描，输出所有撞骨架的组合
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_DIR / "omnipost"))
from myUtils import content_lines  # noqa: E402

MATERIAL_ROOT = content_lines.require_path("personal", "ip_material_root")

# 判断骨架：一个簇 = 一个可独立成立的判断。关键词必须是该判断独有的术语，
# 通用词（如「系统」「业务」「模型」）不入簇，否则到处命中。
ARGUMENT_CLUSTERS: dict[str, tuple[str, ...]] = {
    "人工门退出条件": (
        "证据补齐", "范围清楚", "后果可控", "人工门", "缺证据", "缺胆量",
        "默认动作", "可撤回", "撤不回",
    ),
    "风险预算与放权": (
        "风险预算", "失败后果", "可撤回", "责任落到", "放权", "权限不是奖励",
    ),
    "口径由人拍板": (
        "口径", "业务拍板", "哪个口径", "哪张表能信", "什么情况算例外", "模型不拍板",
    ),
    "禁止静默补偿": (
        "静默补偿", "丢掉条件", "补默认值", "补个零", "跳过校验", "看起来完整",
    ),
    "答不上治理": (
        "答不上", "答错", "缺口台账", "答对率", "否定清单", "归因到层",
    ),
    "本体作用": (
        "本体缺口", "统一公式", "毛利", "补本体", "本体没定义",
    ),
    "成本账": (
        "算不清这笔账", "接入成本", "验证成本", "现状成本", "复核时间",
    ),
    "规则保质期": (
        "复核日期", "规则也要有保质期", "能撤就撤", "越积越多", "没人敢动",
    ),
}

# 命中几个关键词才算「这个判断确实在讲这件事」。
HIT_THRESHOLD = 3
# 两篇命中同一簇都超过阈值 → 判为骨架重复。
OVERLAP_MIN_SHARED = 3


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text.replace("\xa0", " "))


def _load_dirs() -> list[tuple[Path, str, str]]:
    """返回 (目录, 标题, 正文)。跳过归档目录。"""
    out: list[tuple[Path, str, str]] = []
    if not MATERIAL_ROOT.exists():
        return out
    for p in sorted(MATERIAL_ROOT.rglob("内容.md")):
        if any(part.startswith("归档") or part.startswith("_归档") for part in p.parts):
            continue
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        title = next((l[2:].strip() for l in lines if l.startswith("# ")), "")
        body = "\n".join(lines[1:])
        if title:
            out.append((p.parent, title, _norm(body)))
    return out


def _hits(text: str) -> dict[str, tuple[int, tuple[str, ...]]]:
    result: dict[str, tuple[int, tuple[str, ...]]] = {}
    for name, kws in ARGUMENT_CLUSTERS.items():
        matched = tuple(k for k in kws if k in text)
        if len(matched) >= HIT_THRESHOLD:
            result[name] = (len(matched), matched)
    return result


def analyze_all() -> list[dict]:
    dirs = _load_dirs()
    profiles = [(d, t, _hits(body)) for d, t, body in dirs]
    pairs: list[dict] = []
    for i in range(len(profiles)):
        for j in range(i + 1, len(profiles)):
            d1, t1, h1 = profiles[i]
            d2, t2, h2 = profiles[j]
            common = set(h1) & set(h2)
            overlaps = []
            for name in common:
                shared = set(h1[name][1]) & set(h2[name][1])
                if len(shared) >= OVERLAP_MIN_SHARED:
                    overlaps.append({
                        "cluster": name,
                        "shared": sorted(shared),
                        "a_hits": h1[name][0],
                        "b_hits": h2[name][0],
                    })
            if overlaps:
                pairs.append({
                    "a": str(d1.relative_to(PROJECT_DIR)),
                    "a_title": t1,
                    "b": str(d2.relative_to(PROJECT_DIR)),
                    "b_title": t2,
                    "overlaps": overlaps,
                })
    pairs.sort(key=lambda p: -sum(len(o["shared"]) for o in p["overlaps"]))
    return pairs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="论点级查重闸门（换皮重复检测）")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dir", type=Path, help="检查本期目录与历史是否撞骨架")
    group.add_argument("--all", action="store_true", help="全量扫描历史撞骨架组合")
    parser.add_argument("--json", type=Path, help="可选：把结果写为 JSON")
    args = parser.parse_args(argv)

    pairs = analyze_all()
    if args.dir:
        target = args.dir.expanduser().resolve()
        pairs = [p for p in pairs if target.name in p["a"] or target.name in p["b"]]

    if args.json:
        args.json.write_text(json.dumps(pairs, ensure_ascii=False, indent=2), encoding="utf-8")

    if not pairs:
        print("[通过] 未发现论点骨架重复。")
        return 0
    print(f"[未通过] 发现 {len(pairs)} 组论点骨架重复：")
    for p in pairs:
        print(f"\n  {p['a_title']}  ×  {p['b_title']}")
        for o in p["overlaps"]:
            print(f"    - {o['cluster']}：共同命中 {', '.join(o['shared'])}")
    if args.dir:
        print("\n请合并论点或换一个判断骨架，不要同题换皮。")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
