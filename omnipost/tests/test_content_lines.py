# -*- coding: utf-8 -*-
"""内容线配置：两条内容线口径、路径按线隔离、额外禁用词进入合规闸门。"""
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


def test_default_line_is_general_publish():
    assert content_lines.default_line_id() == "general"
    assert content_lines.get_content_line()["id"] == "general"
    assert content_lines.get_content_line()["label"].startswith("通用宣发")
    assert content_lines.resolve_line_id("lanxu") == "general"
    assert content_lines.pick_random_line("general", seed=7) == "general"


def test_products_are_grouped_as_material_markers_not_content_lines():
    assert content_lines.general_line_id() == "general"
    assert set(content_lines._load()["lines"]) == {"general", "personal"}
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
