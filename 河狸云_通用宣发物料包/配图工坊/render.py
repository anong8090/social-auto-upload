#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按规格 JSON 生成个人 IP 或主线配图。不要再复制旧的网格脚本。

用法：
  python3 河狸云_通用宣发物料包/配图工坊/render.py 规格.json

规格：
  line: 内容线 ID（旧规格 mainline 对应 lanxu），版式读 visual_theme
  out: 输出目录
  images: 每张图一个对象
    file, size(16x9|3x4), layout(cards|split|rows|cover|statement|compare|path
                                  |hero|matrix|question|article_cover)
    kicker, title, footer
    cards: [{label, lines, color?, role?}]  layout=cards
    left/center/right: {title, lines}       layout=split；center 可写 icon: arrow|gap|vs
    rows: [{label, text, color?, role?}]    layout=rows
    statement: [{title, lines, color?}]     layout=statement
    top/bottom: {title, lines}              layout=compare
    steps: [{label, text, color?, role?}]   layout=path
    points: [短句]                           layout=cover / hero
    cells: [{label, title, line, color?}]   layout=matrix；可加 legend
    legend: [{color, label}]                layout=matrix 四色图例
    motif: gap|fork|none                    2.35:1 封面的极简图形，默认 gap
    relation: 说明「比较 / 顺序 / 并列 / 转折」，帮助自动选版式
    shot: 横版产品真实界面截图文件名          仅 mainline
    portrait_shot: 竖版产品真实界面截图文件名  仅 mainline，放在标题和要点之间

  role 可选 problem / solution / action / context / deep，用来给颜色赋予语义；
  不写 role 时按版式默认色序。全文任何文字相交都会在落盘前报错。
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
    content_lines,
    reject_copy,
)

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
REGISTRY_PATH = ASSETS / "image-registry.json"

# 个人 IP 可用布局池（cover 仅主线）
PERSONAL_LAYOUTS = ["cards", "split", "rows", "statement", "compare", "path",
                    "hero", "matrix", "question"]
# 语义色：同一篇里「问题/做法/背景/结论」保持同一种颜色，颜色才承载信息
ROLE_COLORS = {
    "problem": "orange",
    "issue": "orange",
    "solution": "teal",
    "action": "teal",
    "context": "blue",
    "neutral": "blue",
    "deep": "navy",
    "result": "navy",
}
# 版式与内容关系的对应，代替「无放回随机」
LAYOUT_HINTS = {
    "compare": ("不是", "而是", "旧", "新", "误区", "真相", "表面", "实际", "以为", "对照"),
    "statement": ("写死", "边界", "红线", "底线", "判断", "原则", "必须", "不能", "三件事"),
    "path": ("先", "再", "最后", "步骤", "流程", "链路", "验收", "回核", "选路", "计算", "顺序"),
    "cards": ("三类", "四种", "分别", "并列", "几个", "维度", "分类", "对比"),
    "rows": ("阶段", "演进", "递进", "层层", "由浅入深", "时间", "优先", "排序"),
    "split": ("左右", "两侧", "三方", "角色", "人工", "系统", "业务", "对照"),
    "matrix": ("四类", "四种", "四象限", "缺口", "方面", "分组"),
    "question": ("？", "?", "是否", "有没有", "怎么", "为什么"),
    "hero": ("一句话", "核心", "最重要", "主张"),
}
DEFAULT_SEQ = ("blue", "teal", "orange", "navy")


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


def seed_for(text: str, salt: int = 0) -> int:
    """让同一主题每次生成稳定，不同主题的底图与抽签结果有差异。"""
    return int(hashlib.sha1(f"{salt}:{text}".encode("utf-8")).hexdigest()[:6], 16)


def color_name(item: dict, fallback: str) -> str:
    role = str(item.get("role") or "").lower()
    if role in ROLE_COLORS:
        return ROLE_COLORS[role]
    return item.get("color") or fallback


NO_START = "，。、；：？！）】」』》…%’”"
NO_END = "（【「『《‘“"


def wrap_lines(board: Board, text: str, size: int, max_width: int,
               weight: str = "semibold") -> list[str]:
    """按像素宽度断行，保留原文里的换行，并做基础的避头尾处理。

    - 逗号、句号等不能出现在行首：把上一行最后一个字一起挪下来。
    - 左括号、左引号不能留在行尾：把它挪到下一行开头。
    """
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        current = ""
        for char in paragraph:
            trial = current + char
            if not current or board.text_width(trial, size, weight) <= max_width:
                current = trial
            elif char in NO_START and len(current) > 1:
                lines.append(current[:-1])
                current = current[-1] + char
            elif current[-1] in NO_END:
                lines.append(current[:-1])
                current = current[-1] + char
            else:
                lines.append(current)
                current = char
        lines.append(current)
    return lines or [""]


