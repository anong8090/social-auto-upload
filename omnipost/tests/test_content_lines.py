# -*- coding: utf-8 -*-
"""内容线配置：三条内容线口径、路径按线隔离、额外禁用词进入合规闸门。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

OMNIPOST_DIR = Path(__file__).resolve().parents[1]
if str(OMNIPOST_DIR) not in sys.path:
    sys.path.insert(0, str(OMNIPOST_DIR))

from myUtils import content_lines  # noqa: E402
from scripts import compliance_check as cc  # noqa: E402


def setup_function():
    content_lines._load.cache_clear()


def teardown_function():
    content_lines._load.cache_clear()


def test_default_line_is_general_publish():
    assert content_lines.default_line_id() == "general"
    assert content_lines.get_content_line()["id"] == "general"
    assert content_lines.get_content_line()["label"].startswith("通用宣发")
    assert content_lines.resolve_line_id("lanxu") == "general"
    assert content_lines.pick_random_line("general", seed=7) == "general"


def test_products_are_grouped_as_material_markers_not_content_lines():
    assert content_lines.general_line_id() == "general"
    assert set(content_lines._load()["lines"]) == {"general", "personal", "video"}
    assert content_lines.resolve_line_id("short-video") == "video"
    assert content_lines.line_group("video") == "video"
    assert content_lines.should_declare_ai("video") is True
    vcfg = content_lines.daily_reconcile_config("video")
    assert vcfg["daily_target"] == 1
    assert vcfg["platforms"] == [2, 3, 4, 6]
    assert vcfg["title_limits"] == {"2": 30, "3": 30, "4": 30, "6": 80}
    assert "瑞信" in content_lines.forbidden_brand_terms("video")
    assert content_lines.require_path("video", "material_root").name == "河狸云_短视频物料包"
    assert set(content_lines.product_markers()) >= {"yishu", "zhishu"}
    assert content_lines.get_content_line("yishu")["group"] == "product"
    assert content_lines.get_content_line("zhishu")["group"] == "product"
    assert content_lines.get_content_line("yishu")["visual_theme"] == "mainline"
    assert content_lines.get_content_line("zhishu")["visual_theme"] == "mainline"
    assert content_lines.require_path("personal", "ip_material_root").name == "AI能力分享内容线"


def test_render_accepts_general_and_product_markers(monkeypatch):
    workshop = content_lines.PROJECT_ROOT / "河狸云_通用宣发物料包" / "配图工坊"
    monkeypatch.syspath_prepend(str(workshop))
    import render

    for line in ("mainline", "general", "lanxu", "yishu", "zhishu"):
        resolved_id, theme = render._render_line({"line": line})
        assert theme == "mainline", f"{line} -> {theme}"
        if line in ("mainline", "general", "lanxu"):
            assert resolved_id == "general"
        else:
            assert resolved_id == line


def test_lanxu_paths_unchanged():
    assert content_lines.require_path("general", "material_root") == (
        content_lines.PROJECT_ROOT / "河狸云_通用宣发物料包"
    )
    assert content_lines.require_path("general", "logo").name == "official_logo_transparent.png"
    assert content_lines.require_path("general", "shots").name == "产品真实界面截图"


def test_personal_forbids_mainline_brand_terms():
    terms = content_lines.forbidden_brand_terms("personal")
    assert "蓝枢" in terms


def test_unknown_line_raises():
    with pytest.raises(content_lines.ContentLineConfigError):
        content_lines.get_content_line("not-a-line")


def test_extra_banned_terms_reach_compliance(monkeypatch, tmp_path):
    data = json.loads(content_lines.CONFIG_PATH.read_text(encoding="utf-8"))
    data["lines"]["general"]["extra_banned_terms"] = ["自定义违规词"]
    config = tmp_path / "content_lines.json"
    config.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(content_lines, "CONFIG_PATH", config)
    content_lines._load.cache_clear()

    result = cc.compliance_check(
        "测试标题", "正文包含自定义违规词，应被拦截。", 15,
        has_cover=True, inline_count=2, content_line="general",
    )
    assert any("自定义违规词" in problem for problem in result["problems"])


def test_broken_config_fails_closed(monkeypatch, tmp_path):
    config = tmp_path / "content_lines.json"
    config.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(content_lines, "CONFIG_PATH", config)
    content_lines._load.cache_clear()

    result = cc.compliance_check(
        "测试标题", "正文。", 15,
        has_cover=True, inline_count=2, content_line="general",
    )
    assert result["passed"] is False
    assert any("内容线配置不可信" in problem for problem in result["problems"])


@pytest.mark.parametrize("line", ["personal", "second-brand"])
def test_episode_rejects_other_lines_before_loading_materials(line, tmp_path):
    import subprocess

    result = subprocess.run(
        [sys.executable, str(OMNIPOST_DIR / "scripts/publish_episode.py"),
         "--episode", "38", "--content-line", line, "--base", str(tmp_path),
         "--platforms", "9", "--check-only"],
        capture_output=True, text=True,
    )
    assert result.returncode == 2
    assert ("内容线" in result.stderr or "个人 IP 请使用" in result.stderr)


def test_personal_prechecks_apply_line_terms(monkeypatch, tmp_path):
    from scripts import publish_ai_share as short, publish_ai_share_longform as long
    from scripts import check_argument_overlap

    monkeypatch.setitem(content_lines._load()["lines"]["personal"],
                        "extra_banned_terms", ["示例禁词"])
    monkeypatch.setattr(check_argument_overlap, "analyze_all", lambda: [])
    day = tmp_path / "AI能力分享内容线" / "2026-01-01"
    day.mkdir(parents=True)
    (day / "内容.md").write_text("# 示例禁词\n" + "现场需要核对原始凭证。" * 22, encoding="utf-8")
    (day / "图.png").write_bytes(b"test")
    with pytest.raises(ValueError, match="零容忍词：示例禁词"):
        short.precheck(day, [12])
    assert any("示例禁词" in e for e in long.check_content(day, 1, [12])["errors"])


def test_wechat_formatted_body_obeys_personal_terms(monkeypatch, tmp_path):
    from scripts import publish_ai_share_longform as long, check_argument_overlap

    monkeypatch.setattr(check_argument_overlap, "analyze_all", lambda: [])
    monkeypatch.setitem(content_lines._load()["lines"]["personal"],
                        "extra_banned_terms", ["示例禁词"])
    (tmp_path / "内容.md").write_text("# 标题\n正文", encoding="utf-8")
    (tmp_path / "正文排版.html").write_text("<p>示例<b>禁词</b></p>", encoding="utf-8")
    errors = long.check_content(tmp_path, 1, [12])["errors"]
    assert any("示例禁词" in e for e in errors)


def test_shared_theme_uses_selected_brand(monkeypatch, tmp_path):
    from PIL import Image

    workshop = content_lines.PROJECT_ROOT / "河狸云_通用宣发物料包" / "配图工坊"
    monkeypatch.syspath_prepend(str(workshop))
    import render

    lines = content_lines._load()["lines"]
    for brand, color in [("alpha", "red"), ("beta", "blue")]:
        assets = tmp_path / brand
        assets.mkdir()
        for name in ["logo.png", "shot.png"]:
            Image.new("RGB", (72, 72), color).save(assets / name)
        monkeypatch.setitem(lines, brand, {
            "visual_theme": "mainline", "logo": str(assets / "logo.png"),
            "shots": str(assets), "forbidden_brand_terms": [brand + "内部"],
        })
        spec = json.loads((workshop / "样例-主线.json").read_text(encoding="utf-8"))
        spec.update(line=brand, out=brand)
        spec["images"][0]["shot"] = "shot.png"
        path, = render.render_spec_dict(spec, tmp_path)
        with Image.open(path) as image:
            expected = Image.new("RGB", (1, 1), color).getpixel((0, 0))
            assert image.getpixel((120, 60))[:3] == expected
            assert image.getpixel((1400, 500))[:3] == expected
        spec["images"][0]["title"] = brand + "内部"
        with pytest.raises(SystemExit, match="命中禁用词"):
            render.render_spec_dict(spec, tmp_path, check_only=True)


def test_normalize_line_maps_alias_and_empty_without_raising():
    assert content_lines.normalize_line(None) == "general"
    assert content_lines.normalize_line("  ") == "general"
    assert content_lines.normalize_line("lanxu") == "general"
    assert content_lines.normalize_line("zhishu") == "zhishu"
    assert content_lines.normalize_line("retired_line") == "retired_line"


def test_publish_history_schema_backfills_legacy_content_line(tmp_path):
    import sqlite3
    from myUtils import publish_record as pr

    db = tmp_path / "legacy.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE publish_history (id INTEGER PRIMARY KEY, episode TEXT, "
            "platform_type INTEGER, status TEXT, content_line TEXT)"
        )
        conn.executemany(
            "INSERT INTO publish_history (episode, platform_type, status, content_line) VALUES (?,?,?,?)",
            [("20", 5, "published", "lanxu"), ("21", 5, "published", None), ("22", 5, "published", "zhishu")],
        )
    assert pr.find_published_record(db, "20", 5, content_line="lanxu") is None  # 回填前旧值不可见
    changes = pr.ensure_publish_history_schema(db)
    assert any("CONTENT_LINE backfill 2" in c for c in changes)
    assert pr.find_published_record(db, "20", 5, content_line="lanxu")["episode"] == "20"
    assert pr.find_published_record(db, "21", 5)["episode"] == "21"
    assert pr.find_published_record(db, "22", 5, content_line="zhishu")["episode"] == "22"
    assert pr.find_published_record(db, "22", 5) is None  # 产品标记线与通用线仍隔离
    assert not any("CONTENT_LINE" in c for c in pr.ensure_publish_history_schema(db))  # 幂等


def test_should_declare_ai_follows_declarative_line_config(monkeypatch, tmp_path):
    assert content_lines.should_declare_ai() is True
    assert content_lines.should_declare_ai("general") is True
    assert content_lines.should_declare_ai("lanxu") is True
    assert content_lines.should_declare_ai("yishu") is True
    assert content_lines.should_declare_ai("zhishu") is True
    assert content_lines.should_declare_ai("personal") is False

    data = json.loads(content_lines.CONFIG_PATH.read_text(encoding="utf-8"))
    data["lines"]["personal"]["ai_declare"] = "false"  # 字符串伪布尔必须硬拦，禁止按 truthy 误开
    bad_cfg = tmp_path / "content_lines.json"
    bad_cfg.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(content_lines, "CONFIG_PATH", bad_cfg)
    content_lines._load.cache_clear()
    with pytest.raises(content_lines.ContentLineConfigError, match="ai_declare"):
        content_lines.should_declare_ai("personal")


def test_personal_ip_scripts_and_bridge_pass_ai_declare_from_config(monkeypatch, tmp_path):
    from myUtils import postVideo
    from scripts import check_argument_overlap
    from scripts import publish_ai_share as short
    from scripts import publish_ai_share_longform as longform
    from scripts import xhs_fill_bridge as bridge

    monkeypatch.setattr(check_argument_overlap, "analyze_all", lambda: [])
    logs_root = tmp_path / "workspace"
    (logs_root / "logs").mkdir(parents=True)
    monkeypatch.setattr(short, "PROJECT_DIR", logs_root)
    monkeypatch.setattr(longform, "PROJECT_DIR", logs_root)

    ip_root = tmp_path / "AI能力分享内容线"
    day_dir = ip_root / "2026-12-25"
    day_dir.mkdir(parents=True)
    (day_dir / "内容.md").write_text(
        "# 规则比口头叮嘱更可靠\n" + "现场核对原始凭证与边界条件，出现异常直接标红停机。" * 10,
        encoding="utf-8",
    )
    (day_dir / "01.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    monkeypatch.setattr(short, "MATERIAL_ROOT", ip_root)

    long_dir = ip_root / "长文-测试不勾AI声明"
    long_dir.mkdir(parents=True)
    long_body = "把人工口头经验沉淀为单源校验脚本，每次提交后自动执行只读独立复核。" * 20
    (long_dir / "内容.md").write_text(f"# 长文测试标题\n\n{long_body}", encoding="utf-8")
    (long_dir / "正文排版.html").write_text(f"<section><p>{long_body}</p></section>", encoding="utf-8")
    (long_dir / "配图位置.json").write_text(json.dumps(["把人工口头经验沉淀为单源校验脚本"]), encoding="utf-8")
    (long_dir / "00_封面_2.35x1_测试.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (long_dir / "01_16x9_测试.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    # 1) 桥接 /payload 须由 content_lines 推导 ai_declare（外部无 mock）
    client = bridge.app.test_client()
    resp_false = client.get("/payload?date=2026-12-25&kind=daily")
    assert resp_false.status_code == 200, resp_false.get_data(as_text=True)
    assert resp_false.get_json()["ai_declare"] is False
    assert resp_false.get_json()["xhs_original_declare"] is True
    assert resp_false.get_json()["xhs_allow_copy"] is False

    # 2) 仅在外部浏览器上传/回读边界装替身，验证短稿与长文主流程真实透传
    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(short, "_account_files", lambda ptype: ["dummy_cookie.json"])
    monkeypatch.setattr(short, "_readback_drafts", lambda *a, **kw: True)
    monkeypatch.setattr(
        postVideo,
        "post_note_xhs",
        lambda **kw: calls.append(("xhs", kw)),
    )
    monkeypatch.setattr(
        postVideo,
        "post_article_wechat_mp",
        lambda **kw: calls.append(("wechat", kw)),
    )

    assert short.main(["--dir", str(day_dir), "--platforms", "1,12"]) == 0
    assert ("xhs", False) in [(name, kw.get("ai_generated")) for name, kw in calls]
    assert ("xhs", True, False) in [
        (name, kw.get("original_declare"), kw.get("allow_copy")) for name, kw in calls
    ]
    assert ("wechat", False) in [(name, kw.get("ai_declare")) for name, kw in calls]

    calls.clear()
    monkeypatch.setattr(
        sys,
        "argv",
        ["publish_ai_share_longform.py", "--dir", str(long_dir), "--patch-existing"],
    )
    assert longform.main() == 0
    assert [(name, kw.get("ai_declare")) for name, kw in calls] == [("wechat", False)]

    # 3) 反向变异校验：切换配置 personal.ai_declare=True 及小红书开关时，桥接与主入口必须随之变化（证明非写死）
    monkeypatch.setitem(content_lines._load()["lines"]["personal"], "ai_declare", True)
    monkeypatch.setitem(content_lines._load()["lines"]["personal"], "xhs_original_declare", False)
    monkeypatch.setitem(content_lines._load()["lines"]["personal"], "xhs_allow_copy", True)
    resp_true = client.get("/payload?date=2026-12-25&kind=daily")
    assert resp_true.status_code == 200
    assert resp_true.get_json()["ai_declare"] is True
    assert resp_true.get_json()["xhs_original_declare"] is False
    assert resp_true.get_json()["xhs_allow_copy"] is True

    calls.clear()
    assert short.main(["--dir", str(day_dir), "--platforms", "1,12"]) == 0
    assert ("xhs", True) in [(name, kw.get("ai_generated")) for name, kw in calls]
    assert ("xhs", False, True) in [
        (name, kw.get("original_declare"), kw.get("allow_copy")) for name, kw in calls
    ]
    assert ("wechat", True) in [(name, kw.get("ai_declare")) for name, kw in calls]

    calls.clear()
    assert longform.main() == 0
    assert [(name, kw.get("ai_declare")) for name, kw in calls] == [("wechat", True)]

    patch_src = (OMNIPOST_DIR / "scripts/patch_ai_share_draft.py").read_text(encoding="utf-8")
    assert 'ai_declare=content_lines.should_declare_ai("personal")' in patch_src


def test_personal_ip_js_fillers_gate_ai_declaration_on_payload():
    import shutil
    import subprocess

    fill_py = (OMNIPOST_DIR / "scripts/fill_daily_browser.py").read_text(encoding="utf-8")
    ext_xhs = OMNIPOST_DIR / "chrome_extension_xhs/content.js"
    ext_tt = OMNIPOST_DIR / "chrome_extension_xhs/content-toutiao.js"

    assert "payload.ai_declare === true" in fill_py
    assert "payload.ai_declare === true" in ext_xhs.read_text(encoding="utf-8")
    assert "payload.ai_declare === true" in ext_tt.read_text(encoding="utf-8")
    assert "payload.xhs_original_declare" in fill_py
    assert "payload.xhs_allow_copy" in fill_py
    assert "payload.xhs_original_declare" in ext_xhs.read_text(encoding="utf-8")
    assert "payload.xhs_allow_copy" in ext_xhs.read_text(encoding="utf-8")

    node = shutil.which("node") or next(
        (p for p in ("/opt/homebrew/bin/node", "/usr/local/bin/node") if Path(p).is_file()),
        None,
    )
    if node:
        for js_file in (ext_xhs, ext_tt):
            chk = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True)
            assert chk.returncode == 0, chk.stderr


def test_wechat_mp_uploader_clears_existing_ai_claim_when_ai_declare_false(tmp_path):
    import asyncio
    from uploader.wechat_mp_uploader.main import WechatMpPost

    cookie = tmp_path / "cookie.json"
    cookie.write_text("{}", encoding="utf-8")
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n")

    app = WechatMpPost(
        title="测试取消存量草稿AI声明",
        body="<p>正文</p>",
        tags=[],
        publish_date=0,
        account_file=str(cookie),
        cover_path=str(cover),
        file_list=[str(cover)],
        is_draft=True,
        ai_declare=False,
    )
    assert app.ai_declare is False

    class _FakeLoc:
        def __init__(self, state, role="generic"):
            self._state = state
            self._role = role
            self.first = self

        async def count(self):
            return 1

        async def is_visible(self):
            return True

        async def is_enabled(self):
            return True

        async def is_checked(self):
            return True

        async def inner_text(self):
            return self._state["text"]

        async def click(self, timeout=None):
            self._state["clicks"].append(self._role)
            if (
                self._state.get("allow_clear", True)
                and self._role == "confirm"
                and "no_claim" in self._state["clicks"]
            ):
                self._state["text"] = "创作来源\n无需声明"

        def locator(self, sel):
            if "确认" in sel:
                return _FakeLoc(self._state, "confirm")
            return _FakeLoc(self._state, sel)

        def filter(self, has_text=""):
            return _FakeLoc(self._state, f"dialog:{has_text}")

        def get_by_text(self, txt, exact=False):
            return _FakeLoc(self._state, "no_claim" if txt == "无需声明" else txt)

    class _FakePage:
        def __init__(self, initial_text, allow_clear=True):
            self.state = {"text": initial_text, "clicks": [], "allow_clear": allow_clear}

        def locator(self, sel):
            return _FakeLoc(self.state, sel)

        async def wait_for_timeout(self, ms):
            return None

    # 1) 新建草稿默认「未添加」：直接跳过，零点击
    fresh_page = _FakePage("创作来源\n未添加")
    asyncio.run(app._clear_ai_declaration(fresh_page))
    assert fresh_page.state["clicks"] == []

    # 2) 存量草稿原本为「含AI生成内容」：自动切为「无需声明」
    declared_page = _FakePage("创作来源\n含AI生成内容")
    asyncio.run(app._clear_ai_declaration(declared_page))
    assert "AI生成" not in declared_page.state["text"]
    assert "no_claim" in declared_page.state["clicks"]

    # 3) 若弹窗交互后仍残留「含AI生成内容」，必须显式抛错，禁止静默放行
    with pytest.raises(RuntimeError, match="仍残留 AI 声明"):
        asyncio.run(app._clear_ai_declaration(_FakePage("创作来源\n含AI生成内容", allow_clear=False)))


