#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""个人 IP 与通用宣发主线共用的配图画布。

按手机阅读宽度画：1920 画布缩到约 390px 后，说明文字仍要能读。
底图走程序化质感（渐变 + 柔和光斑 + 细噪点），卡片带柔和投影与发丝边。
不铺工程网格，不用细体小字。
"""

from __future__ import annotations

import random
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OMNIPOST_DIR = ROOT / "omnipost"
if str(OMNIPOST_DIR) not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR))

from myUtils import content_lines  # noqa: E402

SIZES = {"16x9": (1920, 1080), "3x4": (1080, 1440), "cover": (2160, 920)}

# 主色板：大面积用深色与浅底，饱和色只出现在小面积强调上
NAVY = (11, 19, 43)
NIGHT = (13, 22, 44)
INK = (18, 38, 61)
SLATE = (86, 101, 121)
MUTE = (124, 139, 157)
BLUE = (37, 84, 216)
ORANGE = (198, 74, 18)
TEAL = (16, 118, 110)
WHITE = (255, 255, 255)
MIST = (244, 248, 252)
HAIR = (223, 232, 244)
SOFT = (206, 219, 235)
PAPER_TOP = (252, 254, 255)
PAPER_BOTTOM = (235, 242, 251)

TINTS = {
    "blue": (239, 246, 255),
    "teal": (236, 253, 245),
    "orange": (255, 247, 237),
    "navy": (241, 245, 249),
}
FILLS = {"navy": NAVY, "blue": BLUE, "teal": TEAL, "orange": ORANGE, "ink": INK, "white": WHITE}
WEIGHT = {"medium": 7, "semibold": 11}
BANNED = ("个人IP", "个人 IP", "AI 应用思考", "AI应用思考")

# 字号阶梯（1920×1080 基准）：标题 / 主张 / 正文 / 注释
STEPS = {
    "title": 96,
    "lead": 62,
    "body": 46,
    "note": 38,
}


def find_pingfang() -> Path:
    direct = Path("/System/Library/Fonts/PingFang.ttc")
    if direct.exists():
        return direct
    root = Path("/System/Library/AssetsV2/com_apple_MobileAsset_Font8")
    found = sorted(root.glob("*/AssetData/PingFang.ttc")) if root.exists() else []
    if found:
        return found[0]
    raise SystemExit("找不到苹方 PingFang.ttc，配图不改用细体代替")


PINGFANG = find_pingfang()


def rel_luminance(rgb) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(fg, bg) -> float:
    lighter = max(rel_luminance(fg), rel_luminance(bg))
    darker = min(rel_luminance(fg), rel_luminance(bg))
    return (lighter + 0.05) / (darker + 0.05)


def require_contrast(fg, bg, minimum: float, label: str) -> None:
    ratio = contrast(fg, bg)
    if ratio < minimum:
        raise SystemExit(f"{label} 对比度 {ratio:.2f} 低于 {minimum}")


def check_palette() -> None:
    for fill, label in ((BLUE, "蓝"), (TEAL, "青"), (ORANGE, "橙"), (NAVY, "深蓝")):
        require_contrast(WHITE, fill, 4.5, f"白字在{label}底")
    require_contrast(ORANGE, MIST, 3, "橙色短句在浅底")
    # 深色卡片上的浅色正文
    require_contrast(SOFT, NIGHT, 4.5, "浅字在深色卡")


def font(size: int, weight: str = "semibold") -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(PINGFANG), size, index=WEIGHT[weight])


def reject_copy(text: str, line: str) -> None:
    if any(word in text for word in BANNED) or re.search(r"第\s*\d+\s*期", text):
        raise SystemExit(f"配图文字含内部标签：{text}")
    forbidden = content_lines.forbidden_brand_terms(line) + content_lines.extra_banned_terms(line)
    if forbidden and any(word in text for word in forbidden):
        raise SystemExit(f"{line} 内容线配图命中禁用词：{text}")


def backdrop(width: int, height: int, seed: int = 7, tone: int = 0) -> Image.Image:
    """竖向渐变 + 两团柔和光斑 + 极细噪点，制造纸张质感。

    tone 让不同期、不同图的底色有轻微差异；seed 同时扰动光斑位置，
    避免整批配图看起来是同一张底图换字。
    """
    rng = random.Random(seed)
    grad = Image.new("RGB", (1, height))
    gd = ImageDraw.Draw(grad)
    for y in range(height):
        t = y / max(height - 1, 1)
        gd.point((0, y), fill=tuple(
            int(PAPER_TOP[i] + (PAPER_BOTTOM[i] - PAPER_TOP[i]) * t) for i in range(3)))
    base = grad.resize((width, height), Image.Resampling.BILINEAR)

    palettes = (
        ((180, 214, 255), (214, 244, 236)),
        ((190, 221, 255), (206, 238, 246)),
        ((176, 210, 250), (222, 242, 230)),
    )
    warm, cool = palettes[tone % len(palettes)]
    dx = rng.uniform(-0.06, 0.06)
    dy = rng.uniform(-0.05, 0.05)
    for color, fx, fy, fr, alpha in (
        (warm, 0.12 + dx, 0.14 + dy, 0.34, 46),
        (cool, 0.90 - dx, 0.89 - dy, 0.37, 40),
    ):
        cx, cy = int(width * fx), int(height * fy)
        r = int(max(width, height) * fr)
        glow = Image.new("L", (width, height), 0)
        ImageDraw.Draw(glow).ellipse((cx - r, cy - r, cx + r, cy + r), fill=alpha)
        glow = glow.filter(ImageFilter.GaussianBlur(max(r // 2, 1)))
        layer = Image.new("RGB", (width, height), color)
        base = Image.composite(layer, base, glow)

    noise = Image.effect_noise((width, height), rng.randint(10, 16)).convert("L")
    noise = noise.point(lambda v: int(128 + (v - 128) * 0.08))
    grain = Image.merge("RGB", (noise, noise, noise))
    return Image.blend(base, grain, 0.035)


def cover_backdrop(width: int, height: int, seed: int = 7, tone: int = 0) -> Image.Image:
    """公众号封面底：深色渐变 + 边缘柔光 + 细噪点，中心留干净区域放标题。"""
    rng = random.Random(seed)
    top, bottom = (17, 28, 54), (8, 13, 28)
    grad = Image.new("RGB", (1, height))
    gd = ImageDraw.Draw(grad)
    for y in range(height):
        t = y / max(height - 1, 1)
        gd.point((0, y), fill=tuple(
            int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    base = grad.resize((width, height), Image.Resampling.BILINEAR)

    tints = (
        ((37, 84, 216), (16, 118, 110)),
        ((31, 92, 214), (18, 126, 118)),
        ((44, 76, 206), (22, 112, 104)),
    )
    blue, teal = tints[tone % len(tints)]
    dx = rng.uniform(-0.05, 0.05)
    dy = rng.uniform(-0.04, 0.04)
    for color, fx, fy, fr, alpha in (
        (blue, 0.86 + dx, 0.18 + dy, 0.30, 58),
        (teal, 0.10 - dx, 0.88 - dy, 0.26, 44),
    ):
        cx, cy = int(width * fx), int(height * fy)
        r = int(max(width, height) * fr)
        glow = Image.new("L", (width, height), 0)
        ImageDraw.Draw(glow).ellipse((cx - r, cy - r, cx + r, cy + r), fill=alpha)
        glow = glow.filter(ImageFilter.GaussianBlur(max(r // 2, 1)))
        layer = Image.new("RGB", (width, height), color)
        base = Image.composite(layer, base, glow)

    noise = Image.effect_noise((width, height), rng.randint(8, 14)).convert("L")
    noise = noise.point(lambda v: int(128 + (v - 128) * 0.06))
    grain = Image.merge("RGB", (noise, noise, noise))
    return Image.blend(base, grain, 0.03)


class Board:
    def __init__(self, size: str, seed: int = 7, tone: int = 0, content_line: str = "general"):
        self.content_line = content_line
        if size not in SIZES:
            raise SystemExit(f"只支持 16x9 / 3x4 / cover，收到 {size}")
        self.size = size
        self.w, self.h = SIZES[size]
        if size == "cover":
            self.image = cover_backdrop(self.w, self.h, seed, tone)
        else:
            self.image = backdrop(self.w, self.h, seed, tone)
        self.draw = ImageDraw.Draw(self.image)
        self._text_boxes: list[tuple[tuple[int, int, int, int], str, int]] = []

    def text_width(self, content: str, size: int, weight: str = "semibold") -> float:
        f = font(size, weight)
        lines = str(content).split("\n") or [""]
        return max(self.draw.textlength(line, font=f) for line in lines)

    def fit_size(self, content: str, size: int, max_width: int,
                 weight: str = "semibold", minimum: int = 56) -> int:
        """标题过长时先降一档字号，避免直接报错；仍放不下再由 text() 拦截。"""
        while size > minimum and self.text_width(content, size, weight) > max_width:
            size -= 2
        return size

    def text(self, xy, content, size, color, weight="semibold", anchor=None, max_width=None):
        content = str(content)
        if not content:
            return
        # 手机阅读下限：正文类不小于 40px；序号徽章里的 1~2 位数字例外。
        is_seq = bool(re.fullmatch(r"\d{1,2}", content))
        if not is_seq and size < 40:
            raise SystemExit(f"说明文字不小于 40px：{content} {size}px")
        if is_seq and size < 28:
            raise SystemExit(f"序号不小于 28px：{content} {size}px")
        f = font(size, weight)
        if max_width is not None:
            box = self.draw.textbbox((0, 0), content, font=f)
            width = box[2] - box[0]
            if width > max_width:
                raise SystemExit(f"文字超出宽度：{content} {width}px > {max_width}px")
        self.draw.text(xy, content, font=f, fill=color, anchor=anchor)
        self._text_boxes.append((self.draw.textbbox(xy, content, font=f, anchor=anchor),
                                 content, size))

    def check_text_overlaps(self, min_overlap: int = 2) -> None:
        """同一张图里任意两段文字相交都视为缺陷。

        素材文案经常换，靠人眼逐张看容易漏；这里在落盘前拦一次。
        """
        problems = []
        boxes = self._text_boxes
        for index, (first, first_text, _) in enumerate(boxes):
            for second, second_text, _ in boxes[index + 1:]:
                overlap_w = min(first[2], second[2]) - max(first[0], second[0])
                overlap_h = min(first[3], second[3]) - max(first[1], second[1])
                if overlap_w > min_overlap and overlap_h > min_overlap:
                    problems.append(
                        f"文字重叠：{first_text!r} 与 {second_text!r}"
                        f"（{overlap_w}×{overlap_h}px）")
        if problems:
            raise SystemExit("；".join(problems))

    def card(self, box, radius=32, fill=WHITE, shadow=26):
        """白卡 + 柔和投影 + 发丝边，是所有版式的基础材质。"""
        x1, y1, x2, y2 = box
        sh = Image.new("L", self.image.size, 0)
        ImageDraw.Draw(sh).rounded_rectangle(
            (x1 + 2, y1 + 14, x2 + 2, y2 + 14), radius=radius, fill=shadow)
        sh = sh.filter(ImageFilter.GaussianBlur(20))
        shadow_layer = Image.new("RGB", self.image.size, (30, 48, 72))
        self.image.paste(shadow_layer, (0, 0), sh)
        self.draw = ImageDraw.Draw(self.image)
        self.draw.rounded_rectangle((x1, y1, x2, y2), radius=radius, fill=fill,
                                    outline=HAIR, width=2)

    def panel(self, box, fill, radius=28):
        self.draw.rounded_rectangle(box, radius=radius, fill=fill)

    def bar(self, box, color, radius=8):
        self.draw.rounded_rectangle(box, radius=radius, fill=color)

    def dot(self, cx, cy, r, color):
        self.draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)

    def rule(self, x1, x2, y, color=HAIR, width=2):
        self.draw.line((x1, y, x2, y), fill=color, width=width)

    def header(self, kicker: str, title: str, left: int = 96):
        wide = self.size == "16x9"
        max_width = self.w - left - 126
        title_size = self.fit_size(title, STEPS["title"] if wide else 82, max_width,
                                   minimum=64 if wide else 56)
        kicker_size = self.fit_size(kicker, 42 if wide else 40, max_width, minimum=40)
        self.bar((left, 90, left + 10, 136), ORANGE, radius=5)
        self.text((left + 30, 78), kicker, kicker_size,
                  MUTE, weight="medium", max_width=max_width)
        self.text((left + 30, 152 if wide else 146), title, title_size,
                  INK, max_width=max_width)

    def footer(self, content: str):
        top = self.h - 124
        box = (96, top, self.w - 96, top + 88)
        self.panel(box, NAVY, radius=22)
        self.text((self.w / 2, top + 44), content, 40, SOFT, anchor="mm",
                  max_width=self.w - 288)

    def logo(self):
        logo = content_lines.require_path(self.content_line, "logo")
        if not logo.exists():
            raise SystemExit(f"找不到正版 Logo：{logo}")
        mark = Image.open(logo).convert("RGBA")
        height = 72
        width = int(mark.width * height / mark.height)
        mark = mark.resize((width, height), Image.Resampling.LANCZOS)
        self.image.paste(mark, (96, 36), mark)
        self.draw = ImageDraw.Draw(self.image)
        return 96 + width + 32

    def shot(self, name: str, box):
        shots = content_lines.require_path(self.content_line, "shots").resolve()
        path = (shots / name).resolve()
        if not path.is_relative_to(shots):
            raise SystemExit(f"截图必须位于本内容线目录：{name}")
        if not path.exists():
            raise SystemExit(f"找不到已授权界面截图：{path}")
        x1, y1, x2, y2 = box
        width, height = x2 - x1, y2 - y1
        src = Image.open(path).convert("RGB")
        scale = max(width / src.width, height / src.height)
        resized = src.resize((int(src.width * scale), int(src.height * scale)),
                             Image.Resampling.LANCZOS)
        left = (resized.width - width) // 2
        top = (resized.height - height) // 2
        crop = resized.crop((left, top, left + width, top + height))
        mask = Image.new("L", (width, height), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, width, height), radius=24, fill=255)
        self.image.paste(crop, (x1, y1), mask)
        self.draw = ImageDraw.Draw(self.image)

    def save(self, path: Path):
        self.check_text_overlaps()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.image.save(path, "PNG", optimize=True)
