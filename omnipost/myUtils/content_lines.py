# -*- coding: utf-8 -*-
"""内容线配置：品牌资产、视觉主题与额外禁用词按内容线隔离。

平台通用能力（上传器、合规机制、台账）不在这里；这里只放内容线之间的差异。
配置文件：``omnipost/myUtils/content_lines.json``，路径字段相对项目根目录。

约束：
- 配置缺失或非法时抛 ``ContentLineConfigError``，调用方应拦截发布，不静默降级；
- ``lanxu`` 是默认内容线，保持原有行为；新增内容线只加配置，不改平台代码。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = Path(__file__).with_name("content_lines.json")


class ContentLineConfigError(RuntimeError):
    """内容线配置缺失或非法。"""


@lru_cache(maxsize=1)
def _load() -> Dict[str, Any]:
    if not CONFIG_PATH.exists():
        raise ContentLineConfigError(f"内容线配置缺失: {CONFIG_PATH}")
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContentLineConfigError(
            f"内容线配置不可读或 JSON 非法: {CONFIG_PATH}: {exc}"
        ) from exc
    lines = data.get("lines")
    if not isinstance(lines, dict) or not lines:
        raise ContentLineConfigError(f"内容线配置缺少 lines: {CONFIG_PATH}")
    default = data.get("default")
    if default not in lines:
        raise ContentLineConfigError(f"默认内容线 {default!r} 不在 lines 中: {CONFIG_PATH}")
    return data


def default_line_id() -> str:
    return str(_load()["default"])


def get_content_line(line_id: Optional[str] = None) -> Dict[str, Any]:
    """按 id 取内容线配置；不传则取默认线。"""
    data = _load()
    resolved = line_id or data["default"]
    line = data["lines"].get(resolved)
    if line is None:
        available = ", ".join(data["lines"])
        raise ContentLineConfigError(f"未知内容线 {resolved!r}；可用: {available}")
    merged = dict(line)
    merged["id"] = resolved
    return merged


def resolve_path(line_id: Optional[str], field: str) -> Optional[Path]:
    """解析内容线里的路径字段；相对路径按项目根展开。未配置返回 None。"""
    value = get_content_line(line_id).get(field)
    if not value:
        return None
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def require_path(line_id: Optional[str], field: str) -> Path:
    path = resolve_path(line_id, field)
    if path is None:
        raise ContentLineConfigError(f"内容线 {line_id or default_line_id()} 未配置 {field}")
    return path


def extra_banned_terms(line_id: Optional[str] = None) -> Tuple[str, ...]:
    return tuple(get_content_line(line_id).get("extra_banned_terms") or ())


def forbidden_brand_terms(line_id: Optional[str] = None) -> Tuple[str, ...]:
    return tuple(get_content_line(line_id).get("forbidden_brand_terms") or ())


def forbidden_material_markers(line_id: Optional[str] = None) -> Tuple[str, ...]:
    return tuple(get_content_line(line_id).get("forbidden_material_markers") or ())


def lines_in_group(group: str) -> Tuple[str, ...]:
    """返回指定分组的内容线 ID（声明式配置推导，不硬编码名单）。"""
    data = _load()
    return tuple(k for k, v in data["lines"].items() if v.get("group") == group)


def pick_random_line(group: str = "general", seed: Optional[int] = None) -> str:
    """从分组内随机抽一条内容线（通用内容线选题/发布共用）。"""
    import random as _random

    candidates = lines_in_group(group)
    if not candidates:
        raise ContentLineConfigError(f"分组 {group!r} 没有配置任何内容线")
    rng = _random.Random(seed) if seed is not None else _random
    return rng.choice(list(candidates))
