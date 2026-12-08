#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按稳定ID及精确标题删除公众号文章草稿（需 --kind article --confirm）。

默认 dry-run：只定位并打印将删除的草稿。加 --confirm 才点击删除并确认。
"""
from __future__ import annotations

import argparse
import asyncio
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

PROJECT_DIR = Path(__file__).resolve().parents[2]
OMNIPOST_DIR = PROJECT_DIR / "omnipost"
sys.path.insert(0, str(OMNIPOST_DIR))
from conf import LOCAL_CHROME_PATH  # noqa: E402
from utils.base_social_media import set_init_script  # noqa: E402

COOKIE = OMNIPOST_DIR / "cookiesFile" / "wechat_mp_account.json"


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s.replace("\xa0", " "))


def select_draft(cards, title, ids=None):
    matches = [c for c in cards if _norm(c["title"]) == _norm(title)
               and (not ids or c["id"] in ids)]
    if len(matches) != 1:
        raise ValueError(f"草稿标题未唯一定位：{title}；重名时用--ids指定要删的草稿ID")
    card = matches[0]
    if not card["id"].isdigit() or card["kind"] != "article" or card["items"] != 1:
        raise ValueError("目标不是唯一单篇文章草稿，拒绝按文章入口删除贴图或整组内容")
    return card


async def draft_cards(page):
    return await page.locator(".publish_card_container").evaluate_all("""cards=>cards.map(c=>{
      const titles=[...c.querySelectorAll('.weui-desktop-publish__cover__title')];
      return {id:c.querySelector('[data-appid]')?.getAttribute('data-appid')||'',
        title:(titles[0]?.innerText||'').trim(),items:titles.length,
        kind:c.querySelector('.weui-desktop-publish__cover-item_appsmg')?'article':'unknown'};
    })""")


async def run(titles: list[str], confirm: bool, ids=None) -> None:
    from playwright.async_api import async_playwright
    if len({_norm(t) for t in titles}) != len(titles):
        raise ValueError("目标标题重复，禁止对同一草稿重复操作")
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
        if not href or "type=77" not in href:
            raise ValueError("未取得文章草稿箱入口，禁止猜测URL或改用贴图入口")
        url = urljoin(page.url, href)
        await page.goto(url, timeout=60000, wait_until="domcontentloaded")
        await page.wait_for_timeout(6000)

        cards = await draft_cards(page)
        targets = [select_draft(cards, title, ids) for title in titles]
        for target in targets:
            # 每次重读ID和标题，不沿用上一次列表的位置。
            current = select_draft(await draft_cards(page), target["title"], {target["id"]})
            card = page.locator('.publish_card_container').filter(
                has=page.locator(f'[data-appid="{current["id"]}"]'))
            if await card.count() != 1:
                raise ValueError("草稿ID未唯一定位，停止删除")
            print(f"{'将执行删除' if confirm else '只读预览'}: {current['id']} {current['title']}")
            if not confirm:
                # 草稿箱卡片不区分长文文章与图文消息；同标题不同形态可能是正常双形态发布。
                print("  [提醒] 形态未确认；先用 preview_wechat_draft.py 打开编辑页核对，再决定是否删除")
                continue
            await card.hover()
            await page.wait_for_timeout(700)
            delete_icon = card.locator(".weui-desktop-card__action .weui-desktop-tooltip__wrp").filter(
                has_text=re.compile(r"^\s*删除\s*$")).locator("a.weui-desktop-icon-btn")
            if await delete_icon.count() != 1:
                raise ValueError("未找到唯一删除入口，停止操作")
            svg = await delete_icon.locator("svg path").last.get_attribute("d") or ""
            if "M20.5" not in svg:
                raise ValueError("删除图标校验失败，停止操作")
            await delete_icon.click(timeout=10000)
            await page.wait_for_timeout(1200)
            dialog = card.locator('.weui-desktop-popover:visible').filter(
                has_text="删除该内容不会删除已发表的内容")
            if await dialog.count() != 1:
                raise ValueError("不是该草稿的删除确认，停止操作")
            await dialog.get_by_role("button", name=re.compile(r"^删除\s*$")).click()
            await page.wait_for_timeout(1500)
            # 重新载入，避免索引漂移
            await page.goto(url, timeout=60000, wait_until="domcontentloaded")
            await page.wait_for_timeout(4000)
            if any(c['id'] == current['id'] for c in await draft_cards(page)):
                raise ValueError("删除后回读仍存在该ID，结果未确认，停止后续操作")
            print(f"  [回读确认已删除] {current['id']}")
        await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="按标题删除公众号草稿（需 --confirm）")
    parser.add_argument("--titles", required=True, help="标题列表，逗号分隔（精确匹配，空格归一化）")
    parser.add_argument("--kind", required=True, choices=["article"], help="该旧入口只验证过文章草稿；贴图不得套用")
    parser.add_argument("--ids", help="重名时指定草稿ID，逗号分隔")
    parser.add_argument("--confirm", action="store_true", help="真正执行删除；不加则只预演")
    args = parser.parse_args()
    titles = [t.strip() for t in args.titles.split(",") if t.strip()]
    try:
        asyncio.run(run(titles, args.confirm, set(args.ids.split(',')) if args.ids else None))
    except Exception as exc:
        message=re.sub(r"([?&](?:token|tempkey|access_token)=)[^&\s]+",r"\1REDACTED",str(exc))
        print(f"[停止] {message}",file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
