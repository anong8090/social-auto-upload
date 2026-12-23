"""在真实 DOM 中复现正文图片继承标题容器的问题，无需公众号登录。"""
import ast
import unittest
from pathlib import Path

SOURCE = Path(__file__).parents[1] / "uploader/wechat_mp_uploader/main.py"


def evaluate_script(marker):
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "evaluate" and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
                and marker in node.args[0].value):
            return node.args[0].value
    raise AssertionError(f"未找到浏览器检查：{marker}")


class WechatInlineLayoutTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from playwright.async_api import async_playwright
        self.pw = await async_playwright().start()
        self.browser = await self.pw.chromium.launch(channel="chrome", headless=True)
        self.page = await self.browser.new_page()

    async def asyncTearDown(self):
        await self.browser.close()
        await self.pw.stop()

    async def test_upload_position_is_a_separate_paragraph_before_next_heading(self):
        await self.page.set_content('''<article contenteditable="true">
            <section style="background:blue"><h2>上一个标题</h2></section>
            <p>正文<strong>独有锚点</strong>，保留这段文字。</p>
            <section style="background:blue"><h2>下一个标题</h2></section>
            </article>''')
        editor = self.page.locator("article")
        self.assertTrue(await editor.evaluate(evaluate_script("const target = blocks.find"), "独有锚点"))
        await self.page.keyboard.press("Enter")
        await self.page.evaluate('''() => document.execCommand('insertHTML', false,
            '<img src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==">')''')
        self.assertEqual(await editor.locator("section img,h2 img").count(), 0)
        self.assertEqual(await editor.locator("p").first.inner_text(), "正文独有锚点，保留这段文字。")
        self.assertEqual(await editor.evaluate('''el => {
            const block = el.querySelector('img').closest('p');
            return block.nextElementSibling.innerText;
        }'''), "下一个标题")

    async def test_missing_anchor_does_not_change_body(self):
        await self.page.set_content('<article contenteditable="true"><h2>只在标题中</h2><p>正文</p></article>')
        editor = self.page.locator("article")
        before = await editor.inner_html()
        self.assertFalse(await editor.evaluate(evaluate_script("const target = blocks.find"), "只在标题中"))
        self.assertEqual(await editor.inner_html(), before)

    async def test_heading_container_is_rejected_but_article_wrapper_is_allowed(self):
        script = evaluate_script("headings.map")
        for body in ("<h2>标题<img src='x'></h2>",
                     "<section><h2>标题</h2><section><img src='x'></section></section>"):
            await self.page.set_content(f"<article>{body}</article>")
            self.assertTrue(await self.page.locator("article").evaluate(script))
        await self.page.set_content('''<article><section><h2>标题</h2><p>正文</p>
            <section><img src="x"></section><h2>下一节</h2></section></article>''')
        self.assertFalse(await self.page.locator("article").evaluate(script))


if __name__ == "__main__":
    unittest.main()
