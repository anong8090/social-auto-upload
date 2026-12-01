#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读探针：查看公众号草稿卡片 hover 后可见的操作入口（编辑/删除）。不点击、不修改。"""
from __future__ import annotations

import asyncio
import re
import sys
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


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True, channel="chrome",
            **({"executable_path": LOCAL_CHROME_PATH} if LOCAL_CHROME_PATH else {}),
        )
        ctx = await browser.new_context(storage_state=str(COOKIE), viewport={"width": 1440, "height": 900})
        ctx = await set_init_script(ctx)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://mp.weixin.qq.com/", timeout=60000, wait_until="domcontentloaded")
        await page.wait_for_timeout(7000)
        link = page.locator('a[href*="action=list_card"][href*="type=77"], a[href*="action=list_card"]').first
        href = await link.get_attribute("href") or ""
        if href.startswith("/"):
            url = f"https://mp.weixin.qq.com{href}"
        elif href.startswith("http"):
            url = href
        else:
            url = f"https://mp.weixin.qq.com/cgi-bin/appmsg?type=77&action=list_card&lang=zh_CN&token={_token(href)}"
        await page.goto(url, timeout=60000, wait_until="domcontentloaded")
        await page.wait_for_timeout(6000)
        cards = await page.evaluate(
            """() => [...document.querySelectorAll('.publish_card_container')].map(el =>
                (el.querySelector('.weui-desktop-publish__title, .card_appmsg_title, h4')?.innerText ||
                 el.innerText || '').trim().split('\\n')[0]).filter(t => t)"""
        )
        for i, title in enumerate(cards):
            card = page.locator(".publish_card_container").nth(i)
            await card.hover()
            await page.wait_for_timeout(700)
            info = await card.evaluate(
                """el => {
                    const wraps = [...el.querySelectorAll('.weui-desktop-card__action .weui-desktop-tooltip__wrp')];
                    return wraps.map(w => ({
                        text: (w.innerText || '').trim(),
                        icons: [...w.querySelectorAll('a')].map(a => ({
                            cls: a.className, title: a.getAttribute('title') || '',
                            aria: a.getAttribute('aria-label') || '',
                            data: a.getAttribute('data-tooltip') || '',
                            html: a.outerHTML.slice(0,900),
                            wrapText: (w.innerText||'').trim(),
                            wrapHtml: w.outerHTML.slice(0,300),
                            visible: !!(a.offsetWidth || a.offsetHeight)
                        }))
                    }));
                }"""
            )
            print(f"\n{i+1}. {title}")
            for w in info:
                print(f"   action: {w['text']} | icons: {w['icons']}")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(run())
