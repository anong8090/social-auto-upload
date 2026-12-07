#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把贴图配文 JSON 渲染成公众号贴图编辑器可用的纯文本。

公众号「贴图」的描述框是纯文本编辑器：粘贴或注入 HTML 会被过滤，
加粗、颜色、背景都不保留；保存时也只认键盘输入进编辑器的内容。
因此这里只产出纯文本，用编号、▍标记、项目符号和空行建立层次，
保证手机端阅读时结构清楚。

用法：
    python omnipost/scripts/render_tietu_caption.py --json <配文.json> --out <配文.txt>
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

SECTION_MARK = "▍"
ITEM_MARK = "· "


def render(data: dict) -> str:
    blocks: list[str] = []

    if data.get("lead"):
        blocks.append(str(data["lead"]).strip())

    for section in data.get("sections", []):
        no = str(section.get("no", "")).strip()
        title = str(section.get("title", "")).strip()
        header = f"{no} {SECTION_MARK}{title}" if no else f"{SECTION_MARK}{title}"
        blocks.append(header)

        for para in section.get("paragraphs", []):
            if str(para).strip():
                blocks.append(str(para).strip())

        items = [str(i).strip() for i in section.get("items", []) if str(i).strip()]
        if items:
            blocks.append("\n".join(f"{ITEM_MARK}{item}" for item in items))

        for para in section.get("after", []):
            if str(para).strip():
                blocks.append(str(para).strip())

    if data.get("closing"):
        blocks.append(str(data["closing"]).strip())

    return "\n\n".join(blocks) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="渲染贴图配文纯文本")
    parser.add_argument("--json", required=True, help="配文 JSON 路径")
    parser.add_argument("--out", required=True, help="输出 txt 路径")
    args = parser.parse_args()

    data = json.loads(Path(args.json).read_text(encoding="utf-8"))
    text = render(data)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(json.dumps({
        "out": str(out),
        "title": data.get("title", ""),
        "sections": len(data.get("sections", [])),
        "chars_with_breaks": len(text),
        "chars_no_breaks": len(text.replace("\n", "")),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
