#!/usr/bin/env python3
"""已发公众号：只读检查/完整备份/有限纠错。默认不提交，无删文和新发表命令。"""
import argparse
import asyncio
import hashlib
import io
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from utils.wechat_published import (expected_body, identity, kind, normal,
                                   pending_changes, public_url, require_same_kind,
                                   require_target, validate_backup, validate_quota,
                                   verification_state)


def read_plan(path, target_id):
    value = json.loads(Path(path).read_text())
    plans = value if isinstance(value, list) else [value]
    matches = [p for p in plans if target_id is None or identity(p) == target_id]
    if len(matches) != 1 or not matches[0].get("changes"):
        raise ValueError("计划须唯一匹配一个ID并包含old/new修订；多篇计划请指定--id")
    return matches[0]


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2))


def write_result(args, result):
    # 只读检查不能覆盖结果未知的提交回执，否则下一次会误以为可以重放。
    name = "receipt.json" if args.command == "patch" and args.apply else "inspection.json"
    save(Path(args.out) / name, result)


async def inventory(page):
    token = re.search(r"[?&]token=(\d+)", page.url)
    if not token:
        raise ValueError("公众号登录失效，未执行任何内容修改")
    return await page.evaluate("""async token => {
      const out=[]; let begin=0,total=1;
      while(begin<total){
        const r=await(await fetch(`/cgi-bin/appmsgpublish?sub=list&begin=${begin}&count=20&token=${token}&lang=zh_CN&f=json&ajax=1`)).json();
        if(r.base_resp?.ret) throw Error('后台列表读取失败');
        const p=JSON.parse(r.publish_page||'{}');total=p.total_count||0;
        if(!(p.publish_list||[]).length) break;
        for(const row of p.publish_list){const d=typeof row.publish_info==='string'?JSON.parse(row.publish_info):row.publish_info;
          for(const a of d.appmsg_info||[]) out.push({id:a.appmsgid,title:a.title,
            format:a.item_show_type,deleted:a.is_deleted,url:a.is_deleted?'':a.content_url,
            can_modify:a.can_modify,modify_wording:a.modify_wording,
            remain_modify_count:a.remain_modify_count,
            media_urls:(a.share_imageinfo||[]).map(i=>i.cdn_url)});}
        begin+=20;
      } return out;
    }""", token[1])


async def read_body(ctx, url):
    page = await ctx.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=40000)
        content = page.locator("#js_content")
        await content.wait_for(state="attached", timeout=10000)
        return ((await content.inner_text()).strip().replace("\xa0", " "),
                await content.inner_html(),
                await content.locator("img").evaluate_all(
                    "es=>es.map(e=>e.getAttribute('data-src')||e.src).filter(u=>u.startsWith('http'))"))
    finally:
        await page.close()


async def open_editor(page, ctx, list_url, url):
    await page.goto(list_url, wait_until="domcontentloaded")
    await page.locator("a.weui-desktop-mass-appmsg__title").first.wait_for()
    for _ in range(50):
        title = page.locator(f'a.weui-desktop-mass-appmsg__title[href="{url}"]')
        if await title.count():
            break
        first = page.locator("a.weui-desktop-mass-appmsg__title").first
        previous = await first.get_attribute("href")
        nxt = page.get_by_text("下一页", exact=True)
        if not await nxt.count():
            raise ValueError("未找到精确原文链接，停止操作")
        await nxt.first.click()
        await page.wait_for_function("u=>document.querySelector('a.weui-desktop-mass-appmsg__title')?.getAttribute('href')!==u", arg=previous)
    if await title.count() != 1:
        raise ValueError("原文链接未唯一定位，停止操作")
    card = title.locator('xpath=ancestor::*[contains(concat(" ",normalize-space(@class)," ")," weui-desktop-mass-media ")][1]')
    await card.hover()
    button = card.locator(".weui-desktop-tooltip__wrp").filter(has_text=re.compile("还可以修改")).locator("button")
    if await button.count() != 1:
        raise ValueError("修改入口不可用，先核对审核状态，禁止重复提交")
    async with ctx.expect_page() as opened:
        await button.click()
    editor = await opened.value
    await editor.get_by_role("button", name="提交修改", exact=True).wait_for()
    return editor


