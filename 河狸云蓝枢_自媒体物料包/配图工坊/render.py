#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按规格 JSON 生成个人 IP 或主线配图。不要再复制旧的网格脚本。

用法：
  python3 河狸云蓝枢_自媒体物料包/配图工坊/render.py 规格.json

规格：
  line: personal 或 mainline
  out: 输出目录
  images: 每张图一个对象
    file, size(16x9|3x4), layout(cards|split|rows|cover|statement|compare|path)
    kicker, title, footer
    cards: [{label, lines, color}]          layout=cards
    left/center/right: {title, lines}       layout=split
    rows: [{label, text, color}]            layout=rows
    statement: [{title, lines}]             layout=statement
    top/bottom: {title, lines}              layout=compare
    steps: [{label, text, color}]           layout=path
    points: [短句]                           layout=cover
    shot: 产品真实界面截图文件名              仅 mainline
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
from pathlib import Path

from craft import (
    BLUE,
    FILLS,
    HAIR,
    INK,
    MIST,
    MUTE,
    NAVY,
    NIGHT,
    ORANGE,
    SLATE,
    SOFT,
    TEAL,
    TINTS,
    WHITE,
    Board,
    check_palette,
    reject_copy,
)

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
REGISTRY_PATH = ASSETS / "image-registry.json"

# 个人 IP 可用布局池（cover 仅主线）
PERSONAL_LAYOUTS = ["cards", "split", "rows", "statement", "compare", "path",
                    "hero", "matrix", "question"]
# 每期固定色序，避免撞色
EPISODE_COLOR_SEQ = ["navy", "blue", "teal", "orange"]


def collect_text(spec: dict, image: dict) -> str:
    chunks = [image.get("kicker", ""), image.get("title", ""), image.get("footer", ""),
              image.get("subtitle", "")]
    chunks.extend(image.get("points") or [])
    for card in image.get("cards") or []:
        chunks.append(card.get("label", ""))
        chunks.extend(card.get("lines") or [])
    for row in image.get("rows") or []:
        chunks.extend((row.get("label", ""), row.get("text", "")))
    for block in image.get("statement") or []:
        chunks.extend([block.get("title", ""), *block.get("lines", [])])
    for side in ("top", "bottom"):
        block = image.get(side) or {}
        chunks.append(block.get("title", ""))
        chunks.extend(block.get("lines") or [])
    for step in image.get("steps") or []:
        chunks.extend((step.get("label", ""), step.get("text", "")))
    for side in ("left", "center", "right"):
        block = image.get(side) or {}
        chunks.append(block.get("title", ""))
        chunks.extend(block.get("lines") or [])
    hero = image.get("hero") or {}
    chunks.extend((hero.get("tag", ""), hero.get("title", ""), hero.get("line", "")))
    for cell in image.get("cells") or []:
        chunks.extend((cell.get("label", ""), cell.get("title", ""), cell.get("line", "")))
    chunks.append(image.get("question", ""))
    for answer in image.get("answers") or []:
        chunks.extend((answer.get("title", ""), answer.get("line", "")))
    return "\n".join(str(item) for item in chunks if item)


def color_of(name: str):
    if name not in FILLS:
        raise SystemExit(f"色块只允许 navy/blue/teal/orange，收到 {name}")
    return FILLS[name]


def draw_cards(board: Board, image: dict):
    cards = image.get("cards") or []
    if not 2 <= len(cards) <= 3:
        raise SystemExit("cards 布局只放 2 或 3 张卡，一张图只讲一件事")
    board.header(image["kicker"], image["title"])
    if board.size == "16x9":
        gap = 32
        width = (board.w - 192 - gap * (len(cards) - 1)) // len(cards)
        x = 96
        for index, card in enumerate(cards, 1):
            _card_wide(board, card, index, x, 348, x + width, 928)
            x += width + gap
    else:
        y = 348
        height = 236
        for index, card in enumerate(cards, 1):
            _card_flat(board, card, index, 72, y, board.w - 72, y + height)
            y += height + 28
    if image.get("footer"):
        board.footer(image["footer"])


