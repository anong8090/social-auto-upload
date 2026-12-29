#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频线统一入口：短视频期数目录预检、待发信息输出与发布记录回填。

用法示例：
    omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1 --check-only
    omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1
    omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1 \
        --record-published --platforms 3 --url "https://www.douyin.com/video/..."

定位：视频线（content_line=video）独立于通用宣发与个人 IP 图文线。
- 浏览器填写/发布统一走 ego-browser（见技能 video-shortform），本脚本不启动浏览器；
- 默认模式只输出每个平台可直接填入的标题/简介/标签/封面/成片路径与回读要求；
- --check-only 完全离线：只校验目录、文件、标题字数与合规，不读不写数据库、不发布；
- --record-published 只写本地 SQLite publish_history（content_line=video, content_type=video），
  不写通用线飞书台账。

期数目录（默认根 `河狸云_短视频物料包/`，来自 content_lines.json 的 video.material_root）：
    <期数>_<主题>/
    ├── 脚本.md        # 必需；首行 `# 标题`，正文为口播稿/分镜
    ├── 成片.mp4       # 必需（也支持 成片.mov）
    ├── 封面.png       # 必需（也支持 jpg/jpeg/webp）
    └── 发布说明.md     # 可选；首行 `# 标题` 可覆盖脚本标题，含 `标签：a, b` 行，其余正文作简介
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

OMNIPOST_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(OMNIPOST_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

from conf import BASE_DIR  # noqa: E402
from myUtils import content_lines, preflight, publish_record  # noqa: E402

CONTENT_LINE = "video"
DB_PATH = Path(BASE_DIR) / "db" / "database.db"

_VIDEO_NAMES = ("成片.mp4", "成片.mov")
_COVER_NAMES = ("封面.png", "封面.jpg", "封面.jpeg", "封面.webp")
_TAG_LINE_RE = re.compile(r"^\s*标签\s*[:：]\s*(.+?)\s*$")
_HEADING1_RE = re.compile(r"^\s*#\s+(.+?)\s*$")


def video_config() -> Dict[str, Any]:
    """读取视频线声明式配置（daily_reconcile）。"""
    cfg = content_lines.daily_reconcile_config(CONTENT_LINE)
    return dict(cfg)


def video_platforms() -> List[int]:
    return [int(p) for p in video_config()["platforms"]]


def title_limits() -> Dict[int, int]:
    raw = video_config()["title_limits"]
    return {int(k): int(v) for k, v in raw.items()}


def find_episode_dir(base: Path, episode: str) -> Path:
    """在物料包根目录按期数前缀定位单期目录，如 `01_AI建单怎么做`。"""
    matches = sorted(p for p in base.glob(f"{episode}_*") if p.is_dir())
    if not matches:
        raise FileNotFoundError(f"未找到第 {episode} 期视频目录: {base}/{episode}_*")
    if len(matches) > 1:
        names = ", ".join(p.name for p in matches)
        raise FileNotFoundError(f"第 {episode} 期匹配到多个视频目录，请用 --dir 指定: {names}")
    return matches[0]


def _read_first_heading(path: Path) -> str:
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        match = _HEADING1_RE.match(line)
        if match:
            return match.group(1).strip()
    return ""


def parse_script(script_path: Path) -> str:
    """从 脚本.md 取首行 `# 标题`；缺失则抛错。"""
    if not script_path.is_file():
        raise FileNotFoundError(f"缺少脚本文件: {script_path}")
    title = _read_first_heading(script_path)
    if not title:
        raise ValueError(f"{script_path.name} 首行缺少 `# 标题`")
    return title


def parse_release_notes(path: Path) -> Tuple[Optional[str], str, List[str]]:
    """解析 发布说明.md：返回 (标题覆盖或 None, 简介, 标签列表)。

    规则：首个 `# 标题` 作标题覆盖；单独一行 `标签：a, b` 作标签；
    其余非空行按原顺序拼成简介。
    """
    title: Optional[str] = None
    tags: List[str] = []
    body_lines: List[str] = []
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.rstrip()
        tag_match = _TAG_LINE_RE.match(line)
        if tag_match:
            tags.extend(t.strip() for t in re.split(r"[,，、]", tag_match.group(1)) if t.strip())
            continue
        if title is None:
            heading = _HEADING1_RE.match(line)
            if heading:
                title = heading.group(1).strip()
                continue
        body_lines.append(line)
    description = "\n".join(body_lines).strip()
    # 去掉首尾多余空行
    description = re.sub(r"\n{3,}", "\n\n", description)
    return title, description, tags


def _find_first(episode_dir: Path, names: Tuple[str, ...], label: str) -> Path:
    for name in names:
        candidate = episode_dir / name
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"{episode_dir.name} 缺少{label}（期望文件: {' / '.join(names)}）"
    )


