#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按精确标题删除微信公众号草稿（不可逆，需 --confirm 才真正执行）。

默认 dry-run：只定位并打印将删除的草稿。加 --confirm 才点击删除并确认。
"""
from __future__ import annotations

import argparse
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


async def run(titles: list[str], confirm: bool) -> None:
    from playwright.async_api import async_playwright
    targets = {_norm(t) for t in titles}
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

        all_titles = await page.evaluate(
            """() => [...document.querySelectorAll('.publish_card_container')].map(el =>
                (el.querySelector('.weui-desktop-publish__title, .card_appmsg_title, h4')?.innerText ||
                 el.innerText || '').trim().split('\\n')[0]).filter(t => t)"""
        )
        for i, title in enumerate(all_titles):
            if _norm(title) not in targets:
                continue
            card = page.locator(".publish_card_container").nth(i)
            print(f"{'删除' if confirm else '将删'}: {title}")
            if not confirm:
                continue
            await card.hover()
            await page.wait_for_timeout(700)
            # 第一个 tooltip 图标是删除（SVG 垃圾桶：path 以 M20.5 4.5 开头）；
            # 第二个是编辑（path 以 M13 4 开头）。须用 DOM 校验，不能靠位置猜。
            icons = card.locator(".weui-desktop-card__action .weui-desktop-tooltip__wrp a.weui-desktop-icon-btn")
            if await icons.count() < 2:
                print(f"  [跳过] 操作图标不足：{await icons.count()}")
                continue
            delete_icon = icons.nth(0)
            svg = await delete_icon.locator("svg path").last.get_attribute("d") or ""
            if "M20.5" not in svg:
                print(f"  [跳过] 第一个图标不是删除（path={svg[:40]}），停止以免误操作")
                continue
            await delete_icon.click(timeout=10000)
            await page.wait_for_timeout(1200)
            # 确认弹窗：点「确定/删除」按钮
            for label in ("确定", "删除", "确认"):
                btn = page.get_by_role("button", name=label).last
                if await btn.count():
                    try:
                        await btn.click(timeout=5000)
                        print("  [已删除]")
                        break
                    except Exception:
                        pass
            else:
                print("  [提醒] 未找到确认按钮，请人工核对是否已删除")
            await page.wait_for_timeout(1500)
            # 重新载入，避免索引漂移
            await page.goto(url, timeout=60000, wait_until="domcontentloaded")
            await page.wait_for_timeout(4000)
            all_titles = await page.evaluate(
                """() => [...document.querySelectorAll('.publish_card_container')].map(el =>
                    (el.querySelector('.weui-desktop-publish__title, .card_appmsg_title, h4')?.innerText ||
                     el.innerText || '').trim().split('\\n')[0]).filter(t => t)"""
            )
        await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="按标题删除公众号草稿（需 --confirm）")
    parser.add_argument("--titles", required=True, help="标题列表，逗号分隔（精确匹配，空格归一化）")
    parser.add_argument("--confirm", action="store_true", help="真正执行删除；不加则只预演")
    args = parser.parse_args()
    titles = [t.strip() for t in args.titles.split(",") if t.strip()]
    asyncio.run(run(titles, args.confirm))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
