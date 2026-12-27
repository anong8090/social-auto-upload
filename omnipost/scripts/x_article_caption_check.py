#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""X 文章发布说明离线检查。

发布文章弹窗的「为你的文章添加说明文字」不得留空，计权上限 256。
本脚本只做机械检查，不打开浏览器、不发帖。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(OMNIPOST_DIR))

from myUtils import content_lines  # noqa: E402
from scripts import compliance_check as cc  # noqa: E402
from scripts.x_thread_prepare import tweet_weight  # noqa: E402

CAPTION_LIMIT = 256
# 个人 IP 线品牌词与零容忍词统一由 compliance_check.check_personal_text_compliance 校验；这里额外拦公众号导流与外链。
LEAK_TERMS = (
    "公众号",
    "微信",
    "http://",
    "https://",
    "mp.weixin",
)
# 外层说明文字发布后不可二次编辑：对开头裸露私有工具、相对时间词与缺少硬数字给非阻断提醒。
_OPENING_PRIVATE_TOOLS = ("Mac Mini", "T3 Code", "Magpie", "Device Hub", "Ego", "Cua")
_RELATIVE_TIME_TERMS = ("今天下午", "今天上午", "今天早上", "今晚", "昨晚", "昨天晚上", "刚才")
_OPENING_WINDOW = 45


def check_caption_with_warnings(text: str) -> tuple[list[str], list[str]]:
    raw = (text or "").strip()
    errors: list[str] = []
    warnings: list[str] = []
    if not raw:
        errors.append("说明文字为空：发布文章必须填写「为你的文章添加说明文字」")
        return errors, warnings
    weight = tweet_weight(raw)
    if weight > CAPTION_LIMIT:
        errors.append(f"说明文字计权 {weight} 超过上限 {CAPTION_LIMIT}")
    leaks = [term for term in LEAK_TERMS if term in raw]
    if leaks:
        errors.append("说明文字含品牌、公众号或外链：" + "、".join(dict.fromkeys(leaks)))
    personal_errors, personal_warnings = cc.check_personal_text_compliance(raw, strict_brand_desensitize=True)
    errors.extend(personal_errors)
    warnings.extend(personal_warnings)

    opening = raw[:_OPENING_WINDOW]
    lead_tools = [
        t for t in _OPENING_PRIVATE_TOOLS
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(t)}(?![A-Za-z0-9_])", opening)
    ]
    if lead_tools:
        warnings.append(
            f"开头 {_OPENING_WINDOW} 字内出现私有/小众工具名（{'、'.join(lead_tools)}）："
            "X 文章外层说明文字发布后不可二次编辑，建议把最硬数字与核心反差顶在第一顺位"
        )
    rel_hits = [t for t in _RELATIVE_TIME_TERMS if t in raw]
    if rel_hits:
        warnings.append(
            f"说明文字含相对时间词（{'、'.join(rel_hits)}）：发布后不可修改，建议改为稳定常青表述"
        )
    if not re.search(r"(?<![A-Za-z])\d+", raw):
        warnings.append("说明文字不含具体数字，确认是否遗漏最有说服力的硬数字")

    return errors, warnings


def check_caption(text: str) -> list[str]:
    errors, _ = check_caption_with_warnings(text)
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="检查 X 文章发布说明文字")
    parser.add_argument("--text", help="说明文字正文")
    parser.add_argument("--file", help="说明文字文件路径")
    args = parser.parse_args()
    if (args.text is None) == (args.file is None):
        parser.error("必须只提供 --text 或 --file 之一")
    text = args.text if args.text is not None else Path(args.file).read_text(encoding="utf-8")
    errors, warnings = check_caption_with_warnings(text)
    weight = tweet_weight((text or "").strip())
    for warn in warnings:
        print(f"WARN: {warn}", file=sys.stderr)
    if errors:
        print("FAIL")
        for err in errors:
            print(f"- {err}")
        print(f"weight={weight}/{CAPTION_LIMIT}")
        return 1
    print(f"OK weight={weight}/{CAPTION_LIMIT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
