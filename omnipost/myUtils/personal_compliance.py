# -*- coding: utf-8 -*-
"""个人 IP 四端（每日短稿、公众号长文、X 说明文字、X Thread）统一文本合规检查。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from myUtils import content_lines, preflight

DEFAULT_PUBLIC_LEVEL_RULES_PATH = (
    Path(__file__).resolve().parent.parent / "scripts" / "public_level_rules.json"
)
_DEFAULT_PUBLIC_LEVEL_RULES: Dict[str, List[str]] = {
    "hard_block": ["首创", "独创", "原创概念", "原创理论", "全网首个", "行业首个", "独家方法论"],
    "warn": ["原创", "置信度阈值", "评测集", "规则清单原文", "定级结果", "否定性决策", "真实样本", "项目台账", "内部数据"],
}


def load_public_level_rules(path: Path = DEFAULT_PUBLIC_LEVEL_RULES_PATH) -> Dict[str, List[str]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {k: list(v) for k, v in _DEFAULT_PUBLIC_LEVEL_RULES.items()}
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"公开分级词表不可读或格式错误：{path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"公开分级词表必须是 JSON 对象：{path}")
    out: Dict[str, List[str]] = {}
    for key in ("hard_block", "warn"):
        vals = raw.get(key, [])
        if not isinstance(vals, list) or any(not isinstance(item, str) or not item.strip() for item in vals):
            raise ValueError(f"公开分级词表字段 {key} 必须是非空字符串数组：{path}")
        out[key] = [item.strip() for item in vals]
    return out


def check_public_level(
    text: str,
    *,
    rules_path: Path = DEFAULT_PUBLIC_LEVEL_RULES_PATH,
) -> tuple[List[str], List[str]]:
    rules = load_public_level_rules(rules_path)
    problems: List[str] = []
    warnings: List[str] = []
    for word in rules["hard_block"]:
        if word in text:
            problems.append(f"公开分级硬拦：出现「{word}」，不得对外宣称首创或原创概念")
    for word in rules["warn"]:
        if word in text:
            warnings.append(f"公开分级提醒：出现「{word}」，确认不属于不公开内容")
    return problems, warnings


def check_personal_text_compliance(
    text: str,
    *,
    strict_brand_desensitize: bool = False,
    rules_path: Path = DEFAULT_PUBLIC_LEVEL_RULES_PATH,
    banned_words: Optional[Iterable[str]] = None,
    rule_load_error: Optional[str] = None,
) -> tuple[List[str], List[str]]:
    """个人 IP 四端唯一文本合规真源（品牌脱敏 + 零容忍词 + 绝对化『第一』 + 公开分级）。"""
    problems: List[str] = []
    warnings: List[str] = []
    if rule_load_error:
        return [rule_load_error], ["合规规则装载失败，禁止放行"]

    brand_terms = list(content_lines.forbidden_brand_terms("personal"))
    extra_banned = content_lines.extra_banned_terms("personal")

    for word in brand_terms:
        if word in text:
            problems.append(f"个人 IP 内容线禁止出现品牌排除词「{word}」")
    if "河狸云" in text and "河狸云" not in brand_terms:
        if strict_brand_desensitize:
            problems.append("X 平台个人 IP 须完全品牌脱敏，禁止出现「河狸云」")
        else:
            warnings.append("出现「河狸云」；确认只放平台简介/账号资料或约定合集")

    base_banned = tuple(banned_words) if banned_words is not None else preflight.STATIC_BANNED_WORDS
    for word in dict.fromkeys((*base_banned, *extra_banned)):
        if word in text:
            problems.append(f"命中零容忍词：{word}")
    for hit in preflight.absolute_first_hits(text):
        problems.append(f"绝对化宣传用语：{hit}")

    pub_problems, pub_warnings = check_public_level(text, rules_path=rules_path)
    problems.extend(pub_problems)
    warnings.extend(pub_warnings)
    return problems, warnings
