#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读探针：点删除图标后 dump 弹窗 DOM 结构，不点任何确认按钮。"""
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


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s.replace("\xa0", " "))


async def run(target: str):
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
        titles = await page.evaluate(
            """() => [...document.querySelectorAll('.publish_card_container')].map(el =>
                (el.querySelector('.weui-desktop-publish__title, .card_appmsg_title, h4')?.innerText ||
                 el.innerText || '').trim().split('\\n')[0]).filter(t => t)"""
        )
        idx = next((i for i, t in enumerate(titles) if _norm(t) == _norm(target)), -1)
        print(f"目标索引：{idx}，标题：{titles[idx] if idx >= 0 else '未找到'}")
        if idx < 0:
            await browser.close()
            return
        card = page.locator(".publish_card_container").nth(idx)
        await card.hover()
        await page.wait_for_timeout(800)
        icons = card.locator(".weui-desktop-card__action .weui-desktop-tooltip__wrp a.weui-desktop-icon-btn")
        print(f"图标数：{await icons.count()}")
        # 图标顺序不稳定，序号点击曾误触发表入口；必须显式 --click 才动作。
        if "--click" not in sys.argv:
            print("只读模式：未点击任何图标；确认目标后用 --click 重跑")
            await browser.close()
            return
        await icons.nth(0).click(timeout=10000)
        await page.wait_for_timeout(2000)

        info = await page.evaluate(
            """() => {
                const out = {dialogs: [], buttons: []};
                for (const sel of ['.weui-desktop-dialog', '[role="dialog"]', '.weui-desktop-modal',
                                   '.weui-desktop-popover', '[class*="dialog"]', '[class*="modal"]']) {
                    for (const el of document.querySelectorAll(sel)) {
                        const vis = !!(el.offsetWidth || el.offsetHeight);
                        if (vis) out.dialogs.push({
                            sel, cls: el.className,
                            text: (el.innerText || '').trim().slice(0, 500),
                            html: el.outerHTML.slice(0, 1200)
                        });
                    }
                }
                for (const b of document.querySelectorAll('a,button,span')) {
                    const t = (b.innerText || '').trim();
                    if (['确定','删除','确认','取消','好的','删除草稿'].includes(t) &&
                        (b.offsetWidth || b.offsetHeight)) {
                        out.buttons.push({tag: b.tagName, cls: b.className, text: t,
                                          html: b.outerHTML.slice(0, 300)});
                    }
                }
                return out;
            }"""
        )
        import json
        print(json.dumps(info, ensure_ascii=False, indent=2)[:8000])
        await browser.close()


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1] if len(sys.argv) > 1 else "人工门不是拖延"))