def _card_wide(board: Board, card: dict, index: int, x1, y1, x2, y2):
    fill = color_of(card.get("color", "blue"))
    board.card((x1, y1, x2, y2))
    board.bar((x1 + 44, y1 + 48, x1 + 108, y1 + 112), fill, radius=32)
    board.text((x1 + 76, y1 + 80), f"{index:02d}", 30, WHITE, anchor="mm")
    board.text((x1 + 44, y1 + 184), card["label"], 68, INK, max_width=x2 - x1 - 88)
    y = y1 + 286
    for line in card.get("lines") or []:
        board.text((x1 + 44, y), line, 44, SLATE, max_width=x2 - x1 - 88)
        y += 70
    board.bar((x1 + 44, y2 - 60, x1 + 116, y2 - 50), fill, radius=5)


def _card_flat(board: Board, card: dict, index: int, x1, y1, x2, y2):
    fill = color_of(card.get("color", "blue"))
    board.card((x1, y1, x2, y2), radius=26)
    board.bar((x1 + 40, y1 + 44, x1 + 48, y1 + 192), fill, radius=4)
    board.text((x1 + 80, y1 + 44), card["label"], 50, INK, max_width=x2 - x1 - 140)
    y = y1 + 124
    for line in (card.get("lines") or [])[:2]:
        board.text((x1 + 80, y), line, 40, SLATE, max_width=x2 - x1 - 140)
        y += 56


def draw_split(board: Board, image: dict):
    board.header(image["kicker"], image["title"])
    if board.size != "16x9":
        raise SystemExit("split 布局只用于 16x9，竖版改用 rows")
    left, center, right = image["left"], image["center"], image["right"]
    top, bottom = 336, 928
    board.card((96, top, 900, bottom))
    board.panel((932, top, 1068, bottom), NAVY, radius=24)
    board.card((1100, top, 1824, bottom), fill=NAVY)
    board.text((144, top + 56), left["title"], 62, INK, max_width=712)
    y = top + 200
    for index, line in enumerate(left.get("lines") or [], 1):
        board.dot(164, y + 24, 10, BLUE)
        board.text((200, y), line, 44, INK, max_width=660)
        y += 88
    for index, line in enumerate(center.get("lines") or []):
        board.text((1000, top + 120 + index * 112), line, 40, SOFT, anchor="mm",
                   max_width=120)
    board.text((1140, top + 56), right["title"], 62, WHITE, max_width=644)
    y = top + 232
    for line in right.get("lines") or []:
        board.text((1140, y), line, 44, SOFT, max_width=644)
        y += 96
    if image.get("footer"):
        board.footer(image["footer"])


def draw_rows(board: Board, image: dict):
    rows = image.get("rows") or []
    if not 2 <= len(rows) <= 3:
        raise SystemExit("rows 布局只放 2 或 3 行")
    board.header(image["kicker"], image["title"])
    if board.size == "16x9":
        y, height, step = 356, 176, 196
    else:
        y, height, step = 360, 240, 268
    for row in rows:
        fill = color_of(row.get("color", "blue"))
        board.card((96, y, board.w - 96, y + height), radius=26)
        board.bar((132, y + 40, 140, y + height - 40), fill, radius=4)
        board.text((184, y + (height - 56) / 2 - 8), row["label"],
                   52 if board.size == "16x9" else 44, INK,
                   max_width=300 if board.size == "16x9" else 280)
        text_x = 520 if board.size == "16x9" else 420
        board.text((text_x, y + (height - 48) / 2 - 4), row["text"],
                   44 if board.size == "16x9" else 40, SLATE,
                   max_width=board.w - 96 - text_x - 60)
        y += step
    if image.get("footer"):
        board.footer(image["footer"])


def draw_article_cover(board: Board, image: dict):
    """公众号封面（2.35:1）：居中构图，微信按 1:1 裁切时中心内容仍完整。

    缩略图很小，所以只有三层：短标签、一句主标题、一行副标题。
    """
    if board.size != "cover":
        raise SystemExit("article_cover 只用于 cover 尺寸 2160x920")
    cx = board.w / 2
    # 两侧极淡的描边圆，拉长画面但不抢中心
    board.draw.ellipse((120, 190, 820, 850), outline=(36, 52, 88), width=3)
    board.draw.ellipse((1340, 190, 2040, 850), outline=(36, 52, 88), width=3)
    board.text((cx, 168), image.get("kicker", ""), 44, (120, 196, 255),
               anchor="mm", max_width=board.w - 520)
    board.text((cx, 396), image["title"], 96, WHITE, anchor="mm", max_width=1720)
    board.bar((cx - 44, 532, cx + 44, 541), ORANGE, radius=4)
    if image.get("subtitle"):
        board.text((cx, 646), image["subtitle"], 54, SOFT, anchor="mm", max_width=1720)


