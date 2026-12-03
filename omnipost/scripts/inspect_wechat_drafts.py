#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读盘点公众号文章草稿分栏首页：列出ID、标题、封面和更新时间。

不修改、不保存、不发布任何草稿。输出 JSON 到 logs/wechat_drafts_inventory_<stamp>.json。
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


async def _run(headless: bool = True) -> list[dict]:
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=headless,
            channel="chrome",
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
            for sel in (
                'a[href*="action=list_card"][href*="type=77"]',
                'a[href*="action=list_card"]',
            ):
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
                raise RuntimeError("后台未找到草稿箱入口；cookie 可能失效，请重新登录")
            print("已定位文章草稿箱入口（不输出会话参数）", file=sys.stderr)
            await page.goto(draft_url, timeout=60000, wait_until="domcontentloaded")
            await page.wait_for_timeout(6000)

            # 草稿箱按页展示，先读第一页；如有多页由调用方决定继续翻。
            cards = await page.evaluate(
                r"""() => [...document.querySelectorAll('.publish_card_container')].map(el => {
                    const titleNode = el.querySelector('.weui-desktop-publish__title, .card_appmsg_title, h4');
                    const title = (titleNode?.innerText || el.innerText || '').trim().split('\n')[0];
                    let cover = false;
                    for (const node of el.querySelectorAll(
                        '.weui-desktop-publish__cover__thumb, .card_appmsg_thumb, [class*="cover__thumb"]')) {
                        const bg = getComputedStyle(node).backgroundImage || '';
                        if (bg && bg !== 'none' && !/url\(\s*["']?\s*["']?\s*\)/.test(bg)) { cover = true; break; }
                    }
                    const html = el.innerHTML || '';
                    const hasMmbiz = /mmbiz\.(qpic|qlogo)\.cn/i.test(html);
                    const timeNode = el.querySelector('.weui-desktop-publish__time, [class*="time"]');
                    const time = (timeNode?.innerText || '').trim();
                    const id = el.querySelector('[data-appid]')?.getAttribute('data-appid') || '';
                    const kind = el.querySelector('.weui-desktop-publish__cover-item_appsmg') ? 'article' : 'unknown';
                    return {id, kind, title, cover: cover || hasMmbiz, time, link: ''};
                }).filter(x => x.title)"""
            )
            # 整页文本兜底：若卡片选择器改版导致抓空，把可见标题列表带回来。
            if not cards:
                text = await page.evaluate("() => document.body.innerText")
                return [{"_fallback_text": text[:6000]}]
            return cards
        finally:
            await browser.close()


def main() -> int:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    cards = asyncio.run(_run(headless=True))
    out = PROJECT_DIR / "logs" / f"wechat_drafts_inventory_{stamp}.json"
    out.write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"草稿数：{len(cards)}")
    for i, c in enumerate(cards, 1):
        if "_fallback_text" in c:
            print("[提醒] 未定位到草稿卡片，已保存页面文本兜底")
            continue
        print(f"{i:2d}. ID={c['id']} {c['title'][:40]:<42} 封面={'有' if c['cover'] else '无'}  {c['time']}")
    print(f"明细：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
