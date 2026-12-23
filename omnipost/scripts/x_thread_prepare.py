#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""个人 IP 内容线：把当日 内容.md 拆成 X 帖子串，并生成 ego 浏览器填帖脚本。

X 没有草稿箱：本脚本只做离线合规检查、拆帖和生成填帖脚本，
绝不启动浏览器、绝不发帖。实际填帖/发帖由 ego-browser 执行。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = OMNIPOST_DIR.parent
sys.path.insert(0, str(OMNIPOST_DIR))

from myUtils import content_lines, preflight  # noqa: E402
from scripts import compliance_check as cc  # noqa: E402

MATERIAL_ROOT = content_lines.require_path("personal", "material_root") / "AI能力分享内容线"
BRAND_EXCLUSIONS = content_lines.forbidden_brand_terms("personal")
TWEET_LIMIT = 280
THREAD_SUFFIX = "\n\n({current}/{total})"
BODY_CHAR_RANGE = (180, 320)
MAX_PARAGRAPHS = 3
MAX_SUBHEADINGS = 1
MAX_THREAD_PARTS = 10
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


def _parse_content(md_path: Path) -> Dict[str, str]:
    raw = md_path.read_text(encoding="utf-8").strip()
    lines = raw.splitlines()
    if not lines or not lines[0].startswith("# "):
        raise ValueError(f"{md_path} 首行必须是 '# 标题'")
    title = lines[0][2:].strip()
    body = "\n".join(lines[1:]).strip()
    if not title or not body:
        raise ValueError(f"{md_path} 标题或正文为空")
    return {"title": title, "body": body, "raw": raw}


def _plain_text(markdown: str) -> str:
    text = re.sub(r"^#{1,6}\s+", "", markdown, flags=re.MULTILINE)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return text.strip()


def tweet_weight(text: str) -> int:
    """X 实际计权：CJK 等宽字符按 2 计，其余按 1（280 上限≈140 个汉字）。

    2026-12-22 固化：此前按 len() 判定，中文帖会被 X 编辑器拒发。
    """
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def split_thread(text: str) -> List[str]:
    """按 X 计权 280 上限拆帖，序号后缀计入上限。"""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("X 正文不能为空")
    if tweet_weight(raw) <= TWEET_LIMIT:
        return [raw]

    reserve = tweet_weight(THREAD_SUFFIX.format(current=TWEET_LIMIT, total=TWEET_LIMIT))
    budget = TWEET_LIMIT - reserve
    if budget <= 0:
        raise ValueError("帖子串后缀过长，无法在 280 字符内拆分")

    chunks: List[str] = []
    rest = raw
    while rest:
        if tweet_weight(rest) <= budget:
            chunks.append(rest)
            break
        # 找计权不超预算的最长前缀，再回退到最近的断句符
        cut = 0
        acc = 0
        for i, ch in enumerate(rest):
            acc += 2 if unicodedata.east_asian_width(ch) in "WF" else 1
            if acc > budget:
                break
            cut = i + 1
        for sep in ("\n", "。", "，", " "):
            pos = rest.rfind(sep, 0, cut + 1)
            if pos >= cut // 2:
                cut = pos + 1
                break
        chunks.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    total = len(chunks)
    return [f"{chunk}{THREAD_SUFFIX.format(current=i + 1, total=total)}" for i, chunk in enumerate(chunks)]


def precheck(day_dir: Path) -> Dict[str, Any]:
    if not day_dir.is_dir():
        raise ValueError(f"内容目录不存在：{day_dir}")
    contents = sorted(day_dir.glob("内容.md"))
    if len(contents) != 1:
        raise ValueError(f"{day_dir} 必须且只能有一份 内容.md")
    content = _parse_content(contents[0])
    text = content["raw"]
    problems: List[str] = []

    for word in BRAND_EXCLUSIONS:
        if word in text:
            problems.append(f"个人 IP 内容线禁止出现「{word}」")
    for word in (*cc.BANNED_WORDS, *content_lines.extra_banned_terms("personal")):
        if word in text:
            problems.append(f"命中零容忍词：{word}")
    for hit in preflight.absolute_first_hits(text):
        problems.append(f"绝对化宣传用语：{hit}")

    body = _plain_text(content["body"])
    chunks = split_thread(body)
    if len(chunks) > MAX_THREAD_PARTS:
        problems.append(f"正文拆成 {len(chunks)} 条帖子，超过 {MAX_THREAD_PARTS} 条上限")
    if any(tweet_weight(c) > TWEET_LIMIT for c in chunks):
        problems.append("拆帖后仍有超过 X 计权 280 上限的帖子（中文按 2 计）")

    chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", body))
    if not (BODY_CHAR_RANGE[0] <= chinese_chars <= BODY_CHAR_RANGE[1]):
        problems.append(
            f"正文 {chinese_chars} 个中文字符，个人 IP 要求 {BODY_CHAR_RANGE[0]}~{BODY_CHAR_RANGE[1]}"
        )
    paragraphs = [p for p in body.split("\n\n") if p.strip()]
    if len(paragraphs) > MAX_PARAGRAPHS:
        problems.append(f"正文 {len(paragraphs)} 段，最多 {MAX_PARAGRAPHS} 段")
    subheadings = [line for line in body.splitlines() if re.match(r"^#{2,6}\s+", line.strip())]
    if len(subheadings) > MAX_SUBHEADINGS:
        problems.append(f"正文 {len(subheadings)} 个小标题，最多 {MAX_SUBHEADINGS} 个")

    if problems:
        raise ValueError("X 内容自检未通过：\n  - " + "\n  - ".join(problems))
    images = sorted(
        str(p.resolve()) for p in day_dir.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    )
    return {
        "date": day_dir.name,
        "title": content["title"],
        "body": body,
        "chunks": chunks,
        "images": images,
    }