def draw_cover(board: Board, image: dict, line: str):
    if line != "mainline":
        raise SystemExit("cover 带界面截图只给主线；个人 IP 用 cards、split 或 rows")
    left = board.logo() if image.get("logo", True) else 96
    board.header(image["kicker"], image["title"], left=left)
    points = image.get("points") or []
    if not 2 <= len(points) <= 3:
        raise SystemExit("cover 只放 2 或 3 个短句")
    if board.size == "16x9" and image.get("shot"):
        board.card((1140, 348, 1824, 928))
        board.shot(image["shot"], (1160, 368, 1804, 908))
        max_width = 940
    else:
        max_width = board.w - 192
    y = 372 if board.size == "16x9" else 344
    for index, point in enumerate(points, 1):
        board.dot(126, y + 28, 12, (TEAL, BLUE, ORANGE)[(index - 1) % 3])
        board.text((168, y), point, 50 if board.size == "16x9" else 44, INK,
                   max_width=max_width - 72)
        y += 148 if board.size == "16x9" else 132
    if image.get("footer"):
        board.footer(image["footer"])


def draw_statement(board: Board, image: dict):
    """左侧主张、右侧纵向清单：用于一个判断配若干边界。"""
    if board.size != "16x9":
        raise SystemExit("statement 布局只用于 16x9")
    blocks = image.get("statement") or []
    if not 2 <= len(blocks) <= 3:
        raise SystemExit("statement 布局放 2 或 3 组内容")
    board.header(image["kicker"], image["title"])
    board.card((96, 336, 860, 928), fill=NIGHT)
    board.text((148, 400), blocks[0]["title"], 62, WHITE, max_width=664)
    y = 552
    for line in blocks[0].get("lines") or []:
        board.text((148, y), line, 44, SOFT, max_width=664)
        y += 72
    x = 892
    width = (1824 - x - 32 * (len(blocks) - 2)) // (len(blocks) - 1)
    for index, block in enumerate(blocks[1:], 1):
        fill = color_of(block.get("color", "blue"))
        board.card((x, 336, x + width, 928))
        board.bar((x + 40, 384, x + 104, 448), fill, radius=32)
        board.text((x + 72, 416), f"{index:02d}", 30, WHITE, anchor="mm")
        board.text((x + 40, 508), block["title"], 56, INK, max_width=width - 80)
        y = 624
        for line in block.get("lines") or []:
            board.text((x + 40, y), line, 42, SLATE, max_width=width - 80)
            y += 66
        board.bar((x + 40, 848, x + 112, 858), fill, radius=5)
        x += width + 32
    if image.get("footer"):
        board.footer(image["footer"])


def draw_compare(board: Board, image: dict):
    """上下分区的对话式对照：用于「不是 A，而是 B」的转折。"""
    if board.size != "16x9":
        raise SystemExit("compare 布局只用于 16x9")
    top, bottom = image["top"], image["bottom"]
    board.header(image["kicker"], image["title"])
    board.card((96, 336, 1824, 608))
    board.bar((96, 336, 108, 608), ORANGE, radius=6)
    board.text((160, 396), "旧", 40, ORANGE)
    board.text((160, 452), top["title"], 58, INK, max_width=1580)
    board.text((160, 546), "；".join(top.get("lines") or []), 42, SLATE, max_width=1580)
    board.card((96, 648, 1824, 928), fill=NIGHT)
    board.bar((96, 648, 108, 928), TEAL, radius=6)
    board.text((160, 704), "新", 40, (120, 196, 255))
    board.text((160, 760), bottom["title"], 58, WHITE, max_width=1580)
    board.text((160, 854), "；".join(bottom.get("lines") or []), 42, SOFT, max_width=1580)
    if image.get("footer"):
        board.footer(image["footer"])


