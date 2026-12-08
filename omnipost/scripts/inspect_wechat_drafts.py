#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读盘点公众号文章草稿分栏首页：列出ID、标题、封面和更新时间。

不修改、不保存、不发布任何草稿。输出 JSON 到 logs/wechat_drafts_inventory_<stamp>.json。

形态提示：草稿箱卡片不区分「文章」与「图文消息」，脚本不臆测草稿形态，统一标记
`draft_shape_unconfirmed`；同时从已发表快照（默认取最新一份
`logs/wechat_published_snapshot_*/inventory.json`）带出同名已发表条目的形态
（`format=0` 文章 / `format=8` 图文消息）。同名但形态不同的两条是正常双形态发布，
不得据此判定为重复或残稿；判定前须用 `preview_wechat_draft.py` 打开编辑页确认。
"""
from __future__ import annotations

import argparse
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
                    // 只表示卡片是图文类内容，不能区分长文文章与图文消息；形态须打开编辑页确认。
                    const kind = el.querySelector('.weui-desktop-publish__cover-item_appsmg') ? 'appmsg_card' : 'unknown';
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


FORMAT_NAMES = {0: "文章", 8: "图文消息"}


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", (s or "").replace("\xa0", " "))


def _latest_published_inventory() -> Path | None:
    cands = sorted((PROJECT_DIR / "logs").glob("wechat_published_snapshot_*/inventory.json"))
    return cands[-1] if cands else None


def _published_by_title(path: Path | None) -> dict[str, list[dict]]:
    if not path or not Path(path).is_file():
        return {}
    recs = json.loads(Path(path).read_text(encoding="utf-8"))
    same: dict[str, list[dict]] = {}
    for r in recs:
        key = _norm(r.get("title"))
        if key:
            same.setdefault(key, []).append({
                "id": r.get("id"),
                "format": r.get("format"),
                "shape": FORMAT_NAMES.get(r.get("format"), f"format={r.get('format')}"),
                "deleted": bool(r.get("deleted")),
            })
    return same


def main() -> int:
    parser = argparse.ArgumentParser(description="只读盘点公众号文章草稿")
    parser.add_argument(
        "--published",
        help="已发表快照 inventory.json；默认取 logs/wechat_published_snapshot_*/inventory.json 最新一份",
    )
    args = parser.parse_args()

    published_path = Path(args.published) if args.published else _latest_published_inventory()
    same_title = _published_by_title(published_path)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    cards = asyncio.run(_run(headless=True))
    out = PROJECT_DIR / "logs" / f"wechat_drafts_inventory_{stamp}.json"
    print(f"草稿数：{len(cards)}")
    if published_path:
        print(f"已发表快照：{published_path}")
    else:
        print("[提醒] 未找到已发表快照，无法带出同名形态；可先运行 wechat_published.py snapshot")
    for i, c in enumerate(cards, 1):
        if "_fallback_text" in c:
            print("[提醒] 未定位到草稿卡片，已保存页面文本兜底")
            continue
        hits = same_title.get(_norm(c["title"]), [])
        c["draft_shape_unconfirmed"] = True
        c["published_same_title"] = hits
        print(f"{i:2d}. ID={c['id']} {c['title'][:40]:<42} 封面={'有' if c['cover'] else '无'}  {c['time']}")
        if hits:
            shapes = "、".join(sorted({h["shape"] for h in hits}))
            print(f"     同名已发表 {len(hits)} 条（{shapes}）；草稿形态未确认，不得据此判为残稿或重复")
    out.write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"明细：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