def probe_video(video_path: Path) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """用 ffprobe 读取成片时长与分辨率；返回 (信息, 告警)。ffprobe 缺失时明确告警。"""
    exe = shutil.which("ffprobe")
    if not exe:
        return None, "未找到 ffprobe，成片时长/分辨率未校验（未验证）"
    cmd = [
        exe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height:format=duration",
        "-of", "json", str(video_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe 读取成片失败: {result.stderr.strip() or result.returncode}")
    try:
        payload = json.loads(result.stdout or "{}")
        stream = (payload.get("streams") or [{}])[0]
        duration = float((payload.get("format") or {}).get("duration") or 0)
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
    except (ValueError, TypeError, IndexError) as exc:
        raise RuntimeError(f"ffprobe 输出不可解析: {exc}") from exc
    return {"duration": round(duration, 2), "width": width, "height": height}, None


def _ratio_warning(width: int, height: int) -> Optional[str]:
    if width <= 0 or height <= 0:
        return None
    ratio = width / height
    if abs(ratio - 9 / 16) < 0.03 or abs(ratio - 16 / 9) < 0.03:
        return None
    return f"成片比例 {width}x{height} 既不是 9:16 也不是 16:9，请确认是否预期"


def text_compliance_problems(text: str) -> List[str]:
    """对标题/简介/标签做视频线合规扫描：零容忍词、绝对化「第一」、内容线禁用词。"""
    problems: List[str] = []
    for word in preflight.STATIC_BANNED_WORDS:
        if word in text:
            problems.append(f"零容忍词：{word}")
    for hit in preflight.absolute_first_hits(text):
        problems.append(f"绝对化用语：{hit}")
    for word in content_lines.extra_banned_terms(CONTENT_LINE):
        if word in text:
            problems.append(f"内容线禁用词：{word}")
    for word in content_lines.forbidden_brand_terms(CONTENT_LINE):
        if word in text:
            problems.append(f"视频线禁提品牌词：{word}")
    return problems


def resolve_platforms(raw: str) -> List[int]:
    """解析 --platforms：auto 取视频线平台池；显式列表必须是池内平台。"""
    pool = video_platforms()
    text = (raw or "auto").strip()
    if text == "auto":
        return list(pool)
    selected: List[int] = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit():
            raise ValueError(f"非法平台类型: {part!r}")
        ptype = int(part)
        if ptype not in pool:
            names = ", ".join(f"{p}={preflight.PLATFORM_NAMES.get(p, p)}" for p in pool)
            raise ValueError(f"平台 {ptype} 不在视频线平台池内；可用: {names}")
        if ptype not in selected:
            selected.append(ptype)
    if not selected:
        raise ValueError("--platforms 不能为空")
    return selected


def precheck_episode(
    episode_dir: Path, platforms: List[int], title_override: Optional[str] = None,
) -> Dict[str, Any]:
    """离线校验单期视频目录，返回报告（不读不写数据库）。"""
    problems: List[str] = []
    warnings: List[str] = []
    title = ""
    description = ""
    tags: List[str] = []
    video_path: Optional[Path] = None
    cover_path: Optional[Path] = None
    video_meta: Optional[Dict[str, Any]] = None

    try:
        script_title = parse_script(episode_dir / "脚本.md")
    except (FileNotFoundError, ValueError) as exc:
        problems.append(str(exc))
        script_title = ""

    notes_path = episode_dir / "发布说明.md"
    if notes_path.is_file():
        notes_title, description, tags = parse_release_notes(notes_path)
    else:
        notes_title = None
        warnings.append("未提供 发布说明.md：简介为空、无标签（如平台需要简介请补）")

    title = (title_override or notes_title or script_title).strip()
    if not title:
        problems.append("未解析出视频标题（脚本.md 的 `# 标题`、发布说明.md 的 `# 标题` 或 --title）")

    try:
        video_path = _find_first(episode_dir, _VIDEO_NAMES, "成片")
        meta, warn = probe_video(video_path)
        if warn:
            warnings.append(warn)
        video_meta = meta
        if meta:
            if meta["duration"] <= 0:
                problems.append("成片时长无效（ffprobe 读到 0 秒）")
            ratio_warn = _ratio_warning(meta["width"], meta["height"])
            if ratio_warn:
                warnings.append(ratio_warn)
    except (FileNotFoundError, RuntimeError) as exc:
        problems.append(str(exc))

    try:
        cover_path = _find_first(episode_dir, _COVER_NAMES, "封面")
    except FileNotFoundError as exc:
        problems.append(str(exc))

    scan_text = "\n".join(part for part in (title, description, " ".join(tags)) if part)
    for item in text_compliance_problems(scan_text):
        if item not in problems:
            problems.append(item)

    limits = title_limits()
    title_len = len(title)
    if title:
        for ptype in platforms:
            limit = limits.get(ptype)
            if limit is None:
                problems.append(f"平台 {ptype} 未配置标题字数上限")
                continue
            if title_len > limit:
                name = preflight.PLATFORM_NAMES.get(ptype, str(ptype))
                problems.append(
                    f"标题 {title_len} 字超过 {name}({ptype}) 上限 {limit} 字"
                )

    return {
        "episode_dir": str(episode_dir),
        "title": title,
        "title_len": title_len,
        "description": description,
        "tags": tags,
        "video": str(video_path) if video_path else "",
        "cover": str(cover_path) if cover_path else "",
        "video_meta": video_meta,
        "platforms": platforms,
        "problems": problems,
        "warnings": warnings,
        "ai_declare": content_lines.should_declare_ai(CONTENT_LINE),
    }


def _require_history_table(db_path: Path) -> None:
    if not db_path.exists():
        raise FileNotFoundError(f"数据库不存在: {db_path}")
    with sqlite3.connect(str(db_path)) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='publish_history'"
        ).fetchone()
    if not exists:
        raise RuntimeError(f"{db_path} 缺少 publish_history 表，无法记录/查询视频线发布记录")


def published_today_count(db_path: Path, day: Optional[str] = None) -> int:
    """统计视频线当日已发布条数（按 published_at，缺失回落 created_at）。"""
    _require_history_table(db_path)
    target_day = day or date.today().isoformat()
    with sqlite3.connect(str(db_path)) as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) FROM publish_history
            WHERE content_line = ? AND status = ?
              AND date(COALESCE(published_at, created_at)) = ?
            """,
            (CONTENT_LINE, publish_record.STATUS_PUBLISHED, target_day),
        ).fetchone()
    return int(row[0] or 0)


def _print_report(report: Dict[str, Any]) -> None:
    print(f"📁 期数目录: {report['episode_dir']}")
    print(f"🏷️ 标题({report['title_len']}字): {report['title']}")
    if report["description"]:
        preview = report["description"].replace("\n", " / ")
        print(f"📝 简介: {preview[:120]}{'…' if len(preview) > 120 else ''}")
    print(f"🏷️ 标签: {', '.join(report['tags']) if report['tags'] else '（无）'}")
    print(f"🎬 成片: {report['video'] or '（缺失）'}")
    meta = report.get("video_meta")
    if meta:
        print(
            f"   时长 {meta['duration']}s，分辨率 {meta['width']}x{meta['height']}"
        )
    print(f"🖼️ 封面: {report['cover'] or '（缺失）'}")
    print(f"🤖 AI 声明: {'必须勾选（含 AI 生成内容）' if report['ai_declare'] else '不勾选'}")
    print("🎯 平台: " + ", ".join(
        f"{preflight.PLATFORM_NAMES.get(p, p)}({p})" for p in report["platforms"]
    ))
    for warn in report["warnings"]:
        print(f"⚠️ {warn}")
    if report["problems"]:
        print(f"❌ 预检未通过（{len(report['problems'])} 项）：")
        for item in report["problems"]:
            print(f"   - {item}")
    else:
        print("✅ 预检通过")


def _print_publish_package(report: Dict[str, Any]) -> None:
    print("\n—— 待发信息（ego-browser 逐平台填写后直接发布并回读核验）——")
    for ptype in report["platforms"]:
        name = preflight.PLATFORM_NAMES.get(ptype, str(ptype))
        print(f"\n[{name} type={ptype}]")
        print(f"  标题: {report['title']}")
        print(f"  简介: {report['description'] or '（空）'}")
        print(f"  标签: {', '.join(report['tags']) if report['tags'] else '（无）'}")
        print(f"  成片: {report['video']}")
        print(f"  封面: {report['cover']}")
        print(f"  AI 声明: {'勾选「含 AI 生成内容」' if report['ai_declare'] else '不勾选'}")
        print(
            f"  回填: omnipost/.venv/bin/python omnipost/scripts/publish_video.py "
            f"--episode {report['episode']} --record-published --platforms {ptype} --url \"<公开链接>\""
        )


def _resolve_episode_dir(args: argparse.Namespace) -> Path:
    if args.dir:
        path = Path(args.dir).expanduser().resolve()
        if not path.is_dir():
            raise FileNotFoundError(f"--dir 不存在: {path}")
        return path
    base = Path(args.base).expanduser().resolve() if args.base else content_lines.require_path(CONTENT_LINE, "material_root")
    return find_episode_dir(base, args.episode)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="视频线统一入口：短视频预检、待发信息与发布记录回填")
    parser.add_argument("--episode", required=True, help="期数，如 1 / 01")
    parser.add_argument("--dir", help="直接指定单期目录；省略时按 <期数>_* 在物料包根目录查找")
    parser.add_argument("--base", help="物料包根目录；默认取 content_lines.json 的 video.material_root")
    parser.add_argument("--platforms", default="auto", help="auto=视频线平台池；或逗号分隔的平台 type，如 2,3,4,6")
    parser.add_argument("--title", help="覆盖标题（一般不用，默认取 发布说明.md / 脚本.md 的 `# 标题`）")
    parser.add_argument("--check-only", action="store_true", help="完全离线预检：不读不写数据库、不发布")
    parser.add_argument("--record-published", action="store_true", help="已发布后写入本地 publish_history（content_line=video）")
    parser.add_argument("--url", help="公开链接（--record-published 时填写）")
    parser.add_argument("--db", help="数据库路径；默认 omnipost/db/database.db（测试用）")
    args = parser.parse_args(argv)

    try:
        episode_dir = _resolve_episode_dir(args)
    except (FileNotFoundError, content_lines.ContentLineConfigError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 2

    try:
        platforms = resolve_platforms(args.platforms)
    except (ValueError, content_lines.ContentLineConfigError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 2

    report = precheck_episode(episode_dir, platforms, title_override=args.title)
    report["episode"] = str(args.episode)
    _print_report(report)
    if report["problems"]:
        return 1

    db_path = Path(args.db).expanduser().resolve() if args.db else DB_PATH

    if args.check_only:
        return 0

    if args.record_published:
        if args.platforms.strip() == "auto":
            print("❌ --record-published 必须用 --platforms 明确指定平台，不能是 auto", file=sys.stderr)
            return 2
        cfg = video_config()
        daily_target = int(cfg["daily_target"])
        try:
            _require_history_table(db_path)
            existing_today = published_today_count(db_path)
        except (FileNotFoundError, RuntimeError, sqlite3.Error) as exc:
            print(f"❌ {exc}", file=sys.stderr)
            return 2
        failures = 0
        for ptype in platforms:
            name = preflight.PLATFORM_NAMES.get(ptype, str(ptype))
            try:
                dup = publish_record.find_published_record(
                    db_path, args.episode, ptype, content_line=CONTENT_LINE
                )
            except publish_record.PublishRecordQueryError as exc:
                print(f"❌ {exc}", file=sys.stderr)
                return 2
            if dup:
                print(f"⏭️ {name}({ptype}) 第 {args.episode} 期已有已发布记录 id={dup.get('id')}，跳过")
                continue
            if published_today_count(db_path) >= daily_target:
                print(
                    f"❌ {name}({ptype}) 今日视频线已发布 {daily_target} 条，达到每日上限（daily_target={daily_target}），拒绝继续记录",
                    file=sys.stderr,
                )
                failures += 1
                continue
            history_id = publish_record.create_record(
                db_path,
                platform_type=ptype,
                platform_name=name,
                account_name="视频线",
                content_type="video",
                title=report["title"],
                content=report["description"],
                tags=report["tags"],
                files=[report["video"], report["cover"]],
                status=publish_record.STATUS_PUBLISHED,
                episode=str(args.episode),
                topic=episode_dir.name,
                content_line=CONTENT_LINE,
            )
            if not history_id:
                print(f"❌ {name}({ptype}) 写入发布记录失败", file=sys.stderr)
                failures += 1
                continue
            publish_record.finish_record(
                db_path, history_id, publish_record.STATUS_PUBLISHED,
                published_url=(args.url or "").strip() or None,
            )
            if not (args.url or "").strip():
                print(f"⚠️ {name}({ptype}) 已记为已发布但未提供公开链接，后续补链接请更新记录")
            print(f"✅ {name}({ptype}) 已写入 publish_history id={history_id}")
        return 0 if failures == 0 else 1

    # 默认模式：输出待发信息（不启动浏览器、不写库）
    try:
        today_count = published_today_count(db_path)
        daily_target = int(video_config()["daily_target"])
        print(f"\n📊 今日视频线已发布 {today_count}/{daily_target} 条")
        if today_count >= daily_target:
            print("❌ 今日视频线配额已满（每天 1 条封顶），不再发布", file=sys.stderr)
            return 1
    except (FileNotFoundError, RuntimeError, sqlite3.Error, content_lines.ContentLineConfigError) as exc:
        print(f"⚠️ 今日配额未核对: {exc}")
    _print_publish_package(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
