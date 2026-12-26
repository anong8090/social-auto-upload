# -*- coding: utf-8 -*-
"""期数素材发现、母本 Markdown 清洗与插图位置标记解析（从 publish_episode.py 拆出）。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from myUtils import content_lines

def find_episode_dir(material_root: Path, episode: str) -> Path:
    """在文案合集下按期数前缀定位目录，如 `14_xxx_一稿五投`。"""
    body_dir = material_root / "文案合集"
    matches = sorted(body_dir.glob(f"{episode}_*"))
    if not matches:
        raise FileNotFoundError(f"未找到第 {episode} 期文案目录: {body_dir}/{episode}_*")
    return matches[0]


def find_image_dir(
    material_root: Path, episode: str, topic: str = "",
    episode_dir: Optional[Path] = None,
) -> Optional[Path]:
    """配图目录发现：图片素材/<期数>_* → 图片素材/*topic* → 本期文案目录内 png。

    意枢等线常把配图直接放在文案目录里（无图片素材/NN_ 目录），
    找不到独立配图目录时回退到本期文案目录本身。
    """
    img_root = material_root / "图片素材"
    candidates = sorted(img_root.glob(f"{episode}_*"))
    if candidates:
        return candidates[0]
    if topic:
        candidates = sorted(img_root.glob(f"*{topic}*"))
        if candidates:
            return candidates[0]
    if episode_dir and any(episode_dir.glob("*.png")):
        return episode_dir
    return None


def _read_markdown(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.+)$")
_RULE_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
_IMAGE_RE = re.compile(r"^\s*!\[[^\]]*\]\([^)]*\)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


def _strip_inline_markdown(text: str) -> str:
    """把行内 Markdown 标记转成适合富文本 editor 的纯文本。"""
    text = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"~~(.+?)~~", r"\1", text)
    text = re.sub(r"(?<!\w)__(.+?)__(?!\w)", r"\1", text)
    text = re.sub(r"(?<!\w)\*([^*\n]+?)\*(?!\w)", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    return text.replace("**", "").replace("__", "").strip()


def _table_cells(line: str) -> List[str]:
    """解析 Markdown 表格行；非表格行返回空列表。"""
    stripped = line.strip()
    if "|" not in stripped:
        return []
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _is_table_separator(line: str) -> bool:
    cells = _table_cells(line)
    return len(cells) >= 2 and all(
        re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells
    )


def _extract_clean_body(text: str) -> str:
    """把母本 Markdown 转成可直接粘贴到平台富文本 editor 的纯正文。

    平台 editor 不会渲染 Markdown；若保留 `#`、`**`、`>`、图片引用或表格竖线，
    这些源码会原样发布出去。这里统一删除母本标题/元数据，并把二级标题、
    加粗、表格转成自然语言。
    """
    lines = text.replace("\r\n", "\n").splitlines()
    out: List[str] = []
    i = 0
    seen_first_heading = False

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()

        if not stripped:
            if out and out[-1]:
                out.append("")
            i += 1
            continue
        if _FENCE_RE.match(stripped):
            fence = stripped[:3]
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(fence):
                i += 1
            i += 1
            continue
        if stripped.startswith(">") or _IMAGE_RE.match(stripped) or _RULE_RE.match(stripped):
            i += 1
            continue
        if _is_table_separator(stripped):
            i += 1
            continue

        heading = _HEADING_RE.match(raw)
        if heading:
            # 第一行 H1 是文章标题，由发布器单独填入，不再重复进正文。
            if not seen_first_heading:
                seen_first_heading = True
                i += 1
                continue
            heading_text = _strip_inline_markdown(heading.group(2))
            if heading_text in {"正文内容", "正文", "内容"}:
                i += 1
                continue
            if out and out[-1]:
                out.append("")
            out.append(heading_text)
            out.append("")
            i += 1
            continue

        cells = _table_cells(raw)
        if len(cells) >= 2 and i + 1 < len(lines) and _is_table_separator(lines[i + 1]):
            headers = [_strip_inline_markdown(cell) for cell in cells]
            i += 2
            while i < len(lines):
                row = _table_cells(lines[i])
                if len(row) < 2 or not any(row):
                    break
                out.append("；".join(
                    f"{headers[idx] if idx < len(headers) else f'第{idx + 1}项'}：{_strip_inline_markdown(cell)}"
                    for idx, cell in enumerate(row)
                ))
                i += 1
            continue

        out.append(_strip_inline_markdown(raw.rstrip()))
        i += 1

    cleaned: List[str] = []
    for line in out:
        if line or (cleaned and cleaned[-1]):
            cleaned.append(line)
    while cleaned and not cleaned[0].strip():
        cleaned.pop(0)
    while cleaned and not cleaned[-1].strip():
        cleaned.pop()
    return "\n".join(cleaned)


def _body_with_inline_markers(raw_text: str, image_count: int) -> str:
    """把母本图片引用恢复成可见插图位置标记，其余仍走统一清洗规则。

    标记只用于上传器定位插图；上传器会在发布前把它们替换为真实图片块，
    并校验正文中不再残留标记，避免把 `[[插图N]]` 发布到线上。
    """
    lines = raw_text.replace("\r\n", "\n").splitlines()
    expanded: List[str] = []
    image_index = 0
    for line in lines:
        if _IMAGE_RE.match(line.strip()) and image_index < image_count:
            image_index += 1
            expanded.append(f"[[插图{image_index}]]")
        else:
            expanded.append(line)
    return _extract_clean_body("\n".join(expanded))


def find_markdown_leaks(body: str) -> List[str]:
    """检查清洗后正文是否仍含会原样发布的 Markdown 源码。"""
    problems: List[str] = []
    checks = (
        (r"^\s*#{1,6}\s+", "标题标记 # / ## / ###"),
        (r"^\s*>", "引用/元数据行 >"),
        (r"!\[[^\]]*\]\(", "图片引用 ![](...)"),
        (r"\[[^\]]+\]\([^)]+\)", "链接语法 [](...)"),
        (r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$", "水平分隔线 ---"),
        (r"^\s*\|.*\|\s*$", "表格竖线 |"),
    )
    for pattern, label in checks:
        if re.search(pattern, body, flags=re.MULTILINE):
            problems.append(label)
    if "**" in body or "```" in body or re.search(r"(?<!\w)__(?!\w)", body):
        problems.append("加粗/代码块标记")
    return problems


def _first_heading(text: str) -> str:
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#"):
            return line.lstrip("#").strip()
    return ""


def load_assets(
    episode: str, material_root: Path, explicit_dir: Optional[Path],
    *, content_line: Optional[str] = None,
) -> Dict[str, Any]:
    """汇总标题、母本 A/B、封面与配图路径。"""
    episode_dir = explicit_dir or find_episode_dir(material_root, episode)
    if content_line and not explicit_dir:
        # 按声明式 dir_marker 归属：有产品标记只认含标记目录；
        # 无产品标记认不含任何兄弟标记的目录，避免误吞其他产品素材。
        cfg = content_lines.get_content_line(content_line)
        marker = cfg.get("dir_marker") or ""
        markers = content_lines.product_markers()
        sibling_markers = [
            v.get("dir_marker") for k, v in markers.items()
            if k != content_line and v.get("dir_marker")
        ]
        body_dir = material_root / "文案合集"
        dirs = sorted(p for p in body_dir.glob(f"{episode}_*") if p.is_dir())
        if marker:
            candidates = [p for p in dirs if marker in p.name]
        else:
            candidates = [p for p in dirs if not any(m in p.name for m in sibling_markers)]
        if len(candidates) == 1:
            episode_dir = candidates[0]
        elif len(candidates) > 1:
            raise ValueError(
                f"内容线 {content_line} 第 {episode} 期匹配到多个目录: "
                + ", ".join(p.name for p in candidates)
            )
        else:
            product_markers = [
                f"{v['dir_marker']}(--content-line {k})"
                for k, v in markers.items()
                if v.get("dir_marker")
            ]
            hint = ("；该期若属已有产品素材，请显式指定：" + "、".join(product_markers)) if product_markers else ""
            raise FileNotFoundError(
                f"内容线 {content_line} 未找到第 {episode} 期文案目录（标记「{marker or '无标记'}」）{hint}"
            )
    md_files = sorted(episode_dir.glob("*.md"))
    long_md = next((p for p in md_files if "母本B" in p.name or "长文" in p.name), None)
    short_md = next((p for p in md_files if "母本A" in p.name or "短图文" in p.name), None)
    if not long_md:
        long_md = next((p for p in md_files if p != short_md), None)
    if not short_md:
        short_md = long_md

    long_raw = _read_markdown(long_md) if long_md else ""
    short_raw = _read_markdown(short_md) if short_md else long_raw
    # 平台专属长文：`母本B_<平台type>_<平台名>.md`，用于保证 5 篇内容互不重复
    title_by_platform: Dict[int, str] = {}
    platform_raw: Dict[int, str] = {}
    for path in md_files:
        match = re.match(r"母本B_(\d+)_", path.name)
        if not match:
            continue
        ptype = int(match.group(1))
        raw = _read_markdown(path)
        platform_raw[ptype] = raw
        heading = _first_heading(raw)
        if heading:
            title_by_platform[ptype] = heading

    topic = title_by_platform.get(5) or _first_heading(long_raw) or episode_dir.name

    image_dir = find_image_dir(material_root, episode, topic, episode_dir=episode_dir)
    cover = inline = None
    gallery: List[Path] = []
    if image_dir:
        pngs = sorted(image_dir.glob("*.png"))
        # 通用宣发只使用 3 张 16:9 横图（不再消费 3:4 竖图，也不允许拿 3:4 竖图兜底充当封面）
        landscape_pngs = [p for p in pngs if "16x9" in p.name]
        if not landscape_pngs:
            for candidate in pngs:
                if "3x4" in candidate.name or "2.35x1" in candidate.name:
                    continue
                try:
                    from PIL import Image as _Img
                    with _Img.open(candidate) as _im:
                        if _im.height and abs((_im.width / _im.height) - (16 / 9)) <= 0.08:
                            landscape_pngs.append(candidate)
                except Exception:
                    continue
        cover = next((p for p in landscape_pngs if "01_" in p.name), None)
        if not cover and landscape_pngs:
            cover = landscape_pngs[0]
        inline_files = [p for p in landscape_pngs if p != cover][:2]
        inline = inline_files
        gallery = landscape_pngs[:3]
        if not gallery and cover:
            gallery = [cover]

    inline_count = len(inline or [])
    # 百家号、搜狐号、知乎、企鹅号、大鱼号上传器已支持按标记把图片精确插到母本
    # 指定位置；其余平台仍沿用原正文（图片追加到末尾），避免把位置标记发到线上。
    inline_marker_platforms = (5, 8, 9, 14, 15)
    # 专属母本只对部分平台存在；支持精确插图的平台即使回退到通用母本，
    # 也必须保留 [[插图N]]，否则上传器会静默写出 0 张内文图的草稿。
    long_body_with_markers = _body_with_inline_markers(long_raw, inline_count)
    long_body_by_platform: Dict[int, str] = {
        ptype: (
            _body_with_inline_markers(raw, inline_count)
            if ptype in inline_marker_platforms
            else _extract_clean_body(raw)
        )
        for ptype, raw in platform_raw.items()
    }
    long_body = _extract_clean_body(long_raw)
    # 让调用方按平台取正文时，回退值也带正确插图位置，避免误用无标记通用母本。
    for ptype in inline_marker_platforms:
        long_body_by_platform.setdefault(ptype, long_body_with_markers)
    short_body = _extract_clean_body(short_raw)

    return {
        "episode_dir": str(episode_dir),
        "topic": topic,
        "long_body": long_body,
        "long_body_by_platform": long_body_by_platform,
        "title_by_platform": title_by_platform,
        "short_body": short_body,
        "short_title": _first_heading(short_raw) or topic,
        "cover": str(cover) if cover else "",
        "inline": [str(p) for p in (inline or [])],
        "gallery": [str(p) for p in gallery],
        "image_dir": str(image_dir) if image_dir else "",
    }
