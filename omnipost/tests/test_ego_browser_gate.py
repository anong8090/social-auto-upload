# -*- coding: utf-8 -*-
"""统一入口浏览器门禁回归：默认 ego 后端不启动 Playwright。

2026-12-23 用户要求「浏览器只用 ego」；publish_episode.py 默认只生成待发内容包，
显式 --browser-backend legacy-playwright 才允许走旧上传器。
"""
import sys
import unittest
from pathlib import Path

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(OMNIPOST_DIR))
sys.path.insert(0, str(OMNIPOST_DIR / "scripts"))

from scripts import publish_episode as pe  # noqa: E402


class TestEgoBrowserGate(unittest.TestCase):
    def test_default_backend_is_ego(self):
        import argparse
        parser = argparse.ArgumentParser()
        # 只检查默认参数定义，不触发完整 main()
        source = (Path(pe.__file__)).read_text(encoding="utf-8")
        self.assertIn('choices=("ego", "legacy-playwright"), default="ego"', source)

    def test_ego_branch_precedes_dispatch(self):
        source = Path(pe.__file__).read_text(encoding="utf-8")
        gate = "if ptype in MANUAL_PACKAGE_PLATFORMS or args.browser_backend == \"ego\":"
        dispatch = "direct_url = str(\n                _dispatch("
        self.assertIn(gate, source)
        self.assertLess(source.index(gate), source.index(dispatch))

    def test_module_import_has_no_playwright(self):
        self.assertNotIn("playwright", sys.modules)
        self.assertNotIn("playwright.async_api", sys.modules)

    def test_verify_cookie_blocked_on_ego(self):
        source = Path(pe.__file__).read_text(encoding="utf-8")
        self.assertIn("--verify-cookie 需要浏览器校验，ego 后端不支持", source)


if __name__ == "__main__":
    unittest.main()
