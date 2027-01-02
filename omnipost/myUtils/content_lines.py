# -*- coding: utf-8 -*-
"""内容线配置：品牌资产、视觉主题与额外禁用词按内容线隔离。

平台通用能力（上传器、合规机制、台账）不在这里；这里只放内容线之间的差异。
配置文件：``omnipost/myUtils/content_lines.json``，路径字段相对项目根目录。

约束：
- 配置缺失或非法时抛 ``ContentLineConfigError``，调用方应拦截发布，不静默降级；
- ``lines`` 放三条内容线：通用宣发（默认键 ``general``，``lanxu`` 仅作兼容历史入库值的别名，不代表产品名）、
  个人 IP（``personal``）与视频线（``video``，短视频）；
- 意枢/知枢等已有产品素材目录归属放在 ``product_markers``（兼容旧 ``lines`` 嵌套结构），
  调用方仍可通过 ``get_content_line("yishu")`` / ``resolve_line_id("zhishu")`` 读取；
- 通用宣发面向河狸云官网全部产品模块及本地在研功能，选题范围不由此配置限定。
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


def product_markers() -> Dict[str, Dict[str, Any]]:
    """返回产品素材目录归属标记（兼容旧版把 product 放在 lines 里的写法）。"""
    data = _load()
    markers: Dict[str, Dict[str, Any]] = {}
    raw_markers = data.get("product_markers")
    if isinstance(raw_markers, dict):
        for key, cfg in raw_markers.items():
            if isinstance(cfg, dict):
                markers[str(key)] = dict(cfg)
    for key, cfg in data["lines"].items():
        if isinstance(cfg, dict) and (cfg.get("product") or cfg.get("group") == "product"):
            markers.setdefault(str(key), dict(cfg))
    return markers


def _all_entries() -> Dict[str, Dict[str, Any]]:
    data = _load()
    default_cfg = data["lines"][data["default"]]
    entries: Dict[str, Dict[str, Any]] = {k: dict(v) for k, v in data["lines"].items()}
    for key, cfg in product_markers().items():
        if key in entries:
            continue
        merged: Dict[str, Any] = {
            "material_root": default_cfg.get("material_root", ""),
            "brand_assets": "",
            "logo": "",
            "shots": "",
            "visual_theme": default_cfg.get("visual_theme", "mainline"),
            "extra_banned_terms": [],
            "forbidden_brand_terms": [],
            "forbidden_material_markers": [],
            "ai_declare": default_cfg.get("ai_declare", True),
            "group": "product",
            "product": True,
        }
        merged.update(cfg)
        entries[key] = merged
    return entries


def default_line_id() -> str:
    return str(_load()["default"])


def normalize_line(value: Optional[str]) -> str:
    """把入库/传参的内容线值归一成当前规范键（不抛错，供查询、写库、筛选共用）。

    空值回落默认线；命中某条目的 ``aliases``（如历史 ``lanxu``）则映射到其主键；
    未知值原样返回（历史库里可能存在已下线的值，不在这里静默改写）。
    """
    text = (value or "").strip()
    if not text:
        return default_line_id()
    for key, cfg in _all_entries().items():
        if text == key or text in (cfg.get("aliases") or ()):
            return key
    return text


def resolve_line_id(line_id: Optional[str] = None) -> str:
    """把对外口径或历史存储键解析成内容线/产品标记 ID；不传则取默认线（通用宣发）。

    ``general`` 是通用宣发内容线的对外别名，不再从产品列表随机抽线；
    意枢/知枢是产品素材归属标记，仅用于定位已有期数目录与历史记录兼容。
    """
    data = _load()
    resolved = line_id or data["default"]
    entries = _all_entries()
    for key, cfg in entries.items():
        if resolved == key or resolved in (cfg.get("aliases") or ()):
            return key
    available = ", ".join(entries)
    raise ContentLineConfigError(f"未知内容线 {resolved!r}；可用: {available}")


def get_content_line(line_id: Optional[str] = None) -> Dict[str, Any]:
    """按 id 取内容线或产品素材标记配置；不传则取默认线。"""
    resolved = resolve_line_id(line_id)
    merged = dict(_all_entries()[resolved])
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


def should_declare_ai(line_id: Optional[str] = None) -> bool:
    """返回该内容线是否勾选平台「含 AI 生成/合成内容」声明（仅接受布尔值，防字符串伪布尔）。"""
    cfg = get_content_line(line_id)
    value = cfg.get("ai_declare", True)
    if not isinstance(value, bool):
        raise ContentLineConfigError(
            f"内容线 {cfg['id']!r} 的 ai_declare 必须是布尔值，当前为 {value!r}"
        )
    return value


def should_declare_xhs_original(line_id: Optional[str] = None) -> bool:
    """返回小红书是否开启「原创声明」（仅接受布尔值，防字符串伪布尔）。"""
    cfg = get_content_line(line_id)
    value = cfg.get("xhs_original_declare", True)
    if not isinstance(value, bool):
        raise ContentLineConfigError(
            f"内容线 {cfg['id']!r} 的 xhs_original_declare 必须是布尔值，当前为 {value!r}"
        )
    return value


def should_allow_xhs_copy(line_id: Optional[str] = None) -> bool:
    """返回小红书是否开启「允许正文复制」（仅接受布尔值，默认关闭）。"""
    cfg = get_content_line(line_id)
    value = cfg.get("xhs_allow_copy", False)
    if not isinstance(value, bool):
        raise ContentLineConfigError(
            f"内容线 {cfg['id']!r} 的 xhs_allow_copy 必须是布尔值，当前为 {value!r}"
        )
    return value


def line_group(line_id: Optional[str] = None) -> str:
    """返回内容线或产品素材标记所属业务分组（general / product / personal / video）。

    未知历史值返回空字符串，由调用方显式处理，不静默归入某条线。
    """
    normalized = normalize_line(line_id)
    entry = _all_entries().get(normalized)
    if not entry:
        return ""
    return str(entry.get("group") or "")


def _require_non_neg_int(mapping: Dict[str, Any], field: str, line_id: str) -> int:
    val = mapping.get(field)
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ContentLineConfigError(
            f"内容线 {line_id!r} 的 daily_reconcile.{field} 必须是非负整数，当前为 {val!r}"
        )
    return val


def daily_reconcile_config(line_id: Optional[str] = None) -> Dict[str, Any]:
    """读取内容线声明式每日对账配置；缺失或格式非法直接抛 ContentLineConfigError。"""
    cfg = get_content_line(line_id)
    lid = str(cfg["id"])
    raw = cfg.get("daily_reconcile")
    if not isinstance(raw, dict) or not raw:
        raise ContentLineConfigError(f"内容线 {lid!r} 缺少有效的 daily_reconcile 配置")
    if not isinstance(raw.get("workdays_only"), bool):
        raise ContentLineConfigError(f"内容线 {lid!r} 的 daily_reconcile.workdays_only 必须是布尔值")

    group = str(cfg.get("group") or "")
    if group == "general":
        _require_non_neg_int(raw, "daily_random_platforms", lid)
        _require_non_neg_int(raw, "daily_tieba_bars", lid)
        _require_non_neg_int(raw, "tieba_platform", lid)
        cands = raw.get("candidate_platforms")
        if (
            not isinstance(cands, list)
            or not cands
            or any(isinstance(x, bool) or not isinstance(x, int) for x in cands)
        ):
            raise ContentLineConfigError(
                f"内容线 {lid!r} 的 daily_reconcile.candidate_platforms 必须是非空整数列表"
            )
    elif group == "personal":
        _require_non_neg_int(raw, "daily_target", lid)
        reg = raw.get("registry_path")
        if not isinstance(reg, str) or not reg.strip():
            raise ContentLineConfigError(
                f"内容线 {lid!r} 的 daily_reconcile.registry_path 必须是非空字符串"
            )
    elif group == "video":
        _require_non_neg_int(raw, "daily_target", lid)
        platforms = raw.get("platforms")
        if (
            not isinstance(platforms, list)
            or not platforms
            or any(isinstance(x, bool) or not isinstance(x, int) or x <= 0 for x in platforms)
        ):
            raise ContentLineConfigError(
                f"内容线 {lid!r} 的 daily_reconcile.platforms 必须是非空正整数列表"
            )
        limits = raw.get("title_limits")
        if not isinstance(limits, dict) or not limits:
            raise ContentLineConfigError(
                f"内容线 {lid!r} 的 daily_reconcile.title_limits 必须是非空对象"
            )
        for key, limit in limits.items():
            if not str(key).isdigit() or isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
                raise ContentLineConfigError(
                    f"内容线 {lid!r} 的 daily_reconcile.title_limits[{key!r}] 必须是正整数"
                )
        for ptype in platforms:
            if str(ptype) not in limits:
                raise ContentLineConfigError(
                    f"内容线 {lid!r} 的平台 {ptype} 缺少 title_limits 配置"
                )
    return dict(raw)


def operating_report_config(line_id: str = "personal") -> Dict[str, Any]:
    """读取个人 IP 运营报告声明式配置；缺失或格式非法直接抛 ContentLineConfigError。"""
    cfg = get_content_line(line_id)
    lid = str(cfg["id"])
    raw = cfg.get("operating_report")
    if not isinstance(raw, dict) or not raw:
        raise ContentLineConfigError(f"内容线 {lid!r} 缺少有效的 operating_report 配置")
    platforms = raw.get("platforms")
    if (
        not isinstance(platforms, list)
        or not platforms
        or any(isinstance(x, bool) or not isinstance(x, int) or x <= 0 for x in platforms)
    ):
        raise ContentLineConfigError(
            f"内容线 {lid!r} 的 operating_report.platforms 必须是非空正整数列表"
        )
    times = raw.get("schedule_times")
    if (
        not isinstance(times, list)
        or not times
        or any(not isinstance(t, str) or ":" not in t for t in times)
    ):
        raise ContentLineConfigError(
            f"内容线 {lid!r} 的 operating_report.schedule_times 必须是非空 HH:MM 列表"
        )
    targets = raw.get("targets")
    if not isinstance(targets, dict) or not targets:
        raise ContentLineConfigError(
            f"内容线 {lid!r} 的 operating_report.targets 必须是非空对象"
        )
    for k, v in targets.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            raise ContentLineConfigError(
                f"内容线 {lid!r} 的 operating_report.targets[{k!r}] 必须是非负数值"
            )
    return dict(raw)



def general_line_id() -> str:
    """通用宣发内容线 ID（声明式配置推导，不硬编码产品名单）。"""
    data = _load()
    candidates = [k for k, v in data["lines"].items() if v.get("group") == "general"]
    if len(candidates) != 1:
        raise ContentLineConfigError(
            f"通用宣发分组应且仅应配置 1 条内容线，当前 {len(candidates)} 条: {candidates}"
        )
    return str(candidates[0])


def pick_random_line(group: str = "general", seed: Optional[int] = None) -> str:
    """返回通用宣发内容线（不再从产品列表随机抽线）。

    通用宣发的选题覆盖河狸云全部产品与在研功能，范围由选题材料决定，
    不由内容线配置限定；保留该函数签名以兼容旧调用方。
    """
    if group != "general":
        raise ContentLineConfigError(f"不支持按分组随机抽线: {group!r}")
    return general_line_id()
