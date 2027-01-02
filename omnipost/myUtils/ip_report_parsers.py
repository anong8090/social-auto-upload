# -*- coding: utf-8 -*-
"""个人 IP 三端（小红书 / 微信公众号 / X）创作者后台纯文本与表格解析器。

约束：
- 纯函数，不碰数据库与浏览器；
- 未结算符号（`-` / `—`）严格返回 None，绝不伪装成 0；
- 未登录或 SPA 异步空壳显式抛 RuntimeError（铁律第 4 条：禁止静默吞错）。
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from myUtils import effect_stats


def parse_cn_number(raw: Any) -> Optional[int]:
    """解析带千分位或『万/k』的整数；『-』或空返回 None。"""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float) and raw.is_integer():
        return int(raw)
    text = str(raw).strip().replace(",", "").replace("，", "")
    if not text or text in {"-", "—", "--", "N/A"}:
        return None
    m_wan = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*[万wW]", text)
    if m_wan:
        return int(round(float(m_wan.group(1)) * 10000))
    m_k = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*[kK]", text)
    if m_k:
        return int(round(float(m_k.group(1)) * 1000))
    if re.fullmatch(r"[+-]?\d+", text):
        return int(text)
    return None


def parse_pct(raw: Any) -> Optional[float]:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return round(float(raw), 2)
    text = str(raw).strip().replace("%", "").replace("％", "").strip()
    if not text or text in {"-", "—", "--"}:
        return None
    try:
        return round(float(text), 2)
    except ValueError:
        return None


def parse_duration_sec(raw: Any) -> Optional[int]:
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip()
    if not text or text in {"-", "—", "--"}:
        return None
    m_min_sec = re.fullmatch(r"(?:(\d+)\s*分)?\s*(\d+(?:\.\d+)?)\s*[sS秒]?", text)
    if m_min_sec:
        mins = int(m_min_sec.group(1) or 0)
        secs = float(m_min_sec.group(2))
        return int(round(mins * 60 + secs))
    return None


def extract_x_status_id(url_or_ref: str) -> str:
    m = re.search(r"/status/(\d+)", str(url_or_ref or ""))
    return m.group(1) if m else ""


def parse_x_csv_date(raw_date: str) -> Optional[datetime]:
    text = (raw_date or "").strip()
    if not text:
        return None
    for fmt in ("%a, %b %d, %Y", "%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(text, fmt)
            return dt.replace(hour=12, minute=0, second=0)
        except ValueError:
            continue
    return effect_stats.parse_timestamp(text)


def parse_xhs_creator_home_text(text: str, default_account_name: str = "") -> Dict[str, Any]:
    """解析小红书创作服务平台首页（creator.xiaohongshu.com/new/home）文本。"""
    raw = (text or "").strip()
    if not raw or ("扫码登录" in raw or "手机号登录" in raw):
        raise RuntimeError("小红书创作服务平台未登录")

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]

    def _num_before(label: str) -> Optional[int]:
        for idx, ln in enumerate(lines):
            if ln == label and idx > 0:
                val = parse_cn_number(lines[idx - 1])
                if val is not None:
                    return val
        return None

    def _metric_after(label: str) -> Optional[str]:
        for idx, ln in enumerate(lines):
            if ln == label and idx + 1 < len(lines):
                return lines[idx + 1]
        return None

    account_id_match = re.search(r"小红书账号[:：][ \t]*([A-Za-z0-9_-]+)", raw)
    account_id = account_id_match.group(1).strip() if account_id_match else ""
    following = _num_before("关注数")
    followers = _num_before("粉丝数")
    likes_collects = _num_before("获赞与收藏")

    if not account_id and (followers in (None, 0)) and (likes_collects in (None, 0)):
        raise RuntimeError("小红书后台首页异步指标尚未加载完成，拒绝写入空值快照")

    account_name = default_account_name
    for idx, ln in enumerate(lines):
        if ln == "关注数" and idx >= 2:
            candidate = lines[idx - 2]
            if candidate and candidate not in {"收起侧边栏", "创作百科"} and not candidate.isdigit():
                account_name = candidate
                break

    period_match = re.search(r"统计周期\s*(\d{2}-\d{2}\s*至\s*\d{2}-\d{2})", raw)
    return {
        "account_name": account_name,
        "followers": followers,
        "following": following,
        "impressions_7d": parse_cn_number(_metric_after("曝光数")),
        "views_7d": parse_cn_number(_metric_after("观看数")),
        "ctr_7d": parse_pct(_metric_after("封面点击率")),
        "profile_visits_7d": parse_cn_number(_metric_after("主页访客")),
        "net_follows_7d": parse_cn_number(_metric_after("净涨粉")),
        "extra": {
            "xhs_account_id": account_id,
            "total_likes_and_collects": likes_collects,
            "likes_7d": parse_cn_number(_metric_after("点赞数")),
            "comments_7d": parse_cn_number(_metric_after("评论数")),
            "collects_7d": parse_cn_number(_metric_after("收藏数")),
            "shares_7d": parse_cn_number(_metric_after("分享数")),
            "period_7d": period_match.group(1) if period_match else "",
        },
    }


def parse_xhs_notes_table_rows(
    rows: Sequence[Sequence[str]],
    known_title_to_id: Optional[Mapping[str, Tuple[str, str]]] = None,
) -> List[Dict[str, Any]]:
    """解析小红书『数据看板 → 笔记数据』表格行。"""
    parsed: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    lookup = known_title_to_id or {}

    for cells in rows:
        if not cells or len(cells) < 10:
            continue
        first = str(cells[0] or "").strip()
        if not first or "笔记基础信息" in first:
            continue
        m = re.match(r"^(.*?)\s*发布于\s*(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?)$", first)
        if m:
            title = m.group(1).strip()
            pub_str = m.group(2).strip()
            if len(pub_str) == 16:
                pub_str += ":00"
        else:
            title = first
            pub_str = ""

        norm_t = effect_stats.normalize_title(title)
        matched_id, matched_url = lookup.get(norm_t, ("", ""))
        if matched_id:
            item_id = matched_id
        else:
            digest = hashlib.sha1(f"{pub_str}|{norm_t}".encode("utf-8")).hexdigest()[:10]
            stamp = re.sub(r"\D+", "", pub_str)[:12] or "unknown"
            item_id = f"xhs_{stamp}_{digest}"

        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)

        impressions = parse_cn_number(cells[1])
        views = parse_cn_number(cells[2])
        ctr_pct = parse_pct(cells[3])
        likes = parse_cn_number(cells[4])
        comments = parse_cn_number(cells[5])
        collects = parse_cn_number(cells[6])
        follow_gain = parse_cn_number(cells[7])
        shares = parse_cn_number(cells[8])
        avg_dur = parse_duration_sec(cells[9])

        metrics: Dict[str, int] = {}
        if views is not None:
            metrics["read_count"] = views
        if likes is not None:
            metrics["like_count"] = likes
        if comments is not None:
            metrics["comment_count"] = comments
        if shares is not None:
            metrics["share_count"] = shares
        if collects is not None:
            metrics["collect_count"] = collects

        extra: Dict[str, Any] = {}
        if impressions is not None:
            extra["impressions"] = impressions
        if ctr_pct is not None:
            extra["ctr_pct"] = ctr_pct
        if avg_dur is not None:
            extra["avg_duration_sec"] = avg_dur
        if follow_gain is not None:
            extra["follow_gain"] = follow_gain

        parsed.append(
            {
                "item_id": item_id,
                "title": title,
                "published_url": matched_url or None,
                "published_at": effect_stats.parse_timestamp(pub_str),
                "metrics": metrics,
                "extra": extra,
                "note": "小红书创作服务平台笔记漏斗实测",
            }
        )
    return parsed


def parse_wechat_mp_home_text(text: str, default_account_name: str = "") -> Dict[str, Any]:
    """解析微信公众号后台首页（mp.weixin.qq.com）核心指标与创作周报推荐量。"""
    raw = (text or "").strip()
    if not raw or "扫码登录" in raw or "使用账号登录" in raw:
        raise RuntimeError("微信公众号后台未登录")

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]

    def _after(label: str) -> Optional[str]:
        for idx, ln in enumerate(lines):
            if ln == label and idx + 1 < len(lines):
                return lines[idx + 1]
        return None

    followers = parse_cn_number(_after("总用户数"))
    if followers is None:
        raise RuntimeError("微信公众号首页未解析到『总用户数』，页面可能未加载完成")

    original_count = parse_cn_number(_after("原创内容"))
    recent_delta: Optional[int] = None
    for idx, ln in enumerate(lines):
        if ln == "总用户数" and idx + 2 < len(lines):
            cand = lines[idx + 2]
            if re.fullmatch(r"[+-]\d+", cand):
                recent_delta = int(cand)
            break

    weekly_recs: List[Dict[str, Any]] = []
    for m in re.finditer(
        r"你的创作周报已生成\((\d{2}\.\d{2}-\d{2}\.\d{2})\)\s*推荐带来\s*(\d+)\s*阅读量",
        raw,
    ):
        weekly_recs.append({"period": m.group(1), "recommend_reads": int(m.group(2))})

    account_name = default_account_name
    for idx, ln in enumerate(lines):
        if ln == "原创内容" and idx > 0:
            account_name = lines[idx - 1]
            break

    return {
        "account_name": account_name,
        "followers": followers,
        "total_posts": original_count,
        "extra": {
            "recent_followers_delta": recent_delta,
            "yesterday_reads": parse_cn_number(_after("昨日阅读(人)")),
            "yesterday_shares": parse_cn_number(_after("昨日分享(人)")),
            "yesterday_new_follows": parse_cn_number(_after("昨日新增关注(人)")),
            "weekly_recommend_reports": weekly_recs,
        },
    }


def parse_x_live_payload(payload: Mapping[str, Any], handle: str) -> Dict[str, Any]:
    """解析 ego-browser 实时采集的 X 主页与分析概览数据。"""
    clean_handle = (handle or "").lstrip("@").strip()
    if not clean_handle:
        raise ValueError("X handle 不能为空")
    header_text = str(payload.get("headerText") or "")
    links = payload.get("links") or []
    cards = payload.get("cards") or []
    analytics_text = str(payload.get("analyticsText") or "")

    followers: Optional[int] = None
    following: Optional[int] = None
    for item in links:
        if not isinstance(item, dict):
            continue
        href = str(item.get("href") or "")
        txt = str(item.get("text") or "")
        m_num = re.search(r"([\d,.\s万kKwW]+)\s*(?:关注者|Followers)", txt)
        if m_num and ("followers" in href):
            followers = parse_cn_number(m_num.group(1))
        m_fol = re.search(r"([\d,.\s万kKwW]+)\s*(?:正在关注|Following)", txt)
        if m_fol and ("following" in href):
            following = parse_cn_number(m_fol.group(1))

    posts_match = re.search(r"([\d,]+)\s*(?:帖子|Posts)", header_text)
    total_posts = parse_cn_number(posts_match.group(1)) if posts_match else None

    if followers is None and total_posts is None and not cards:
        raise RuntimeError("X 个人主页未解析到粉丝或帖子数据（可能未登录或加载超时）")

    verified_followers: Optional[int] = None
    m_ver = re.search(r"已验证的关注者[^\d]{0,20}(\d+)\s*/\s*(\d+)", analytics_text)
    if m_ver:
        verified_followers = int(m_ver.group(1))

    live_items: List[Dict[str, Any]] = []
    for card in cards:
        if not isinstance(card, dict):
            continue
        sid = str(card.get("statusId") or "").strip()
        if not sid:
            continue
        text = re.sub(r"\s+", " ", str(card.get("text") or "")).strip()
        is_article = bool(card.get("isArticle")) or (" 文章 " in f" {text} ")
        views = parse_cn_number(card.get("views"))
        likes = parse_cn_number(card.get("likes"))
        replies = parse_cn_number(card.get("replies"))
        reposts = parse_cn_number(card.get("reposts"))
        bookmarks = parse_cn_number(card.get("bookmarks"))

        for aria in card.get("aria") or []:
            aria_s = str(aria or "")
            m_rp = re.search(r"([\d,]+)\s*条回复", aria_s)
            if m_rp and replies is None:
                replies = parse_cn_number(m_rp.group(1))
            m_rt = re.search(r"([\d,]+)\s*次?转帖", aria_s)
            if m_rt and reposts is None:
                reposts = parse_cn_number(m_rt.group(1))
            m_lk = re.search(r"([\d,]+)\s*次?点赞", aria_s)
            if m_lk and likes is None:
                likes = parse_cn_number(m_lk.group(1))
            m_vw = re.search(r"([\d,.\s万]+)\s*次观看", aria_s)
            if m_vw and views is None:
                views = parse_cn_number(m_vw.group(1))

        live_items.append(
            {
                "item_id": sid,
                "post_kind": "article" if is_article else "short",
                "title": text[:70] if text else f"X 帖子 {sid}",
                "published_url": f"https://x.com/{clean_handle}/status/{sid}",
                "published_at_iso": str(card.get("datetime") or ""),
                "views": views,
                "likes": likes,
                "replies": replies,
                "reposts": reposts,
                "bookmarks": bookmarks,
                "excerpt": text[:150],
            }
        )

    return {
        "account_name": f"@{clean_handle}",
        "followers": followers,
        "verified_followers": verified_followers,
        "following": following,
        "total_posts": total_posts,
        "items": live_items,
    }
