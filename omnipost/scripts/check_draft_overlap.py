#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读抓取公众号草稿箱全部草稿正文，做标题/段落/句子三层查重。

不修改、不保存、不发布任何草稿。
输出：logs/wechat_drafts_overlap_<stamp>.json / .md
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from datetime import datetime
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
OMNIPOST_DIR = PROJECT_DIR / "omnipost"
sys.path.insert(0, str(OMNIPOST_DIR))

from conf import LOCAL_CHROME_PATH  # noqa: E402
from utils.base_social_media import set_init_script  # noqa: E402

COOKIE = OMNIPOST_DIR / "cookiesFile" / "wechat_mp_account.json"


def _token(href: str) -> str:
    m = re.search(r"token=(\d+)", href or "")
    return m.group(1) if m else ""


async def _fetch() -> list[dict]:
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True, channel="chrome",
            **({"executable_path": LOCAL_CHROME_PATH} if LOCAL_CHROME_PATH else {}),
        )
        ctx = await browser.new_context(
            storage_state=str(COOKIE), viewport={"width": 1440, "height": 900}
        )
        ctx = await set_init_script(ctx)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        try:
            await page.goto("https://mp.weixin.qq.com/", timeout=60000, wait_until="domcontentloaded")
            await page.wait_for_timeout(7000)
            draft_url = ""
            for sel in ('a[href*="action=list_card"][href*="type=77"]', 'a[href*="action=list_card"]'):
                link = page.locator(sel).first
                if await link.count():
                    href = await link.get_attribute("href") or ""
                    if href.startswith("http"):
                        draft_url = href
                    elif href.startswith("/"):
                        draft_url = f"https://mp.weixin.qq.com{href}"
                    elif _token(href):
                        draft_url = (
                            "https://mp.weixin.qq.com/cgi-bin/appmsg?"
                            f"type=77&action=list_card&lang=zh_CN&token={_token(href)}"
                        )
                    if draft_url:
                        break
            if not draft_url:
                raise RuntimeError("未找到草稿箱入口")
            await page.goto(draft_url, timeout=60000, wait_until="domcontentloaded")
            await page.wait_for_timeout(6000)

            titles = await page.evaluate(
                r"""() => [...document.querySelectorAll('.publish_card_container')]
                    .map(el => (el.querySelector('.weui-desktop-publish__title, .card_appmsg_title, h4')
                                ?.innerText || el.innerText || '').trim().split('\n')[0])
                    .filter(t => t)"""
            )
            results = []
            for i, title in enumerate(titles):
                item = {"title": title, "body": "", "error": ""}
                card = page.locator(".publish_card_container").nth(i)
                try:
                    await card.hover()
                    await page.wait_for_timeout(700)
                    edit_wrap = card.locator(
                        ".weui-desktop-card__action .weui-desktop-tooltip__wrp"
                    ).filter(has_text="编辑").first
                    edit_icon = edit_wrap.locator("a.weui-desktop-icon-btn").first
                    if not (await edit_icon.count() and await edit_icon.is_visible()):
                        item["error"] = "编辑入口不可见"
                        results.append(item)
                        continue
                    async with ctx.expect_page(timeout=15000) as popup_info:
                        await edit_icon.click(timeout=15000)
                    editor = await popup_info.value
                    await editor.wait_for_load_state("domcontentloaded", timeout=30000)
                    await editor.wait_for_timeout(5000)
                    body = await editor.evaluate(
                        r"""() => {
                            const nodes = [...document.querySelectorAll('[contenteditable="true"]')];
                            if (!nodes.length) return '';
                            nodes.sort((a,b) => (b.innerText||'').length - (a.innerText||'').length);
                            return nodes[0].innerText || '';
                        }"""
                    )
                    item["body"] = body.strip()
                    await editor.close()
                except Exception as exc:
                    item["error"] = str(exc)[:200]
                results.append(item)
            return results
        finally:
            await browser.close()


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s.replace("\xa0", " "))


def _sentences(body: str) -> list[str]:
    parts = re.split(r"[。！？；\n]", body)
    return [_norm(p) for p in parts if len(_norm(p)) >= 12]


def _paras(body: str) -> list[str]:
    return [_norm(p) for p in re.split(r"\n+", body) if len(_norm(p)) >= 20]


def _jaccard(a: str, b: str) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def analyze(items: list[dict]) -> dict:
    useful = [x for x in items if x["body"]]
    pairs = []
    for i in range(len(useful)):
        for j in range(i + 1, len(useful)):
            a, b = useful[i], useful[j]
            na, nb = _norm(a["title"]), _norm(b["title"])
            title_sim = _jaccard(na, nb)
            if na == nb or na in nb or nb in na:
                title_sim = 1.0
            pa, pb = _paras(a["body"]), _paras(b["body"])
            para_hits = []
            for x in pa:
                for y in pb:
                    if x == y:
                        para_hits.append((x[:40], 1.0))
                    elif _jaccard(x, y) > 0.85:
                        para_hits.append((x[:40], round(_jaccard(x, y), 2)))
            sa, sb = _sentences(a["body"]), _sentences(b["body"])
            sent_hits = sorted({x for x in sa if x in sb})
            pairs.append({
                "a": a["title"], "b": b["title"],
                "title_sim": round(title_sim, 2),
                "same_paras": len(para_hits),
                "same_sentences": len(sent_hits),
                "sent_samples": sent_hits[:5],
                "para_samples": para_hits[:3],
            })
    pairs.sort(key=lambda p: (p["same_sentences"], p["same_paras"], p["title_sim"]), reverse=True)
    return {"items": items, "pairs": pairs}


def main() -> int:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    items = asyncio.run(_fetch())
    result = analyze(items)

    jpath = PROJECT_DIR / "logs" / f"wechat_drafts_overlap_{stamp}.json"
    jpath.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# 公众号草稿正文查重报告", "", "## 抓取结果", ""]
    for x in items:
        lines.append(f"- {x['title']}：正文 {len(x['body'])} 字符" +
                     (f"（抓取失败：{x['error']}）" if x["error"] else ""))
    lines += ["", "## 重复度排行（按相同句子数降序）", ""]
    for p in result["pairs"][:12]:
        lines.append(f"### {p['a']}  ×  {p['b']}")
        lines.append(f"- 标题相似度 {p['title_sim']} | 相同段落 {p['same_paras']} | 相同句子 {p['same_sentences']}")
        if p["sent_samples"]:
            lines.append("- 相同句子示例：")
            for s in p["sent_samples"]:
                lines.append(f"  - {s[:60]}…")
        if p["para_samples"]:
            lines.append("- 近似段落示例：")
            for s, sim in p["para_samples"]:
                lines.append(f"  - [{sim}] {s[:60]}…")
        lines.append("")
    mpath = PROJECT_DIR / "logs" / f"wechat_drafts_overlap_{stamp}.md"
    mpath.write_text("\n".join(lines), encoding="utf-8")

    print(f"抓取草稿 {len(items)} 篇，正文非空 {sum(bool(x['body']) for x in items)} 篇")
    for p in result["pairs"][:8]:
        print(f"[{p['same_sentences']} 句 / {p['same_paras']} 段] {p['a'][:20]} × {p['b'][:20]}")
    print(f"明细：{jpath}")
    print(f"报告：{mpath}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
