# -*- coding: utf-8 -*-
"""内容线配置：默认线行为不变、路径按线隔离、额外禁用词进入合规闸门。"""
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


def test_default_line_is_lanxu():
    assert content_lines.default_line_id() == "lanxu"
    assert content_lines.get_content_line()["id"] == "lanxu"


def test_lanxu_paths_unchanged():
    assert content_lines.require_path("lanxu", "material_root") == (
        content_lines.PROJECT_ROOT / "河狸云蓝枢_自媒体物料包"
    )
    assert content_lines.require_path("lanxu", "logo").name == "official_logo_transparent.png"
    assert content_lines.require_path("lanxu", "shots").name == "产品真实界面截图"


def test_personal_forbids_mainline_brand_terms():
    terms = content_lines.forbidden_brand_terms("personal")
    assert "蓝枢" in terms
    assert content_lines.forbidden_brand_terms_for_theme("personal") == terms


def test_unknown_line_raises():
    with pytest.raises(content_lines.ContentLineConfigError):
        content_lines.get_content_line("not-a-line")


def test_extra_banned_terms_reach_compliance(monkeypatch, tmp_path):
    data = json.loads(content_lines.CONFIG_PATH.read_text(encoding="utf-8"))
    data["lines"]["lanxu"]["extra_banned_terms"] = ["自定义违规词"]
    config = tmp_path / "content_lines.json"
    config.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(content_lines, "CONFIG_PATH", config)
    content_lines._load.cache_clear()

    result = cc.compliance_check(
        "测试标题", "正文包含自定义违规词，应被拦截。", 15,
        has_cover=True, inline_count=2, content_line="lanxu",
    )
    assert any("自定义违规词" in problem for problem in result["problems"])


def test_broken_config_fails_closed(monkeypatch, tmp_path):
    config = tmp_path / "content_lines.json"
    config.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(content_lines, "CONFIG_PATH", config)
    content_lines._load.cache_clear()

    result = cc.compliance_check(
        "测试标题", "正文。", 15,
        has_cover=True, inline_count=2, content_line="lanxu",
    )
    assert result["passed"] is False
    assert any("内容线配置不可信" in problem for problem in result["problems"])
