"""重放跨类型误删、轮播漏档、旧句歧义及编辑器延迟等真实失败模式。"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from utils.wechat_published import (expected_body, pending_changes, replacement_core,
    require_same_kind, require_target, validate_backup, validate_quota, verification_state)
from scripts.delete_wechat_drafts import select_draft


def record(id=101, format=0):
    return {"id":id,"format":format,"url":f"https://mp.weixin.qq.com/s/example{id}",
            "deleted":False,"can_modify":1,"media_urls":[]}


class ContentChecks(unittest.TestCase):
    def test_patch_is_readonly_without_explicit_apply(self):
        from scripts.wechat_published import build_parser
        args=build_parser().parse_args(['patch','--plan','plan.json','--id','101','--out','output'])
        self.assertFalse(args.apply)

    def test_readonly_check_cannot_erase_an_unverified_submission(self):
        from scripts.wechat_published import build_parser, write_result
        with tempfile.TemporaryDirectory() as folder:
            args=build_parser().parse_args(['patch','--plan','p.json','--id','101','--out',folder])
            receipt=Path(folder)/'receipt.json';original=json.dumps({'id':101,'status':'submission_requested'})
            receipt.write_text(original)
            write_result(args,{'id':101,'status':'ready'})
            self.assertEqual(receipt.read_text(),original)
            self.assertTrue((Path(folder)/'inspection.json').exists())

    def test_same_title_across_formats_is_not_a_duplicate_pair(self):
        with self.assertRaisesRegex(ValueError, "跨类型"):
            require_same_kind(record(), record(102, 8))

    def test_unknown_type_and_deleted_keep_are_rejected(self):
        for other in [dict(record(102), format=None), dict(record(102), deleted=True)]:
            with self.assertRaises(ValueError): require_same_kind(record(), other)

    def test_same_type_distinct_ids_can_be_compared(self):
        require_same_kind(record(), record(102))
        with self.assertRaises(ValueError): require_same_kind(record(), record())

    def test_patch_cannot_switch_id_url_or_type(self):
        for changed in [record(102), record(format=8), dict(record(), deleted=True),
                        dict(record(), url="https://mp.weixin.qq.com/s/other")]:
            with self.assertRaises(ValueError):
                require_target(changed,101,record()["url"])

    def test_resume_skips_already_public_changes(self):
        changes=[{"old":"旧说法","new":"已验证说法"},{"old":"绝对不审","new":"按风险审查"}]
        body="已验证说法，绝对不审。"
        self.assertEqual(len(pending_changes(body, changes)),1)
        self.assertEqual(expected_body(body, changes),"已验证说法，按风险审查。")
        self.assertEqual(pending_changes("已验证说法，按风险审查。",changes),[])

    def test_ambiguous_or_drifted_source_stops(self):
        change=[{"old":"旧句","new":"新句"}]
        for body in ["旧句旧句","旧句和新句","完全不同的文章"]:
            with self.assertRaises(ValueError): pending_changes(body,change)

    def test_repeated_prefix_uses_offset_not_first_substring(self):
        c=replacement_core("aaaa","aab")
        self.assertEqual(c["prefix"],2)
        self.assertEqual(c["oldCore"],"aa")
        self.assertEqual(c["newCore"],"b")

    def test_removal_inside_a_sentence_has_an_empty_replacement_core(self):
        self.assertEqual(replacement_core("人类1分钟确认","人类确认")["newCore"],"")

    def test_added_condition_still_selects_an_existing_character(self):
        for old,new in [("人类确认","人类审核确认"),("确认","请确认")]:
            c=replacement_core(old,new)
            self.assertTrue(c['oldCore'])
            self.assertEqual(old[:c['prefix']]+c['newCore']+old[c['prefix']+len(c['oldCore']):],new)

    def test_platform_counter_is_required_and_not_guessed_from_string_size(self):
        self.assertEqual(validate_quota("已修改正文文字82/120"),{"used":82,"limit":120})
        for text in ["已扫码确认","已修改正文文字121/120"]:
            with self.assertRaises(ValueError): validate_quota(text)

    def test_public_body_overrides_stale_error_but_review_is_not_complete(self):
        self.assertEqual(verification_state(dict(record(),can_modify=0),"新 文","新文"),"public_complete")
        self.assertEqual(verification_state(dict(record(),can_modify=0),"旧文","新文"),"review_pending")
        self.assertEqual(verification_state(record(),"旧文","新文"),"public_not_updated")

    def test_draft_reordering_cannot_change_the_selected_id(self):
        a={"id":"10","title":"同题","kind":"article","items":1}
        b={"id":"20","title":"同题","kind":"article","items":1}
        for cards in [[a,b],[b,a]]:
            self.assertEqual(select_draft(cards,"同题",{"20"})["id"],"20")
        with self.assertRaises(ValueError): select_draft([a,b],"同题")
        with self.assertRaises(ValueError): select_draft([dict(a,kind="picture")],"同题")
        with self.assertRaises(ValueError): select_draft([dict(a,items=2)],"同题")


class BackupChecks(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name)
        self.r=record(format=8);self.r["media_urls"]=["https://example.com/1","https://example.com/2","https://example.com/3"]
        self.data={"id":101,"kind":"picture","url":self.r["url"],
                   "body":self.write("body.txt",b"body"),"html":self.write("body.html",b"<p>body</p>"),"media":[]}
        for i,url in enumerate(self.r["media_urls"]):
            self.data["media"].append({**self.write(f"{i}.img",str(i).encode()),"source_url":url})
        self.save()

    def tearDown(self): self.temp.cleanup()

    def write(self,name,data):
        (self.folder/name).write_bytes(data)
        return {"file":name,"sha256":hashlib.sha256(data).hexdigest()}

    def save(self): (self.folder/"backup.json").write_text(json.dumps(self.data))

    def test_all_three_carousel_images_are_required_in_order(self):
        validate_backup(self.r,self.folder)
        self.data["media"]=self.data["media"][:1];self.save()
        with self.assertRaisesRegex(ValueError,"轮播未完整"): validate_backup(self.r,self.folder)

    def test_changed_or_missing_file_stops(self):
        (self.folder/"1.img").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"发生变化"): validate_backup(self.r,self.folder)
        (self.folder/"1.img").unlink()
        with self.assertRaisesRegex(ValueError,"缺失"): validate_backup(self.r,self.folder)

    def test_article_html_cannot_have_unbacked_images(self):
        self.r["format"]=0;self.data["kind"]="article";self.data["media"]=[]
        self.data["html"]=self.write("body.html",b'<p><img data-src="https://example.com/1"></p>');self.save()
        with self.assertRaisesRegex(ValueError,"正文图片未完整"): validate_backup(self.r,self.folder)


class EditorChecks(unittest.IsolatedAsyncioTestCase):
    async def test_delayed_confirmation_and_hidden_history_are_not_mistaken_for_failure(self):
        from playwright.async_api import async_playwright
        from scripts.wechat_published import apply_change
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(channel="chrome",headless=True)
            try:
                page=await browser.new_page()
                await page.set_content('''<div id="body"><span class="character">旧说法</span></div>
                <div id="menu" hidden><button class="weui-desktop-popover-menu__item">修改</button></div>
                <div id="edit" hidden><input class="frm_input"><button class="weui-desktop-btn_primary">确定</button></div>
                <div id="history" hidden></div><script>
                document.querySelector('.character').onmouseup=()=>{window.selected=getSelection().toString();document.querySelector('#menu').hidden=false;};
                document.querySelector('#menu button').onclick=()=>{document.querySelector('#menu').hidden=true;document.querySelector('#edit').hidden=false;};
                document.querySelector('#edit button').onclick=()=>setTimeout(()=>{
                    const input=document.querySelector('input'),body=document.querySelector('#body .character');body.textContent=body.textContent.replace(window.selected,input.value);
                    document.querySelector('#history').innerHTML='<span class="character">旧说法</span>';
                    document.querySelector('#edit').hidden=true;
                },150);
                </script>''')
                await apply_change(page,replacement_core("旧说法","新说法"))
                self.assertEqual(await page.locator('#body').inner_text(),"新说法")
                self.assertIn("旧说法",await page.locator('#history').text_content())
                self.assertFalse(await page.locator('input').is_visible())
            finally: await browser.close()


if __name__ == "__main__": unittest.main()