def draw_path(board: Board, image: dict):
    """从左到右的短路径：用于「选路—计算—回核」这类动作顺序。"""
    if board.size != "16x9":
        raise SystemExit("path 布局只用于 16x9")
    steps = image.get("steps") or []
    if not 2 <= len(steps) <= 4:
        raise SystemExit("path 布局放 2 到 4 步")
    board.header(image["kicker"], image["title"])
    gap = 40
    width = (board.w - 192 - gap * (len(steps) - 1)) // len(steps)
    x = 96
    for index, step in enumerate(steps, 1):
        fill = color_of(step.get("color", "blue"))
        board.card((x, 360, x + width, 900))
        board.bar((x + 40, 408, x + 104, 472), fill, radius=32)
        board.text((x + 72, 440), f"{index:02d}", 30, WHITE, anchor="mm")
        board.text((x + 40, 544), step["label"], 54, INK, max_width=width - 80)
        board.text((x + 40, 664), step["text"], 42, SLATE, max_width=width - 80)
        if index < len(steps):
            board.draw.line((x + width + 8, 630, x + width + gap - 8, 630),
                            fill=ORANGE, width=6)
        x += width + gap
    if image.get("footer"):
        board.footer(image["footer"])


def draw_hero(board: Board, image: dict):
    """左侧大字主张 + 右侧纵向清单：不用统一页眉页脚，视觉骨架区别于卡片模板。"""
    if board.size != "16x9":
        raise SystemExit("hero 布局只用于 16x9")
    hero = image["hero"]
    points = image.get("points") or []
    if not 2 <= len(points) <= 3:
        raise SystemExit("hero 布局放 2 或 3 条要点")
    board.panel((0, 0, 920, board.h), NIGHT, radius=0)
    board.bar((112, 168, 122, 224), ORANGE, radius=5)
    board.text((152, 156), hero.get("tag", ""), 40, (120, 196, 255), max_width=680)
    board.text((112, 316), hero["title"], 104, WHITE, max_width=700)
    if hero.get("line"):
        board.text((112, 640), hero["line"], 50, SOFT, max_width=700)
    y = 200
    for index, point in enumerate(points, 1):
        board.text((992, y), f"{index:02d}", 40, ORANGE)
        board.text((992, y + 66), point, 52, INK, max_width=860)
        if index < len(points):
            board.rule(992, 1800, y + 182)
        y += 240


def draw_matrix(board: Board, image: dict):
    """2x2 四宫格：第一格即标题，不再有统一页眉与底部金句条。"""
    if board.size != "16x9":
        raise SystemExit("matrix 布局只用于 16x9")
    cells = image.get("cells") or []
    if len(cells) != 4:
        raise SystemExit("matrix 布局必须 4 格")
    colors = ("blue", "teal", "orange", "navy")
    positions = ((96, 96, 926, 520), (966, 96, 1824, 520),
                 (96, 560, 926, 984), (966, 560, 1824, 984))
    for (x1, y1, x2, y2), cell, color in zip(positions, cells, colors):
        fill = color_of(cell.get("color", color))
        deep = fill in (NAVY, NIGHT)
        board.card((x1, y1, x2, y2), radius=28, fill=NAVY if deep else WHITE)
        board.bar((x1 + 40, y1 + 40, x1 + 104, y1 + 48), fill, radius=4)
        board.text((x1 + 40, y1 + 76), cell.get("label", ""), 40,
                   SOFT if deep else MUTE, max_width=x2 - x1 - 80)
        board.text((x1 + 40, y1 + 152), cell["title"], 66,
                   WHITE if deep else INK, max_width=x2 - x1 - 80)
        if cell.get("line"):
            board.text((x1 + 40, y1 + 268), cell["line"], 44,
                       SOFT if deep else SLATE, max_width=x2 - x1 - 80)
        board.bar((x1 + 40, y2 - 56, x1 + 112, y2 - 46), fill, radius=5)