SELECT_TEXT = """c=>{
  const cs=[...document.querySelectorAll('.character:not(.digest_char)')];
  const n=s=>s.split(String.fromCharCode(160)).join(' ');
  const text=n(cs.map(e=>e.textContent).join('')),at=text.indexOf(c.old);
  if(at<0||text.indexOf(c.old,at+1)>=0)throw Error('旧句不唯一或不存在，停止修改');
  const start=at+c.prefix,end=start+c.oldCore.length;let pos=0,first,last;
  for(const e of cs){const size=e.textContent.length;
    if(!first&&pos+size>start)first={e,o:start-pos};
    if(pos<end&&pos+size>=end){last={e,o:end-pos};break;}pos+=size;}
  if(!first||!last)throw Error('未能定位正文选区');
  first.e.scrollIntoView({block:'center'});const r=document.createRange();
  r.setStart(first.e.firstChild,first.o);r.setEnd(last.e.firstChild,last.o);
  const s=getSelection();s.removeAllRanges();s.addRange(r);
  const b=last.e.getBoundingClientRect();last.e.dispatchEvent(new MouseEvent('mouseup',{bubbles:true,clientX:b.right,clientY:b.bottom}));
}"""


async def apply_change(page, change):
    await page.evaluate(SELECT_TEXT, change)
    label = "修改" if change["newCore"] else "删除"  # 此处只删除正文选区，非删文。
    await page.locator(f"button.weui-desktop-popover-menu__item:visible:text-is('{label}')").click()
    if change["newCore"]:
        field = page.locator("input.frm_input:visible")
        await field.fill(change["newCore"])
        # 公众号输入校验有短暂异步更新；后面仍以关闭及可见新文为完成条件。
        await page.wait_for_timeout(400)
        await page.locator("button.weui-desktop-btn_primary:visible:text-is('确定')").click()
        await field.wait_for(state="hidden")
    # textContent可能包含编辑历史；以可见文字与修改记录判断保留，再独立读公开正文。
    await page.wait_for_function("c=>document.body.innerText.split(String.fromCharCode(160)).join(' ').includes(c.new)", arg=change)


async def backup(ctx, record, folder, body, html, inline):
    from PIL import Image
    folder.mkdir(parents=True, exist_ok=True)
    urls = record["media_urls"] if kind(record) == "picture" else list(dict.fromkeys(inline))
    if kind(record) == "picture" and not urls:
        raise ValueError("未读取到平台完整轮播，不能备份为成功")
    def write(name, data):
        (folder / name).write_bytes(data)
        return {"file": name, "sha256": hashlib.sha256(data).hexdigest()}
    data = {"id": identity(record), "kind": kind(record), "url": public_url(record),
            "body": write("body.txt", body.encode()), "html": write("body.html", html.encode()), "media": []}
    for i, url in enumerate(urls):
        response = await ctx.request.get(url, timeout=30000)
        if not response.ok:
            raise ValueError(f"第{i+1}张图片下载失败，未完成备份")
        payload = await response.body()
        with Image.open(io.BytesIO(payload)) as image:
            image.verify()
        data["media"].append({**write(f"{i+1:02d}.img", payload), "source_url": url})
    save(folder / "backup.json", data)  # 只在全部图片成功后写成功清单。
    validate_backup(record, folder)
    return data


