# -*- coding: utf-8 -*-
"""个人 IP 选题真源（docs/personal-ip/PERSONAL_IP_TOPICS.md）共享解析与键提取。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PROJECT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY = PROJECT_DIR / "docs" / "personal-ip" / "PERSONAL_IP_TOPICS.md"

HEADER = ["日期", "标题", "一句话判断", "支柱", "层级", "状态", "目录", "平台链接"]


def clean_cell(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("|", "／").replace("\n", " ")).strip()


def split_row(line: str) -> List[str]:
    return [clean_cell(cell) for cell in line.strip().strip("|").split("|")]


def load_topic_rows(path: Optional[Path] = None) -> List[Dict[str, str]]:
    registry = Path(path) if path is not None else DEFAULT_REGISTRY
    if not registry.exists():
        return []
    rows: List[Dict[str, str]] = []
    for line in registry.read_text(encoding="utf-8").splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = split_row(line)
        if not cells or cells[0] == "日期":
            continue
        if all(set(cell) <= {"-", ":"} for cell in cells if cell):
            continue
        if len(cells) < len(HEADER):
            cells += [""] * (len(HEADER) - len(cells))
        rows.append(dict(zip(HEADER, cells[: len(HEADER)])))
    return rows


def write_topic_rows(path: Path, rows: List[Dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# 个人 IP 选题登记",
        "",
        "> 一句话判断由人填写；脚本只做词面查重，最终是否换题由人决定。",
        "",
        "| " + " | ".join(HEADER) + " |",
        "| " + " | ".join(["---"] * len(HEADER)) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(clean_cell(row.get(key, "")) for key in HEADER) + " |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def extract_topic_key(raw_dir: str) -> str:
    """从 TOPICS.md 的「目录」列提取顶层目录名作为关联键。

    - 空值、绝对路径（如 Obsidian 路径）或 `素材积累/` 下的参考文件不作为成品目录键，返回空串。
    - 多级目录（如 `长文-接口全200界面全报错/共用图文`）取第一段。
    """
    cleaned = (raw_dir or "").strip().strip("`").strip()
    if not cleaned or cleaned.startswith("/") or cleaned.startswith("素材积累/"):
        return ""
    return cleaned.strip("/").split("/")[0].strip()


def parse_draft_key(draft_key: Optional[str]) -> Tuple[str, str]:
    """解析 personal:<topic_key>:<platform>:<form> 返回 (topic_key, form)。"""
    raw = (draft_key or "").strip()
    if not raw.startswith("personal:"):
        return "", ""
    parts = raw.split(":")
    topic_key = parts[1].strip() if len(parts) >= 2 else ""
    form = parts[3].strip() if len(parts) >= 4 else ""
    return topic_key, form
