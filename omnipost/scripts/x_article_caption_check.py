#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""X 文章发布说明离线检查。

发布文章弹窗的「为你的文章添加说明文字」不得留空，计权上限 256。
本脚本只做机械检查，不打开浏览器、不发帖。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(OMNIPOST_DIR))

from myUtils import content_lines  # noqa: E402
from scripts.x_thread_prepare import tweet_weight  # noqa: E402

CAPTION_LIMIT = 256
# 个人 IP 线品牌词从 content_lines.json 读取；这里只拦公众号元数据和外链。
LEAK_TERMS = (
    "公众号",
    "微信",
    "http://",
    "https://",
    "mp.weixin",
)


def check_caption(text: str) -> list[str]:
    raw = (text or "").strip()
    errors: list[str] = []
    if not raw:
        errors.append("说明文字为空：发布文章必须填写「为你的文章添加说明文字」")
        return errors
    weight = tweet_weight(raw)
    if weight > CAPTION_LIMIT:
        errors.append(f"说明文字计权 {weight} 超过上限 {CAPTION_LIMIT}")
    leaks = [term for term in LEAK_TERMS if term in raw]
    leaks.extend(
        term for term in content_lines.forbidden_brand_terms("personal") if term in raw
    )
    if leaks:
        errors.append("说明文字含品牌、公众号或外链：" + "、".join(dict.fromkeys(leaks)))
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="检查 X 文章发布说明文字")
    parser.add_argument("--text", help="说明文字正文")
    parser.add_argument("--file", help="说明文字文件路径")
    args = parser.parse_args()
    if (args.text is None) == (args.file is None):
        parser.error("必须只提供 --text 或 --file 之一")
    text = args.text if args.text is not None else Path(args.file).read_text(encoding="utf-8")
    errors = check_caption(text)
    weight = tweet_weight((text or "").strip())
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