async def run(args):
    from playwright.async_api import async_playwright
    from uploader.wechat_mp_uploader.main import _launch_wechat_browser
    from utils.base_social_media import set_init_script
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    receipt = out / "receipt.json"
    if args.command != "snapshot" and receipt.exists():
        owner = json.loads(receipt.read_text()).get("id")
        if owner not in (None, args.id):
            raise ValueError("此执行目录属于其他内容ID，禁止覆盖其回执")
    async with async_playwright() as pw:
        browser = await _launch_wechat_browser(pw)
        try:
            ctx = await browser.new_context(storage_state=str(ROOT / "cookiesFile/wechat_mp_account.json"), viewport={"width":1440,"height":1000})
            await set_init_script(ctx)
            page = await ctx.new_page()
            await page.goto("https://mp.weixin.qq.com/", wait_until="domcontentloaded")
            link = page.locator('a[href*="appmsgpublish"]').first
            # 折叠的侧栏也提供真实入口href；无需要求菜单当前展开。
            await link.wait_for(state="attached", timeout=15000)
            list_url = urljoin(page.url, await link.get_attribute("href"))
            await page.goto(list_url, wait_until="domcontentloaded")
            records = await inventory(page)
            save(out / "inventory.json", records)
            if args.command == "snapshot":
                return {"status":"snapshot_saved","count":len(records)}
            record = next((r for r in records if identity(r) == args.id and not r["deleted"]), None)
            if not record:
                raise ValueError("目标不存在或已删除")
            body, html, inline = await read_body(ctx, public_url(record))
            (out / "public.txt").write_text(body)
            if args.command == "backup":
                await backup(ctx, record, out, body, html, inline)
                return {"status":"backup_complete","id":args.id}
            plan = read_plan(args.plan, args.id)
            require_target(record, args.id, public_url(plan))
            expected = expected_body(body, plan["changes"])
            pending = pending_changes(body, plan["changes"])
            if not pending:
                return {"status":"public_complete","id":args.id,"pending":0}
            result = {"status":"ready" if record["can_modify"] else "review_pending", "id":args.id,"pending":len(pending)}
            if not args.apply or not record["can_modify"]:
                return result
            if receipt.exists():
                previous = json.loads(receipt.read_text())
                if previous.get("id") not in (None, args.id):
                    raise ValueError("此执行目录属于其他内容ID，禁止覆盖其回执")
                if previous.get("status") in ("submission_requested", "admin_verification_pending", "previous_submission_unverified", "public_not_updated"):
                    return {**result,"status":"previous_submission_unverified",
                            "action":"此前提交结果尚未确认；先核对后台通知与公开原文，不换目录或重复提交"}
            await backup(ctx, record, out / "before", body, html, inline)
            editor = await open_editor(page, ctx, list_url, public_url(record))
            for change in pending:
                await apply_change(editor, change)
            visible = (await editor.locator("body").inner_text()).replace("\xa0", " ")
            quota = validate_quota(visible)
            if not all(c["new"] in visible for c in plan["changes"]):
                raise ValueError("修改未完整写入，停止提交")
            save(out / "receipt.json", {**result,"status":"prepared","quota":quota})
            # 再读后台与公开基线，避免编辑期间被其他操作改变。
            fresh = next(r for r in await inventory(page) if identity(r) == args.id)
            require_target(fresh, args.id, public_url(plan))
            current, _, _ = await read_body(ctx, public_url(record))
            if not fresh["can_modify"] or normal(current) != normal(body):
                raise ValueError("目标在编辑期间改变，停止提交并重新审查")
            await editor.get_by_role("button", name="提交修改", exact=True).click()
            if "确定提交修改？" not in await editor.locator("body").inner_text():
                raise ValueError("未出现本次提交确认，停止")
            save(out / "receipt.json", {**result,"status":"submission_requested","quota":quota})
            await editor.locator("button.weui-desktop-btn_primary:visible:text-is('确定')").click()
            started = time.monotonic()
            qr_saved = False
            while urlparse(editor.url).path.endswith("masssendmodify") and time.monotonic()-started < args.auth_timeout:
                if await editor.locator("a.js_qr_reload:visible").count():
                    break  # 失败/过期先查后台和公开原文，不盲刷二维码或重提。
                qr = editor.locator(".qrcheck_img")
                if await qr.count() and await qr.evaluate("e=>e.complete&&e.naturalWidth>0") and not qr_saved:
                    await qr.screenshot(path=str(out / "admin_qr.png"))
                    print(json.dumps({"status":"admin_verification_required","qr":str(out / "admin_qr.png")},ensure_ascii=False),flush=True)
                    qr_saved = True
                await asyncio.sleep(2)
            fresh = next(r for r in await inventory(page) if identity(r) == args.id)
            current, _, _ = await read_body(ctx, public_url(record))
            (out / "public.txt").write_text(current)
            state = verification_state(fresh, current, expected)
            if state != "public_complete" and urlparse(editor.url).path.endswith("masssendmodify"):
                state = "admin_verification_pending"
            return {"status":state,"id":args.id,"quota":quota,"modify_wording":fresh["modify_wording"]}
        finally:
            await browser.close()


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("snapshot", "backup", "patch"):
        sub = subs.add_parser(name)
        sub.add_argument("--out", required=True)
        if name != "snapshot": sub.add_argument("--id", type=int, required=True)
        if name == "patch":
            sub.add_argument("--plan", required=True)
            sub.add_argument("--apply", action="store_true", help="按已授权计划提交原文有限纠错；默认只读")
            sub.add_argument("--auth-timeout", type=int, default=180, choices=range(1,301), metavar="1..300")
    check = subs.add_parser("check-delete", help="只校验同类比较与完整备份，不执行删文")
    check.add_argument("--inventory", required=True)
    check.add_argument("--target", type=int, required=True)
    check.add_argument("--keep", type=int, required=True)
    check.add_argument("--backup-dir", required=True)
    return parser


def main():
    args = build_parser().parse_args()
    try:
        if args.command == "check-delete":
            records = json.loads(Path(args.inventory).read_text())
            target = next(r for r in records if identity(r) == args.target)
            keep = next(r for r in records if identity(r) == args.keep)
            require_same_kind(target, keep)
            validate_backup(target, args.backup_dir)
            result = {"status":"checks_passed_not_deleted","target":args.target,"keep":args.keep,"kind":kind(target)}
        else:
            result = asyncio.run(run(args))
            write_result(args, result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0 if result["status"] in ("public_complete","snapshot_saved","backup_complete","checks_passed_not_deleted","ready") else 2
    except Exception as exc:
        # 不输出会话token或整段后台响应。
        message = re.sub(r"([?&](?:token|tempkey|access_token)=)[^&\s]+",r"\1REDACTED",str(exc))
        print(json.dumps({"status":"stopped","error":message},ensure_ascii=False),flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