def _js_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _build_ego_script(chunks: List[str], publish: bool) -> str:
    posts_js = "[\n" + ",\n".join("  " + _js_string(c) for c in chunks) + "\n]"
    return f"""// 由 x_thread_prepare.py 生成；浏览器操作全部走 ego-browser。
const fs = await import("node:fs/promises");
const POSTS = {posts_js};
const PUBLISH = {json.dumps(publish)};
const SPACE = "X发帖-" + new Date().toISOString().slice(0, 10);
const PROFILE = "Profile 1";

let task;
const existing = (await listTaskSpaces()).find(s => s.name === SPACE);
task = existing
  ? (existing.ownership === "user" ? await claimTaskSpace(SPACE) : await useTaskSpace(SPACE))
  : await createTaskSpace(SPACE, {{ profileId: PROFILE }});
const page = task.page("p1");
await page.goto("https://x.com/home", {{ waitUntil: "domcontentloaded", timeout: 60000 }});
await page.waitForFunction(() => {{
  const t = document.querySelector('[data-testid="tweetTextarea_0"]');
  const a = document.querySelector('a[aria-label="个人资料"]');
  return !!t && !!a;
}}, undefined, {{ timeout: 30000 }});

const urls = [];
for (let i = 0; i < POSTS.length; i++) {{
  const text = POSTS[i];
  await page.fill('[data-testid="tweetTextarea_0"]', text);
  await page.waitForFunction(() => {{
    const t = document.querySelector('[data-testid="tweetTextarea_0"]');
    return (t?.innerText || "").length > 0;
  }}, undefined, {{ timeout: 10000 }});
  if (!PUBLISH) {{
    const shot = await page.screenshot({{ path: "/tmp/x_thread_preview_" + (i + 1) + ".png" }});
    console.log("预览截图:", shot);
    continue;
  }}
  const button = page.locator('[data-testid="tweetButtonInline"]');
  await button.click();
  await page.waitForFunction((expected) => {{
    return document.body.innerText.includes(expected);
  }}, text.slice(0, 20), {{ timeout: 30000 }});
  const href = await page.evaluate(() => {{
    const links = [...document.querySelectorAll('a[href*="/status/"]')];
    return links.length ? links[0].href : location.href;
  }});
  urls.push(href);
  console.log(`第 ${{i + 1}}/${{POSTS.length}} 条已发送: ${{href}}`);
}}
const fs2 = await import("node:fs/promises");
await fs2.writeFile("/tmp/x_thread_result.json", JSON.stringify(urls, null, 2));
console.log("结果:", JSON.stringify(urls, null, 2));
"""


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="X 帖子串准备（离线自检 + 生成 ego 填帖脚本）")
    parser.add_argument("--date", default=date.today().isoformat(), help="内容日期 YYYY-MM-DD")
    parser.add_argument("--out", default="", help="生成的 ego 脚本路径，默认 logs/x_thread_<date>.js")
    parser.add_argument("--publish", action="store_true", help="生成的脚本允许点击发帖；不加则只预览截图")
    args = parser.parse_args(argv)

    day_dir = MATERIAL_ROOT / args.date
    try:
        assets = precheck(day_dir)
    except Exception as exc:
        print(f"❌ 自检未通过：{exc}", file=sys.stderr)
        return 2

    print(f"📦 个人 IP | {assets['date']} | {assets['title']}")
    print(f"🧵 拆成 {len(assets['chunks'])} 条 | 最多 {max(len(c) for c in assets['chunks'])} 字符 | 配图 {len(assets['images'])} 张")
    for i, chunk in enumerate(assets["chunks"]):
        print(f"  [{i + 1}/{len(assets['chunks'])}] {chunk[:80]}{'…' if len(chunk) > 80 else ''}")

    out = Path(args.out).resolve() if args.out else (PROJECT_DIR / "logs" / f"x_thread_{assets['date']}.js")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_build_ego_script(assets["chunks"], args.publish), encoding="utf-8")
    print(f"🧪 {'发布脚本' if args.publish else '预览脚本'}已生成：{out}")
    print("ℹ️ 本脚本只生成脚本，未打开浏览器、未发帖；运行方式：ego-browser nodejs \"$(cat <脚本路径>)\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