def draw_question(board: Board, image: dict):
    """大问句 + 两张浅卡承载的两段回答：不用页脚。"""
    if board.size != "16x9":
        raise SystemExit("question 布局只用于 16x9")
    board.text((96, 100), image["question"], 84, INK, max_width=1728)
    answers = image.get("answers") or []
    if len(answers) != 2:
        raise SystemExit("question 布局必须 2 段回答")
    y = 330
    for index, answer in enumerate(answers, 1):
        fill = ORANGE if index == 1 else TEAL
        board.card((96, y, 1824, y + 272), radius=26)
        board.bar((132, y + 48, 140, y + 224), fill, radius=4)
        board.text((184, y + 48), f"{index:02d}", 34, fill)
        board.text((184, y + 104), answer["title"], 58, INK, max_width=1560)
        board.text((184, y + 194), answer["line"], 42, SLATE, max_width=1560)
        y += 312


LAYOUTS = {
    "article_cover": draw_article_cover,
    "cards": draw_cards,
    "split": draw_split,
    "rows": draw_rows,
    "cover": draw_cover,
    "statement": draw_statement,
    "compare": draw_compare,
    "path": draw_path,
    "hero": draw_hero,
    "matrix": draw_matrix,
    "question": draw_question,
}


def _load_registry() -> dict:
    if REGISTRY_PATH.exists():
        return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return {}


def _save_registry(registry: dict) -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    REGISTRY_PATH.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")


def _image_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _allocate_layouts(count: int, exclude: list[str] | None = None) -> list[str]:
    """从可用池无放回抽取 count 个布局，保证不重复"""
    exclude = exclude or []
    pool = [l for l in PERSONAL_LAYOUTS if l not in exclude]
    if count > len(pool):
        raise SystemExit(f"可用布局不足：需 {count} 个，剩余 {len(pool)} 个")
    return random.sample(pool, count)


def _assign_colors(layouts: list[str]) -> dict[str, str]:
    """按固定色序给每个布局分配主色块色"""
    return {layout: EPISODE_COLOR_SEQ[i % len(EPISODE_COLOR_SEQ)] for i, layout in enumerate(layouts)}


def _build_preview(image_paths: list[Path], out_dir: Path) -> Path:
    """生成三图横向联排预览图（宽度压缩到 1200px）"""
    from PIL import Image
    imgs = [Image.open(p).convert("RGB") for p in image_paths]
    # 统一高度为最小高度，按比例缩放宽度
    min_h = min(im.height for im in imgs)
    resized = [im.resize((int(im.width * min_h / im.height), min_h), Image.Resampling.LANCZOS) for im in imgs]
    total_w = sum(im.width for im in resized) + 40 * (len(resized) - 1)
    preview = Image.new("RGB", (total_w, min_h), MIST)
    x = 0
    for im in resized:
        preview.paste(im, (x, 0))
        x += im.width + 40
    # 压缩到 1200px 宽用于快速预览
    if preview.width > 1200:
        scale = 1200 / preview.width
        preview = preview.resize((1200, int(preview.height * scale)), Image.Resampling.LANCZOS)
    preview_path = out_dir / "preview_联排.png"
    preview.save(preview_path, "PNG", optimize=True)
    return preview_path