def infer_layout(panel: dict) -> str | None:
    """先看数据形状。形状本身已经决定了版式，不该再随机抽。"""
    if panel.get("steps"):
        return "path"
    if panel.get("cells") and len(panel["cells"]) == 4:
        return "matrix"
    if panel.get("statement"):
        return "statement"
    if panel.get("top") and panel.get("bottom"):
        return "compare"
    if panel.get("left") and panel.get("right"):
        return "split"
    if panel.get("question") and panel.get("answers"):
        return "question"
    if panel.get("hero"):
        return "hero"
    if panel.get("rows"):
        return "rows"
    if panel.get("cards"):
        return "cards"
    return None


def recent_layout_counts(registry: dict, episodes: int = 3) -> dict[str, int]:
    counts: dict[str, int] = {}
    for episode in list(registry)[-episodes:]:
        for info in (registry[episode] or {}).values():
            layout = info.get("layout")
            if layout:
                counts[layout] = counts.get(layout, 0) + 1
    return counts


def choose_layouts(panels: list[dict], registry: dict, theme: str) -> list[str]:
    """按数据形状 > 内容关系 > 最近使用次数 选版式，最后才随机。"""
    rng = random.Random(seed_for(theme, 1))
    recent = recent_layout_counts(registry)
    used: list[str] = []
    for index, panel in enumerate(panels, 1):
        explicit = panel.get("layout")
        if explicit:
            used.append(explicit)
            continue
        inferred = infer_layout(panel)
        if inferred:
            if inferred in used:
                raise SystemExit(
                    f"第 {index} 张图的数据结构是 {inferred}，但本期已用过；"
                    f"请换一种结构，或显式指定 layout")
            used.append(inferred)
            continue
        text = collect_text({}, panel)
        scores = []
        for layout in PERSONAL_LAYOUTS:
            if layout in used:
                continue
            score = sum(2 for keyword in LAYOUT_HINTS.get(layout, ()) if keyword in text)
            score -= recent.get(layout, 0)
            scores.append((score, layout))
        if not scores:
            raise SystemExit(f"第 {index} 张图没有可选版式，请补充内容或指定 layout")
        top = max(score for score, _ in scores)
        candidates = sorted(layout for score, layout in scores if score == top)
        used.append(rng.choice(candidates))
    return used


def _arrow(board: Board, x1: int, x2: int, y: int, color=ORANGE, width: int = 5):
    """两卡之间的动作方向，比一根短横线更容易读懂。"""
    board.draw.line((x1, y, x2 - 16, y), fill=color, width=width)
    board.draw.polygon(((x2 - 18, y - 11), (x2, y), (x2 - 18, y + 11)), fill=color)


