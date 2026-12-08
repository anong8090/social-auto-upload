#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读：打开指定标题的公众号草稿编辑页，截图查看正文里配图的实际呈现。"""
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
        ctx = await browser.new_context(storage_state=str(COOKIE), viewport={"width": 1440, "height": 1000})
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
        if idx < 0:
            print(f"未找到草稿：{target}")
            await browser.close()
            return
        card = page.locator(".publish_card_container").nth(idx)
        await card.hover()
        await page.wait_for_timeout(800)
        # 禁止按图标序号点击：草稿卡片图标顺序不稳定，曾误点发表入口。
        # 只按文本「编辑」定位，与上传器 _open_existing_draft 保持一致。
        edit_wrap = card.locator(
            ".weui-desktop-card__action .weui-desktop-tooltip__wrp"
        ).filter(has_text="编辑").first
        edit_icon = edit_wrap.locator("a.weui-desktop-icon-btn").first
        if not (await edit_icon.count() and await edit_icon.is_visible()):
            print(f"草稿「{target}」的编辑入口不可见，停止操作")
            await browser.close()
            return
        async with ctx.expect_page(timeout=15000) as popup:
            await edit_icon.click(timeout=10000)
        editor = await popup.value
        await editor.wait_for_load_state("domcontentloaded", timeout=30000)
        await editor.wait_for_timeout(6000)
        # 把正文里所有图片滚到视口并逐张截图
        mode = "wechat_preview" if "wechat_preview" in sys.argv else "editor"
        out = PROJECT_DIR / "logs"
        if mode == "editor":
            # 编辑器整体截图
            p = out / "draft_editor_full.png"
            await editor.screenshot(path=str(p), full_page=False)
            print(f"编辑器截图：{p}")
            # 统计正文图片数与实际显示尺寸
            info = await editor.evaluate(
                """() => [...document.querySelectorAll('[contenteditable="true"] img')]
                    .slice(0,5).map(img => ({
                        src: (img.getAttribute('src')||'').slice(0,60),
                        w: img.getBoundingClientRect().width,
                        h: img.getBoundingClientRect().height,
                        naturalW: img.naturalWidth, naturalH: img.naturalHeight
                    }))"""
            )
            print("正文图片：", info)
        await browser.close()


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1]))