def render_episode(spec: dict) -> list[Path]:
    """
    整篇级生成入口。
    spec 结构：
    {
      "line": "personal",
      "out": ".",
      "theme": "本体不是数据字典",
      "panels": [
        {"role": "cover", "title": "只给会被问到的问题修路", "top": {...}, "bottom": {...}},
        {"role": "statement", "title": "人拍板写死，模型才能引用", "blocks": [...]},
        {"role": "path", "title": "模型只选路，不算数", "steps": [...]}
      ]
    }
    """
    line = spec.get("line")
    if line not in {"personal", "mainline"}:
        raise SystemExit("line 只能是 personal 或 mainline")
    if line != "personal":
        raise SystemExit("render_episode 仅支持 personal 线")

    check_palette()
    out = Path(spec["out"])
    if not out.is_absolute():
        out = HERE / out
    out.mkdir(parents=True, exist_ok=True)

    panels = spec.get("panels") or []
    if not 2 <= len(panels) <= 4:
        raise SystemExit("panels 需要 2-4 张图")

    # 1. 自动分配布局（若未指定）
    specified_layouts = [p.get("layout") for p in panels if p.get("layout")]
    auto_count = len(panels) - len(specified_layouts)
    if auto_count > 0:
        allocated = _allocate_layouts(auto_count, exclude=specified_layouts)
        idx = 0
        for p in panels:
            if not p.get("layout"):
                p["layout"] = allocated[idx]
                idx += 1

    # 2. 检查布局不重复
    layouts = [p["layout"] for p in panels]
    if len(set(layouts)) != len(layouts):
        raise SystemExit(f"本期布局重复：{layouts}")

    # 3. 分配色序
    color_map = _assign_colors(layouts)
    for p in panels:
        p.setdefault("color", color_map[p["layout"]])

    # 4. 生成文件名（若未指定）
    for i, p in enumerate(panels, 1):
        p.setdefault("file", f"{i:02d}_16x9_{spec['theme'][:20]}.png".replace(" ", "_"))
        p.setdefault("size", "16x9")
        p.setdefault("kicker", spec.get("theme", ""))
        p.setdefault("footer", "")

    # 5. 独立封面（公众号 2.35:1），不参与正文配图与联排
    cover_path = None
    cover_spec = spec.get("cover")
    if cover_spec:
        cover = dict(cover_spec)
        cover.setdefault("size", "cover")
        cover.setdefault("layout", "article_cover")
        cover.setdefault("kicker", spec.get("theme", ""))
        cover.setdefault("file", f"00_封面_2.35x1_{spec['theme'][:20]}.png".replace(" ", "_"))
        reject_copy(collect_text(spec, cover), line)
        cover_board = Board("cover", seed=5)
        draw_article_cover(cover_board, cover)
        cover_target = out / cover["file"]
        cover_board.save(cover_target)
        cover_path = cover_target

    # 6. 逐张渲染正文配图
    written = []
    for p in panels:
        reject_copy(collect_text(spec, p), line)
        layout = p["layout"]
        if layout not in LAYOUTS:
            raise SystemExit(f"未知布局 {layout}")
        board = Board(p.get("size", "16x9"), seed=11 + 7 * len(written))
        if layout == "cover":
            draw_cover(board, p, line)
        else:
            LAYOUTS[layout](board, p)
        target = out / p["file"]
        board.save(target)
        written.append(target)

    # 7. 生成联排预览
    _build_preview(written, out)

    # 8. 写入注册表
    registry = _load_registry()
    episode_key = spec.get("theme", "unknown")
    registry[episode_key] = {}
    if cover_path is not None:
        registry[episode_key][cover_path.name] = {
            "hash": _image_hash(cover_path),
            "layout": "article_cover",
            "theme": cover.get("title", ""),
        }
    for p, path in zip(panels, written):
        registry[episode_key][p["file"]] = {
            "hash": _image_hash(path),
            "layout": p["layout"],
            "theme": p.get("title", ""),
        }
    _save_registry(registry)

    return written


def render_spec(path: Path) -> list[Path]:
    spec = json.loads(path.read_text(encoding="utf-8"))
    line = spec.get("line")
    if line not in {"personal", "mainline"}:
        raise SystemExit("line 只能是 personal 或 mainline")
    check_palette()
    out = Path(spec["out"])
    if not out.is_absolute():
        out = path.parent / out
    written = []
    for image in spec["images"]:
        reject_copy(collect_text(spec, image), line)
        layout = image.get("layout")
        if layout not in LAYOUTS:
            raise SystemExit(f"未知布局 {layout}")
        if layout == "cover":
            board = Board(image.get("size", "16x9"), seed=11 + 7 * len(written))
            draw_cover(board, image, line)
        else:
            board = Board(image.get("size", "16x9"), seed=11 + 7 * len(written))
            LAYOUTS[layout](board, image)
        target = out / image["file"]
        board.save(target)
        written.append(target)
    return written


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit("用法：python3 render.py 规格.json [--mode episode]")

    args = sys.argv[1:]
    mode = "spec"
    spec_path = None
    i = 0
    while i < len(args):
        if args[i] == "--mode" and i + 1 < len(args):
            mode = args[i + 1]
            i += 2
        elif not args[i].startswith("--"):
            spec_path = args[i]
            i += 1
        else:
            i += 1

    if not spec_path:
        raise SystemExit("缺少规格文件路径")

    if mode == "episode":
        spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
        for path in render_episode(spec):
            print(path)
    else:
        for path in render_spec(Path(spec_path)):
            print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