def draw_cards(board: Board, image: dict):
    cards = image.get("cards") or []
    if not 2 <= len(cards) <= 3:
        raise SystemExit("cards 布局只放 2 或 3 张卡，一张图只讲一件事")
    board.header(image["kicker"], image["title"])
    if board.size == "16x9":
        gap = 32
        width = (board.w - 192 - gap * (len(cards) - 1)) // len(cards)
        height = max(380, min(580, max(308 + 70 * len(c.get("lines") or []) for c in cards)))
        top = 348 + (580 - height) // 2
        x = 96
        for index, card in enumerate(cards, 1):
            _card_wide(board, card, index, x, top, x + width, top + height)
            x += width + gap
    else:
        heights = [max(196, 142 + 54 * len(c.get("lines") or [])) for c in cards]
        height = max(heights)
        total = len(cards) * height + 28 * (len(cards) - 1)
        y = 348 + max(0, (888 - total) // 2)
        for index, card in enumerate(cards, 1):
            _card_flat(board, card, index, 72, y, board.w - 72, y + height)
            y += height + 28
    if image.get("footer"):
        board.footer(image["footer"])


def _card_wide(board: Board, card: dict, index: int, x1, y1, x2, y2):
    fill = color_of(color_name(card, DEFAULT_SEQ[(index - 1) % len(DEFAULT_SEQ)]))
    board.card((x1, y1, x2, y2))
    board.bar((x1 + 44, y1 + 44, x1 + 108, y1 + 108), fill, radius=32)
    board.text((x1 + 76, y1 + 76), f"{index:02d}", 30, WHITE, anchor="mm")
    lines = card.get("lines") or []
    block_h = 88 + 30 + len(lines) * 70
    area_top, area_bottom = y1 + 150, y2 - 36
    cursor = area_top + max(0, (area_bottom - area_top - block_h) // 2)
    board.text((x1 + 44, cursor), card["label"], 68, INK, max_width=x2 - x1 - 88)
    y = cursor + 88 + 30
    for line in lines:
        board.text((x1 + 44, y), line, 44, SLATE, max_width=x2 - x1 - 88)
        y += 70
    board.bar((x1 + 44, y2 - 52, x1 + 116, y2 - 42), fill, radius=5)


def _card_flat(board: Board, card: dict, index: int, x1, y1, x2, y2):
    fill = color_of(color_name(card, DEFAULT_SEQ[(index - 1) % len(DEFAULT_SEQ)]))
    board.card((x1, y1, x2, y2), radius=26)
    board.bar((x1 + 40, y1 + 38, x1 + 48, y2 - 38), fill, radius=4)
    lines = (card.get("lines") or [])[:2]
    block_h = 62 + len(lines) * 54
    cursor = y1 + max(24, (y2 - y1 - block_h) // 2)
    board.text((x1 + 80, cursor), card["label"], 50, INK, max_width=x2 - x1 - 140)
    y = cursor + 62
    for line in lines:
        board.text((x1 + 80, y), line, 40, SLATE, max_width=x2 - x1 - 140)
        y += 54


def draw_split(board: Board, image: dict):
    board.header(image["kicker"], image["title"])
    if board.size != "16x9":
        raise SystemExit("split 布局只用于 16x9，竖版改用 rows")
    left, center, right = image["left"], image["center"], image["right"]
    top, bottom = 336, 928
    board.card((96, top, 900, bottom))
    board.panel((932, top, 1068, bottom), NAVY, radius=24)
    board.card((1100, top, 1824, bottom), fill=NAVY)

    left_lines = left.get("lines") or []
    left_block = 80 + 24 + len(left_lines) * 84
    y = top + max(40, (bottom - top - left_block) // 2)
    board.text((144, y), left["title"], 62, INK, max_width=712)
    y += 104
    for line in left_lines:
        board.dot(164, y + 24, 10, BLUE)
        board.text((200, y), line, 44, INK, max_width=660)
        y += 84

    # 中缝是「关系」本身：虚线 + 图标，而不是把说明硬塞进窄条
    cx, cy = 1000, (top + bottom) // 2
    for offset in range(0, bottom - top - 80, 28):
        board.draw.line((cx, top + 50 + offset, cx, min(top + 50 + offset + 13, bottom - 50)),
                        fill=(58, 74, 102), width=3)
    center_text = "".join(center.get("lines") or [])
    icon = center.get("icon") or (
        "gap" if any(word in center_text for word in ("漏", "缺", "少", "差", "断")) else "arrow")
    if icon == "gap":
        # 缺口用菱形标记，别再画成「暂停键」
        board.draw.polygon(((cx, cy - 20), (cx + 20, cy), (cx, cy + 20), (cx - 20, cy)),
                           fill=ORANGE)
        board.draw.polygon(((cx, cy - 8), (cx + 8, cy), (cx, cy + 8), (cx - 8, cy)),
                           fill=NIGHT)
    else:
        board.dot(cx, cy, 38, ORANGE)
        if icon == "vs":
            board.text((cx, cy), "VS", 40, WHITE, anchor="mm", max_width=64)
        else:
            board.draw.line((cx - 10, cy - 14, cx + 12, cy), fill=WHITE, width=7)
            board.draw.line((cx + 12, cy, cx - 10, cy + 14), fill=WHITE, width=7)
    center_lines = center.get("lines") or []
    if center_lines:
        board.text((cx, cy - 104), center_lines[0], 40, SOFT, anchor="mm", max_width=120)
    if len(center_lines) > 1:
        board.text((cx, cy + 104), center_lines[1], 40, SOFT, anchor="mm", max_width=120)

    right_lines = right.get("lines") or []
    right_block = 80 + 32 + len(right_lines) * 88
    y = top + max(40, (bottom - top - right_block) // 2)
    board.text((1140, y), right["title"], 62, WHITE, max_width=644)
    y += 112
    for line in right_lines:
        board.text((1140, y), line, 44, SOFT, max_width=644)
        y += 88
    if image.get("footer"):
        board.footer(image["footer"])


def draw_rows(board: Board, image: dict):
    rows = image.get("rows") or []
    if not 2 <= len(rows) <= 3:
        raise SystemExit("rows 布局只放 2 或 3 行")
    board.header(image["kicker"], image["title"])
    wide = board.size == "16x9"
    label_size = 52 if wide else 44
    text_size = 44 if wide else 40
    label_cap = 360 if wide else 320
    label_step = int(label_size * 1.3)
    text_step = int(text_size * 1.3)
    padding = 34
    gap = 20
    area_top = 348 if wide else 352
    area_bottom = 940 if wide else 1236
    left, right = 96, board.w - 96

    label_col = min(label_cap, max(
        board.text_width(row.get("label", ""), label_size) for row in rows))
    label_col = max(label_col, 80)
    text_x = 184 + label_col + 48
    text_width = right - text_x - 56

    prepared = []
    for row in rows:
        label_lines = wrap_lines(board, row.get("label", ""), label_size, label_col)
        text_lines = wrap_lines(board, row.get("text", ""), text_size, text_width)
        height = max(150, max(len(label_lines) * label_step,
                              len(text_lines) * text_step) + padding * 2)
        prepared.append((row, label_lines, text_lines, height))

    total = sum(item[3] for item in prepared) + gap * (len(prepared) - 1)
    y = area_top + max(0, (area_bottom - area_top - total) // 2)
    for index, (row, label_lines, text_lines, height) in enumerate(prepared, 1):
        fill = color_of(color_name(row, DEFAULT_SEQ[(index - 1) % len(DEFAULT_SEQ)]))
        board.card((left, y, right, y + height), radius=26)
        board.bar((132, y + 30, 140, y + height - 30), fill, radius=4)
        label_block = len(label_lines) * label_step
        label_y = y + (height - label_block) // 2 + 4
        for line_index, line in enumerate(label_lines):
            board.text((184, label_y + line_index * label_step), line,
                       label_size, INK, max_width=label_col)
        text_block = len(text_lines) * text_step
        text_y = y + (height - text_block) // 2 - 2
        for line_index, line in enumerate(text_lines):
            board.text((text_x, text_y + line_index * text_step), line,
                       text_size, SLATE, max_width=text_width)
        y += height + gap
    if image.get("footer"):
        board.footer(image["footer"])


def _cover_motif(board: Board, motif: str) -> None:
    """两侧极淡的几何图形。用「缺口/分叉」代替纯装饰圆环，缩略图也能读出问题。"""
    if motif == "none":
        return
    faint = (36, 52, 88)
    y = 270
    for left in (True, False):
        if motif == "fork":
            base_x = 240 if left else board.w - 240
            join_x = 430 if left else board.w - 430
            tip_x = 620 if left else board.w - 620
            board.draw.line((base_x, y + 60, join_x, y), fill=faint, width=3)
            board.draw.line((join_x, y, tip_x, y - 60), fill=faint, width=3)
            board.draw.line((join_x, y, tip_x, y + 60), fill=faint, width=3)
        else:
            x1 = 240 if left else board.w - 760
            x2 = board.w - 1440 if left else board.w - 240
            mid = (x1 + x2) // 2
            board.draw.line((x1, y, mid - 54, y), fill=faint, width=3)
            board.draw.line((mid + 54, y, x2, y), fill=faint, width=3)
            board.draw.rectangle((mid - 26, y - 6, mid + 26, y + 6), fill=ORANGE)


def draw_article_cover(board: Board, image: dict):
    """公众号封面（2.35:1）：居中构图，微信按 1:1 裁切时中心内容仍完整。

    缩略图很小，所以只有三层：短标签、一句主标题、一行副标题。
    """
    if board.size != "cover":
        raise SystemExit("article_cover 只用于 cover 尺寸 2160x920")
    cx = board.w / 2
    _cover_motif(board, image.get("motif", "gap"))
    kicker = image.get("kicker", "")
    title = image["title"]
    board.text((cx, 168), kicker,
               board.fit_size(kicker, 44, board.w - 520, minimum=40),
               (120, 196, 255), anchor="mm", max_width=board.w - 520)
    board.text((cx, 396), title,
               board.fit_size(title, 96, 1720, minimum=64),
               WHITE, anchor="mm", max_width=1720)
    board.bar((cx - 44, 532, cx + 44, 541), ORANGE, radius=4)
    if image.get("subtitle"):
        subtitle = image["subtitle"]
        board.text((cx, 646), subtitle,
                   board.fit_size(subtitle, 54, 1720, minimum=40),
                   SOFT, anchor="mm", max_width=1720)


def draw_cover(board: Board, image: dict, theme: str):
    if theme != "mainline":
        raise SystemExit("cover 带界面截图只给通用宣发（mainline 版式）；个人 IP 用 cards、split 或 rows")
    left = board.logo() if image.get("logo", True) else 96
    board.header(image["kicker"], image["title"], left=left)
    points = image.get("points") or []
    if not 2 <= len(points) <= 3:
        raise SystemExit("cover 只放 2 或 3 个短句")
    wide = board.size == "16x9"
    if wide and image.get("shot"):
        board.card((1140, 348, 1824, 928))
        board.shot(image["shot"], (1160, 368, 1804, 908))
        max_width = 940
    else:
        max_width = board.w - 192
    point_size = 50
    text_width = max_width - 72
    line_step = int(point_size * 1.32)
    blocks = [wrap_lines(board, point, point_size, text_width) for point in points]

    # 标题可能多行，正文区要相应下移，避免压住标题
    title_lines = str(image["title"]).count("\n") + 1
    if wide:
        area_top = 380 + 110 * (title_lines - 1)
    else:
        # 竖版标题两行在 y≈342 结束，400 起排仍有余量；三行才需要下移
        area_top = 400 + 100 * max(0, title_lines - 2)
    area_bottom = (board.h - 204) if not wide else 876
    if not wide and image.get("portrait_shot"):
        shot_top = area_top + 14
        shot_bottom = shot_top + 424
        board.card((96, shot_top, 984, shot_bottom))
        board.shot(image["portrait_shot"], (112, shot_top + 16, 968, shot_bottom - 16))
        area_top = shot_bottom + 30
    text_total = sum(len(block) * line_step for block in blocks)
    slots = max(1, len(blocks) - 1)
    gap = min(220, max(56, (area_bottom - area_top - text_total) // slots))
    total = text_total + gap * (len(blocks) - 1)
    y = area_top + max(0, (area_bottom - area_top - total) // 2)
    for index, block in enumerate(blocks, 1):
        board.dot(126, y + 28, 12, (TEAL, BLUE, ORANGE)[(index - 1) % 3])
        for line_index, text in enumerate(block):
            board.text((168, y + line_index * line_step), text, point_size, INK,
                       max_width=text_width)
        y += len(block) * line_step + gap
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
    main_lines = blocks[0].get("lines") or []
    main_block = 82 + 28 + len(main_lines) * 76
    y = 336 + max(36, (592 - main_block) // 2)
    board.text((148, y), blocks[0]["title"], 62, WHITE, max_width=664)
    y += 110
    for line in main_lines:
        board.text((148, y), line, 44, SOFT, max_width=664)
        y += 76
    x = 892
    width = (1824 - x - 32 * (len(blocks) - 2)) // (len(blocks) - 1)
    for index, block in enumerate(blocks[1:], 1):
        fill = color_of(color_name(block, DEFAULT_SEQ[index % len(DEFAULT_SEQ)]))
        board.card((x, 336, x + width, 928))
        board.bar((x + 40, 384, x + 104, 448), fill, radius=32)
        board.text((x + 72, 416), f"{index:02d}", 30, WHITE, anchor="mm")
        lines = block.get("lines") or []
        block_h = 68 + 28 + len(lines) * 68
        area_top, area_bottom = 336 + 150, 928 - 64
        cursor = area_top + max(0, (area_bottom - area_top - block_h) // 2)
        board.text((x + 40, cursor), block["title"], 56, INK, max_width=width - 80)
        cursor += 96
        for line in lines:
            board.text((x + 40, cursor), line, 42, SLATE, max_width=width - 80)
            cursor += 68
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

    def block(y1, y2, data, dark: bool, label: str):
        lines = wrap_lines(board, "；".join(data.get("lines") or []), 42, 1580)
        block_h = 54 + 90 + len(lines) * 54
        y = y1 + max(16, (y2 - y1 - block_h) // 2)
        board.text((160, y), label, 40, (120, 196, 255) if dark else ORANGE)
        board.text((160, y + 58), data["title"], 58, WHITE if dark else INK,
                   max_width=1580)
        y += 144
        for line in lines:
            board.text((160, y), line, 42, SOFT if dark else SLATE, max_width=1580)
            y += 54

    board.card((96, 336, 1824, 608))
    board.bar((96, 336, 108, 608), ORANGE, radius=6)
    block(336, 608, top, dark=False, label="旧")
    board.card((96, 648, 1824, 928), fill=NIGHT)
    board.bar((96, 648, 108, 928), TEAL, radius=6)
    block(648, 928, bottom, dark=True, label="新")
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
    prepared = [wrap_lines(board, step.get("text", ""), 42, width - 80) for step in steps]
    content_h = max(54 + 30 + len(lines) * 56 for lines in prepared)
    height = max(360, min(540, content_h + 174))
    top = 360 + (540 - height) // 2
    bottom = top + height
    x = 96
    for index, (step, lines) in enumerate(zip(steps, prepared), 1):
        fill = color_of(color_name(step, DEFAULT_SEQ[(index - 1) % len(DEFAULT_SEQ)]))
        board.card((x, top, x + width, bottom))
        board.bar((x + 40, top + 40, x + 104, top + 104), fill, radius=32)
        board.text((x + 72, top + 72), f"{index:02d}", 30, WHITE, anchor="mm")
        block_h = 74 + 28 + len(lines) * 56
        area_top, area_bottom = top + 140, bottom - 56
        cursor = area_top + max(0, (area_bottom - area_top - block_h) // 2)
        board.text((x + 40, cursor), step["label"], 54, INK, max_width=width - 80)
        cursor += 102
        for line in lines:
            board.text((x + 40, cursor), line, 42, SLATE, max_width=width - 80)
            cursor += 56
        if index < len(steps):
            _arrow(board, x + width + 8, x + width + gap - 8, top + height // 2)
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
    title_lines = wrap_lines(board, hero["title"], 104, 700)
    title_y = 300
    for index, line in enumerate(title_lines):
        board.text((112, title_y + index * 140), line, 104, WHITE, max_width=700)
    if hero.get("line"):
        line_y = title_y + len(title_lines) * 140 + 56
        for index, line in enumerate(wrap_lines(board, hero["line"], 50, 700)):
            board.text((112, line_y + index * 66), line, 50, SOFT, max_width=700)

    blocks = [wrap_lines(board, point, 52, 860) for point in points]
    heights = [66 + len(block) * 66 for block in blocks]
    area_top, area_bottom = 100, 980
    slots = max(1, len(points) - 1)
    gap = min(240, max(60, (area_bottom - area_top - sum(heights)) // slots))
    total = sum(heights) + gap * (len(points) - 1)
    y = area_top + max(0, (area_bottom - area_top - total) // 2)
    for index, block in enumerate(blocks, 1):
        board.text((992, y), f"{index:02d}", 40, ORANGE)
        for line_index, line in enumerate(block):
            board.text((992, y + 66 + line_index * 66), line, 52, INK, max_width=860)
        if index < len(points):
            board.rule(992, 1800, y + heights[index - 1] + gap // 2)
        y += heights[index - 1] + gap


def draw_matrix(board: Board, image: dict):
    """2x2 四宫格：有标题时用紧凑页眉，不把规格里的 title 静默丢掉。"""
    if board.size != "16x9":
        raise SystemExit("matrix 布局只用于 16x9")
    cells = image.get("cells") or []
    if len(cells) != 4:
        raise SystemExit("matrix 布局必须 4 格")
    legend = image.get("legend") or []
    limit = 936 if legend else 984
    top = 96
    if image.get("kicker") or image.get("title"):
        if image.get("kicker"):
            board.text((96, 46), image["kicker"], 40, MUTE, max_width=1728)
        title = image.get("title", "")
        board.text((96, 106), title, board.fit_size(title, 64, 1728, minimum=48),
                   INK, max_width=1728)
        top = 210
    row_h = (limit - top - 24) // 2
    positions = ((96, top, 926, top + row_h), (966, top, 1824, top + row_h),
                 (96, top + row_h + 24, 926, top + 2 * row_h + 24),
                 (966, top + row_h + 24, 1824, top + 2 * row_h + 24))
    for cell_index, (position, cell) in enumerate(zip(positions, cells)):
        x1, y1, x2, y2 = position
        fill = color_of(color_name(cell, DEFAULT_SEQ[cell_index % 4]))
        deep = fill in (NAVY, NIGHT)
        board.card((x1, y1, x2, y2), radius=28, fill=NAVY if deep else WHITE)
        board.bar((x1 + 40, y1 + 40, x1 + 104, y1 + 48), fill, radius=4)
        line_width = x2 - x1 - 80
        line_lines = wrap_lines(board, cell.get("line", ""), 44, line_width) if cell.get("line") else []
        block_h = 76 + 86 + 20 + len(line_lines) * 54
        area_top, area_bottom = y1 + 56, y2 - 48
        cursor = area_top + max(0, (area_bottom - area_top - block_h) // 2)
        board.text((x1 + 40, cursor), cell.get("label", ""), 40,
                   SOFT if deep else MUTE, max_width=line_width)
        board.text((x1 + 40, cursor + 76), cell["title"], 66,
                   WHITE if deep else INK, max_width=line_width)
        cursor += 182
        for line in line_lines:
            board.text((x1 + 40, cursor), line, 44,
                       SOFT if deep else SLATE, max_width=line_width)
            cursor += 54
        board.bar((x1 + 40, y2 - 50, x1 + 112, y2 - 40), fill, radius=5)

    if legend:
        step = (board.w - 192) // len(legend)
        for index, item in enumerate(legend):
            x = 96 + index * step
            board.dot(x + 10, 984, 9, color_of(item.get("color", DEFAULT_SEQ[index % 4])))
            board.text((x + 32, 962), item.get("label", ""), 40, MUTE,
                       max_width=step - 40)


def draw_question(board: Board, image: dict):
    """大问句 + 两张浅卡承载的两段回答：不用页脚。"""
    if board.size != "16x9":
        raise SystemExit("question 布局只用于 16x9")
    question_lines = wrap_lines(board, image["question"], 84, 1728)
    for index, line in enumerate(question_lines):
        board.text((96, 100 + index * 104), line, 84, INK, max_width=1728)
    answers = image.get("answers") or []
    if len(answers) != 2:
        raise SystemExit("question 布局必须 2 段回答")
    prepared = [wrap_lines(board, answer.get("line", ""), 42, 1560)
                for answer in answers]
    height = max(260, max(184 + len(lines) * 52 + 28 for lines in prepared))
    total = height * 2 + 40
    area_top = 100 + len(question_lines) * 104 + 28
    y = area_top + max(0, (960 - area_top - total) // 2)
    for index, (answer, lines) in enumerate(zip(answers, prepared), 1):
        fill = color_of(color_name(answer, "orange" if index == 1 else "teal"))
        board.card((96, y, 1824, y + height), radius=26)
        board.bar((132, y + 40, 140, y + height - 40), fill, radius=4)
        board.text((184, y + 40), f"{index:02d}", 34, fill)
        board.text((184, y + 96), answer["title"], 58, INK, max_width=1560)
        cursor = y + 184
        for line in lines:
            board.text((184, cursor), line, 42, SLATE, max_width=1560)
            cursor += 52
        y += height + 40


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


def _image_ahash(path: Path) -> str:
    """16×16 均值哈希，供跨期视觉去重；只看构图，不看具体文字。

    8×8 对白卡版式太粗，不同版式也会被判成相似；16×16 能区分
    「同骨架换字」和「换了一种构图」。
    """
    from PIL import Image
    with Image.open(path) as image:
        image = image.convert("L").resize((16, 16))
        pixels = list(image.get_flattened_data() if hasattr(image, "get_flattened_data")
                      else image.getdata())
    average = sum(pixels) / len(pixels)
    return "".join("1" if pixel > average else "0" for pixel in pixels)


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


def _render_line(spec: dict) -> tuple[str, str]:
    line = spec.get("line")
    if not line:
        raise SystemExit("配图规格缺少 line")
    config = content_lines.get_content_line("general" if line == "mainline" else line)
    theme = config.get("visual_theme")
    if config.get("product") and theme not in {"personal", "mainline"}:
        theme = "mainline"
    if theme not in {"personal", "mainline"}:
        raise SystemExit(f"不支持的配图版式主题：{theme}")
    return config["id"], theme


def _draw_panel(panel: dict, line: str, seed: int, tone: int, content_line: str) -> Board:
    layout = panel["layout"]
    if layout not in LAYOUTS:
        raise SystemExit(f"未知布局 {layout}")
    board = Board(panel.get("size", "16x9"), seed=seed, tone=tone, content_line=content_line)
    if layout == "cover":
        draw_cover(board, panel, line)
    else:
        LAYOUTS[layout](board, panel)
    return board


def render_episode(spec: dict, check_only: bool = False,
                   out_override: str | None = None) -> list[Path]:
    """
    整篇级生成入口。
    spec 结构：
    {
      "line": "personal",
      "out": ".",
      "theme": "本体不是数据字典",
      "panels": [
        {"title": "只给会被问到的问题修路", "top": {...}, "bottom": {...}},
        {"title": "人拍板写死，模型才能引用", "statement": [...]},
        {"title": "模型只选路，不算数", "steps": [...]}
      ]
    }

    版式先按数据形状推断，其次按标题里的关系词打分，最后才随机；
    不再从版式池里无放回乱抽。
    """
    content_line, line = _render_line(spec)
    if line != "personal":
        raise SystemExit("render_episode 仅支持 personal 线")

    check_palette()
    theme = spec.get("theme", "")
    registry = _load_registry()
    out = Path(out_override or spec["out"])
    if not out.is_absolute():
        out = HERE / out
    if not check_only:
        out.mkdir(parents=True, exist_ok=True)

    panels = spec.get("panels") or []
    if not 2 <= len(panels) <= 4:
        raise SystemExit("panels 需要 2-4 张图")

    # 1. 按内容关系选版式
    layouts = choose_layouts(panels, registry, theme)
    for panel, layout in zip(panels, layouts):
        panel["layout"] = layout
    if len(set(layouts)) != len(layouts):
        raise SystemExit(f"本期布局重复：{layouts}")

    # 2. 生成文件名与公共字段
    for index, panel in enumerate(panels, 1):
        panel.setdefault("size", "16x9")
        panel.setdefault("file",
                         f"{index:02d}_{panel['size']}_{theme[:20]}.png".replace(" ", "_"))
        panel.setdefault("kicker", theme)
        panel.setdefault("footer", "")

    base_seed = seed_for(theme, 2)

    # 3. 独立封面（公众号 2.35:1），不参与正文配图与联排
    cover_path = None
    cover = None
    cover_spec = spec.get("cover")
    if cover_spec:
        cover = dict(cover_spec)
        cover.setdefault("size", "cover")
        cover.setdefault("layout", "article_cover")
        cover.setdefault("kicker", theme)
        cover.setdefault("file", f"00_封面_2.35x1_{theme[:20]}.png".replace(" ", "_"))
        reject_copy(collect_text(spec, cover), content_line)
        cover_board = Board("cover", seed=base_seed + 1, tone=(base_seed + 1) % 3, content_line=content_line)
        draw_article_cover(cover_board, cover)
        if check_only:
            cover_board.check_text_overlaps()
        else:
            cover_path = out / cover["file"]
            cover_board.save(cover_path)

    # 4. 逐张渲染正文配图
    written = []
    for index, panel in enumerate(panels, 1):
        reject_copy(collect_text(spec, panel), content_line)
        board = _draw_panel(panel, line, base_seed + 11 + 7 * index, (base_seed + index) % 3, content_line)
        if check_only:
            board.check_text_overlaps()
            continue
        target = out / panel["file"]
        board.save(target)
        written.append(target)

    if check_only:
        return []

    # 5. 生成联排预览
    _build_preview(written, out)

    # 6. 写入注册表（SHA + 感知哈希，供跨期去重）。
    # 指定 --out 预览目录时不写，避免把预览图登记成本期正式配图。
    if out_override is not None:
        return written
    episode_key = theme or "unknown"
    registry[episode_key] = {}
    if cover is not None and cover_path is not None:
        registry[episode_key][cover_path.name] = {
            "hash": _image_hash(cover_path),
            "ahash": _image_ahash(cover_path),
            "layout": "article_cover",
            "theme": cover.get("title", ""),
        }
    for panel, path in zip(panels, written):
        registry[episode_key][panel["file"]] = {
            "hash": _image_hash(path),
            "ahash": _image_ahash(path),
            "layout": panel["layout"],
            "theme": panel.get("title", ""),
        }
    _save_registry(registry)

    return written


def render_spec_dict(spec: dict, base_dir: Path, check_only: bool = False,
                     out_override: str | None = None) -> list[Path]:
    content_line, line = _render_line(spec)
    check_palette()
    out = Path(out_override or spec["out"])
    if not out.is_absolute():
        out = HERE / out if out_override else base_dir / out
    if not check_only:
        out.mkdir(parents=True, exist_ok=True)
    written = []
    for index, image in enumerate(spec["images"], 1):
        reject_copy(collect_text(spec, image), content_line)
        layout = image.get("layout")
        if layout not in LAYOUTS:
            raise SystemExit(f"未知布局 {layout}")
        seed = seed_for(f"{spec.get('theme', '')}:{image.get('file', '')}:{index}", 3)
        board = Board(image.get("size", "16x9"), seed=seed, tone=seed % 3, content_line=content_line)
        if layout == "cover":
            draw_cover(board, image, line)
        else:
            LAYOUTS[layout](board, image)
        if check_only:
            board.check_text_overlaps()
            continue
        target = out / image["file"]
        board.save(target)
        written.append(target)
    return written


def render_spec(path: Path, check_only: bool = False,
                out_override: str | None = None) -> list[Path]:
    spec = json.loads(path.read_text(encoding="utf-8"))
    return render_spec_dict(spec, path.parent, check_only=check_only,
                            out_override=out_override)


def verify_spec_path(path: Path) -> list[str]:
    """只渲染不落盘，返回文字重叠/溢出等问题；供 validate_images.py 调用。"""
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except Exception as error:  # noqa: BLE001
        return [f"规格文件无法解析：{error}"]
    try:
        if spec.get("panels"):
            render_episode(spec, check_only=True)
        else:
            render_spec_dict(spec, path.parent, check_only=True)
    except SystemExit as error:
        return [str(error)]
    return []


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit("用法：python3 render.py 规格.json [--mode episode] "
                         "[--out 预览目录] [--check-only]")

    args = sys.argv[1:]
    mode = "spec"
    spec_path = None
    out_override = None
    check_only = False
    i = 0
    while i < len(args):
        if args[i] == "--mode" and i + 1 < len(args):
            mode = args[i + 1]
            i += 2
        elif args[i] == "--out" and i + 1 < len(args):
            out_override = args[i + 1]
            i += 2
        elif args[i] == "--check-only":
            check_only = True
            i += 1
        elif not args[i].startswith("--"):
            spec_path = args[i]
            i += 1
        else:
            i += 1

    if not spec_path:
        raise SystemExit("缺少规格文件路径")

    if check_only:
        problems = verify_spec_path(Path(spec_path))
        if problems:
            for problem in problems:
                print(f"[未通过] {problem}")
            return 1
        print("[通过] 文字无重叠、无溢出")
        return 0

    if mode == "episode":
        spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
        for path in render_episode(spec, out_override=out_override):
            print(path)
    else:
        for path in render_spec(Path(spec_path), out_override=out_override):
            print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
