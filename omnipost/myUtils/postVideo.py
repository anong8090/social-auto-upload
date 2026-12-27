import asyncio
from pathlib import Path

from conf import BASE_DIR, LOCAL_CHROME_HEADLESS
from uploader.baijiahao_uploader.main import BaiJiaHaoVideo, BaiJiaHaoArticle
from uploader.bilibili_uploader.runtime import run_biliup_command
from uploader.douyin_uploader.main import (
    DOUYIN_PUBLISH_STRATEGY_IMMEDIATE,
    DOUYIN_PUBLISH_STRATEGY_SCHEDULED,
    DouYinVideo,
)
from uploader.ks_uploader.main import KSVideo
from uploader.tencent_uploader.main import (
    TENCENT_PUBLISH_STRATEGY_IMMEDIATE,
    TENCENT_PUBLISH_STRATEGY_SCHEDULED,
    TencentVideo,
    TencentNote,
)
from uploader.toutiao_uploader.main import TouTiaoArticle, TouTiaoVideo
from uploader.sohu_uploader.main import SoHuArticle
from uploader.zhihu_uploader.main import ZhiHuArticle
from uploader.tieba_uploader.main import TiebaPost
from uploader.weibo_uploader.main import WeiboPost
from uploader.wechat_mp_uploader.main import WechatMpPost
from uploader.wangyi_uploader.main import WangyiPost
from uploader.dayu_uploader.main import DayuPost
from uploader.qiehao_uploader.main import QiehaoPost
from uploader.xiaohongshu_uploader.main import XiaoHongShuVideo, XiaoHongShuNote
from utils.constant import TencentZoneTypes
from utils.files_times import generate_schedule_time_next_day


def post_article_tencent(title, files, note, tags, account_file, enableTimer=False, videos_per_day=1, daily_times=None, start_days=0, dry_run=False, ai_generated=False, is_draft=False):
    account_file = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    image_paths = []
    for file in files:
        f_path = Path(file)
        if not f_path.is_absolute():
            f_path = Path(BASE_DIR / "videoFile" / file)
        image_paths.append(str(f_path))

    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)[0]
    else:
        publish_datetimes = 0

    publish_strategy = "preview" if dry_run else ("scheduled" if enableTimer else "immediate")
    for cookie in account_file:
        print(f"🟢 视频号图文发布开始: 图片数量={len(image_paths)}, 账号={cookie}, dryRun={dry_run}", flush=True)
        print(f"标题：{title}", flush=True)
        print(f"Hashtag：{tags}", flush=True)
        kwargs = dict(
            image_paths=image_paths,
            note=note,
            tags=tags,
            publish_date=publish_datetimes,
            account_file=cookie,
            title=title,
            publish_strategy=publish_strategy,
            dry_run=dry_run,
            is_draft=is_draft,
            ai_generated=ai_generated,
        )
        # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
# 如需调试可见窗口，请显式传入 headless=False
        app = TencentNote(**kwargs)
        asyncio.run(app.main(), debug=False)


def post_video_tencent(title,files,tags,account_file,category=TencentZoneTypes.LIFESTYLE.value,enableTimer=False,videos_per_day = 1, daily_times=None,start_days = 0, is_draft=False, dry_run=False, ai_generated=False):
    # 生成文件的完整路径
    account_file = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    files = [Path(BASE_DIR / "videoFile" / file) for file in files]
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(len(files), videos_per_day, daily_times,start_days)
    else:
        publish_datetimes = [0 for i in range(len(files))]
    for index, file in enumerate(files):
        for cookie in account_file:
            print(f"文件路径{str(file)}")
            print(f"视频文件名：{file}")
            print(f"标题：{title}")
            print(f"Hashtag：{tags}")
            print(f"仅预览不发布：{dry_run}")
            print(f"视频标注(AI)：{ai_generated}")
            kwargs = dict(
                title=title,
                file_path=str(file),
                tags=tags,
                publish_date=publish_datetimes[index],
                account_file=cookie,
                category=category,
                is_draft=is_draft,
                dry_run=dry_run,
                ai_generated=ai_generated,
                publish_strategy=(
                    TENCENT_PUBLISH_STRATEGY_SCHEDULED
                    if enableTimer
                    else TENCENT_PUBLISH_STRATEGY_IMMEDIATE
                ),
            )
            # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
            # 如需调试可见窗口，请显式传入 headless=False
            app = TencentVideo(**kwargs)
            asyncio.run(app.main(), debug=False)


def post_video_DouYin(title,files,tags,account_file,category=TencentZoneTypes.LIFESTYLE.value,enableTimer=False,videos_per_day = 1, daily_times=None,start_days = 0,
                      thumbnail_path = '',
                      productLink = '', productTitle = '',
                      ai_generated = False,
                      dry_run = False):
    # 生成文件的完整路径
    account_file = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    files = [Path(BASE_DIR / "videoFile" / file) for file in files]
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(len(files), videos_per_day, daily_times,start_days)
    else:
        publish_datetimes = [0 for i in range(len(files))]
    for index, file in enumerate(files):
        for cookie in account_file:
            print(f"文件路径{str(file)}")
            print(f"视频文件名：{file}")
            print(f"标题：{title}")
            print(f"Hashtag：{tags}")
            print(f"AI生成声明：{ai_generated}")
            print(f"仅预览不发布：{dry_run}")
            kwargs = dict(
                title=title,
                file_path=str(file),
                tags=tags,
                publish_date=publish_datetimes[index],
                account_file=cookie,
                thumbnail_landscape_path=thumbnail_path,
                productLink=productLink,
                productTitle=productTitle,
                ai_generated=ai_generated,
                dry_run=dry_run,
                publish_strategy=(
                    DOUYIN_PUBLISH_STRATEGY_SCHEDULED
                    if enableTimer
                    else DOUYIN_PUBLISH_STRATEGY_IMMEDIATE
                ),
            )
            # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
            # 如需调试可见窗口，请显式传入 headless=False
            app = DouYinVideo(**kwargs)
            asyncio.run(app.douyin_upload_video(), debug=False)


def post_video_ks(title,files,tags,account_file,category=TencentZoneTypes.LIFESTYLE.value,enableTimer=False,videos_per_day = 1, daily_times=None,start_days = 0, dry_run=False, ai_generated=False):
    # 生成文件的完整路径
    account_file = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    files = [Path(BASE_DIR / "videoFile" / file) for file in files]
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(len(files), videos_per_day, daily_times,start_days)
    else:
        publish_datetimes = [0 for i in range(len(files))]
    for index, file in enumerate(files):
        for cookie in account_file:
            print(f"文件路径{str(file)}")
            print(f"视频文件名：{file}")
            print(f"标题：{title}")
            print(f"Hashtag：{tags}")
            print(f"AI生成声明：{ai_generated}")
            print(f"仅预览不发布：{dry_run}")
            kwargs = dict(
                title=title,
                file_path=str(file),
                tags=tags,
                publish_date=publish_datetimes[index],
                account_file=cookie,
                dry_run=dry_run,
                ai_generated=ai_generated,
            )
            # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
            # 如需调试可见窗口，请显式传入 headless=False
            app = KSVideo(**kwargs)
            asyncio.run(app.main(), debug=False)

def post_video_xhs(title,files,tags,account_file,category=TencentZoneTypes.LIFESTYLE.value,enableTimer=False,videos_per_day = 1, daily_times=None,start_days = 0, dry_run=False, ai_generated=False, is_draft=False):
    # 生成文件的完整路径
    account_file = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    files = [Path(BASE_DIR / "videoFile" / file) for file in files]
    file_num = len(files)
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(file_num, videos_per_day, daily_times,start_days)
    else:
        publish_datetimes = 0
    for index, file in enumerate(files):
        for cookie in account_file:
            print(f"视频文件名：{file}")
            print(f"标题：{title}")
            print(f"Hashtag：{tags}")
            print(f"AI生成声明：{ai_generated}")
            print(f"仅预览不发布：{dry_run}")
            print(f"存为草稿：{is_draft}")
            kwargs = dict(
                title=title,
                file_path=file,
                tags=tags,
                publish_date=publish_datetimes,
                account_file=cookie,
                dry_run=dry_run,
                ai_generated=ai_generated,
                is_draft=is_draft,
            )
            # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
            # 如需调试可见窗口，请显式传入 headless=False
            app = XiaoHongShuVideo(**kwargs)
            asyncio.run(app.main(), debug=False)


def post_note_xhs(title, files, note, tags, account_file, enableTimer=False, videos_per_day=1, daily_times=None, start_days=0, dry_run=False, ai_generated=False, is_draft=False, cdp_endpoint="", keep_window_open=False, original_declare=True, allow_copy=False):
    account_file = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    image_paths = []
    for file in files:
        f_path = Path(file)
        if not f_path.is_absolute():
            f_path = Path(BASE_DIR / "videoFile" / file)
        image_paths.append(str(f_path))

    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)[0]
    else:
        publish_datetimes = 0

    publish_strategy = "preview" if dry_run else "immediate"
    for cookie in account_file:
        print(f"🟢 小红书图文发布开始: 图片数量={len(image_paths)}, 账号={cookie}, dryRun={dry_run}, isDraft={is_draft}", flush=True)
        print(f"标题：{title}", flush=True)
        print(f"Hashtag：{tags}", flush=True)
        kwargs = dict(
            image_paths=image_paths,
            title=title or "",
            note=note or "",
            desc=note or "",
            tags=tags or [],
            publish_date=publish_datetimes,
            account_file=str(cookie),
            publish_strategy=publish_strategy,
            debug=False,
            headless=LOCAL_CHROME_HEADLESS,
            dry_run=dry_run,
            ai_generated=ai_generated,
            is_draft=is_draft,
            cdp_endpoint=cdp_endpoint,
            keep_window_open=keep_window_open,
            original_declare=original_declare,
            allow_copy=allow_copy,
        )
        app = XiaoHongShuNote(**kwargs)
        asyncio.run(app.main(), debug=False)
        print("✅ 小红书图文发布流程结束", flush=True)



def post_video_baijiahao(title, files, tags, account_file, category=TencentZoneTypes.LIFESTYLE.value, enableTimer=False, videos_per_day=1, daily_times=None, start_days=0, dry_run=False):
    account_file = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    files = [Path(BASE_DIR / "videoFile" / file) for file in files]
    for file in files:
        if not file.exists():
            raise FileNotFoundError(f"视频文件不存在: {file}")
    for cookie in account_file:
        if not cookie.exists():
            raise FileNotFoundError(f"Cookie 文件不存在: {cookie}")
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(len(files), videos_per_day, daily_times, start_days)
    else:
        publish_datetimes = [0 for i in range(len(files))]
    for index, file in enumerate(files):
        for cookie in account_file:
            print(f"🟢 百家号发布开始: 文件={file}, 账号={cookie}, dryRun={dry_run}", flush=True)
            print(f"标题：{title}", flush=True)
            print(f"Hashtag：{tags}", flush=True)
            app = BaiJiaHaoVideo(title, str(file), tags, publish_datetimes[index], str(cookie), dry_run=dry_run)
            # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
            # 如需调试可见窗口，请显式传入 headless=False
            asyncio.run(app.main(), debug=False)
            print(f"✅ 百家号发布流程结束: {file}", flush=True)


def post_video_toutiao(title, files, tags, account_file, category=TencentZoneTypes.LIFESTYLE.value, enableTimer=False, videos_per_day=1, daily_times=None, start_days=0, dry_run=False):
    account_file = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    files = [Path(BASE_DIR / "videoFile" / file) for file in files]
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(len(files), videos_per_day, daily_times, start_days)
    else:
        publish_datetimes = [0 for i in range(len(files))]
    for index, file in enumerate(files):
        for cookie in account_file:
            print(f"文件路径{str(file)}")
            print(f"视频文件名：{file}")
            print(f"标题：{title}")
            print(f"Hashtag：{tags}")
            print(f"仅预览不发布：{dry_run}")
            app = TouTiaoVideo(title, str(file), tags, publish_datetimes[index], cookie, dry_run=dry_run)
            # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
            # 如需调试可见窗口，请显式传入 headless=False
            asyncio.run(app.main(), debug=False)


def post_article_toutiao(
    title,
    body,
    tags,
    account_file,
    enableTimer=False,
    videos_per_day=1,
    daily_times=None,
    start_days=0,
    dry_run=False,
    cover_path="",
    work_statements=None,
    inline_image_paths=None,
    is_draft=False,
    prepare_only=False,
):
    """今日头条图文文章发布（contentType=article）。

    cover_path: 前端 /upload 返回的文件名（位于 videoFile/），或绝对/相对路径。
    单张封面最大 20MB，建议 JPEG/PNG。
    work_statements: 作品声明（单选）。可传字符串，或仅含一项的列表，如 "引用AI" / ["引用AI"]。
    is_draft: 是否只存为头条草稿（True 时不点「发布」，靠编辑器自动保存请求
        （save=0）落进头条草稿箱，由人工复核后自行发布）。
    """
    account_paths = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    cover = None
    if cover_path:
        raw = str(cover_path).strip()
        # 兼容 "videoFile/xxx.jpg" 或仅文件名
        name_only = Path(raw.replace("\\", "/")).name
        candidates = [
            Path(raw),
            Path(BASE_DIR / "videoFile" / raw),
            Path(BASE_DIR / "videoFile" / name_only),
            Path(BASE_DIR / raw),
        ]
        for cand in candidates:
            try:
                if cand.is_file():
                    cover = str(cand.resolve())
                    break
            except Exception:
                continue
        if not cover:
            print(f"⚠️ 封面路径未找到，将跳过封面: {cover_path}", flush=True)
        else:
            size = Path(cover).stat().st_size
            if size > 20 * 1024 * 1024:
                print(f"⚠️ 封面超过 20MB（{size} bytes），将跳过: {cover}", flush=True)
                cover = None

    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)
        publish_date = publish_datetimes[0]
    else:
        publish_date = 0

    for cookie in account_paths:
        print(f"cookie文件：{cookie}", flush=True)
        print(f"文章标题：{title}", flush=True)
        print(f"正文长度：{len(body or '')}", flush=True)
        print(f"Hashtag：{tags}", flush=True)
        print(f"封面：{cover}", flush=True)
        print(f"作品声明：{work_statements}", flush=True)
        print(f"仅预览不发布：{dry_run}", flush=True)
        app = TouTiaoArticle(
            title=title,
            body=body,
            tags=tags or [],
            publish_date=publish_date,
            account_file=cookie,
            dry_run=dry_run,
            cover_path=cover,
            work_statements=work_statements,
            inline_image_paths=inline_image_paths,
            is_draft=is_draft,
            prepare_only=prepare_only,
        )
        # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
        # 如需调试可见窗口，请显式传入 headless=False
        asyncio.run(app.main(), debug=False)


def post_article_baijiahao(
    title,
    body,
    tags,
    account_file,
    enableTimer=False,
    videos_per_day=1,
    daily_times=None,
    start_days=0,
    dry_run=False,
    cover_path="",
    ai_generated=False,
    inline_image_paths=None,
    is_draft=False,
    existing_draft_url="",
    patch_existing_draft=False,
):
    """百家号图文文章发布（contentType=article）。

    Args:
        title: 文章标题（2-64字）
        body: 文章正文内容
        tags: 文章标签列表
        account_file: Cookie文件名列表
        enableTimer: 是否启用定时发布
        videos_per_day: 每天发布数量
        daily_times: 每天发布时间段
        start_days: 开始天数偏移
        dry_run: 是否仅预览不发布
        cover_path: 封面图片路径（百家号图文必填）
        ai_generated: 是否勾选「采用AI生成内容」
        is_draft: 是否只存草稿（只点「存草稿」，绝不点「发布」）
    """
    account_paths = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    cover = None
    if cover_path:
        raw = str(cover_path).strip()
        name_only = Path(raw.replace("\\", "/")).name
        candidates = [
            Path(raw),
            Path(BASE_DIR / "videoFile" / raw),
            Path(BASE_DIR / "videoFile" / name_only),
            Path(BASE_DIR / raw),
        ]
        for cand in candidates:
            try:
                if cand.is_file():
                    cover = str(cand.resolve())
                    break
            except Exception:
                continue
        if not cover:
            print(f"⚠️ 封面路径未找到: {cover_path}", flush=True)
        else:
            size = Path(cover).stat().st_size
            if size > 5 * 1024 * 1024:
                print(f"⚠️ 封面超过 5MB（{size} bytes）: {cover}", flush=True)
                cover = None

    if not cover:
        raise ValueError("百家号图文展示封面不能为空，请上传 JPEG/PNG 封面（单张最大 5MB）")

    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)
        publish_date = publish_datetimes[0]
    else:
        publish_date = 0

    for cookie in account_paths:
        print(f"🟢 百家号图文文章发布开始: 账号={cookie}, dryRun={dry_run}", flush=True)
        print(f"文章标题：{title}", flush=True)
        print(f"正文长度：{len(body or '')} 字符", flush=True)
        print(f"Hashtag：{tags}", flush=True)
        print(f"封面：{cover}", flush=True)
        app = BaiJiaHaoArticle(
            title=title,
            body=body,
            tags=tags or [],
            publish_date=publish_date,
            account_file=str(cookie),
            dry_run=dry_run,
            cover_path=cover,
            ai_generated=ai_generated,
            inline_image_paths=inline_image_paths,
            is_draft=is_draft,
            existing_draft_url=existing_draft_url,
            patch_existing_draft=patch_existing_draft,
        )
        # 百家号图文因百度安全验证机制，使用可见窗口执行以便通过验证
        # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
        # 如需调试可见窗口，请显式传入 headless=False
        asyncio.run(app.main(), debug=False)
        print(f"✅ 百家号图文文章发布流程结束", flush=True)


def post_article_sohu(
    title,
    body,
    tags,
    account_file,
    enableTimer=False,
    videos_per_day=1,
    daily_times=None,
    start_days=0,
    dry_run=False,
    cover_path="",
    info_source=None,
    cover_paths=None,
    inline_image_paths=None,
    is_draft=False,
    existing_draft_url="",
    patch_existing_draft=False,
):
    """搜狐号图文文章发布（type=8, contentType=article）。

    cover_path / cover_paths: 封面图片。可多张；单张最大 10MB；jpg/jpeg/png/gif。
    info_source: 信息来源单选。无特别声明 / 引用声明 / 包含AI创作内容 / 包含虚构创作。
    """
    account_paths = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]

    raw_covers = []
    if cover_paths:
        if isinstance(cover_paths, str):
            raw_covers = [x.strip() for x in cover_paths.split(",") if x.strip()]
        else:
            try:
                raw_covers = [str(x).strip() for x in cover_paths if str(x).strip()]
            except TypeError:
                raw_covers = [str(cover_paths).strip()] if str(cover_paths).strip() else []
    if cover_path and str(cover_path).strip():
        one = str(cover_path).strip()
        if one not in raw_covers:
            raw_covers.insert(0, one)

    resolved_covers = []
    for raw in raw_covers:
        name_only = Path(raw.replace("\\", "/")).name
        candidates = [
            Path(raw),
            Path(BASE_DIR / "videoFile" / raw),
            Path(BASE_DIR / "videoFile" / name_only),
            Path(BASE_DIR / raw),
        ]
        found = None
        for cand in candidates:
            try:
                if cand.is_file():
                    found = cand
                    break
            except Exception:
                continue
        if not found:
            print(f"⚠️ 封面路径未找到，将跳过: {raw}", flush=True)
            continue
        size = found.stat().st_size
        if size > 10 * 1024 * 1024:
            print(f"⚠️ 封面超过 10MB（{size} bytes），将跳过: {found}", flush=True)
            continue
        if found.suffix.lower() not in {".jpg", ".jpeg", ".png", ".gif"}:
            print(f"⚠️ 封面格式不支持（需 jpg/jpeg/png/gif），将跳过: {found}", flush=True)
            continue
        resolved_covers.append(str(found.resolve()))

    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)
        publish_date = publish_datetimes[0]
    else:
        publish_date = 0

    for cookie in account_paths:
        print(f"🟢 搜狐号图文文章发布开始: 账号={cookie}, dryRun={dry_run}", flush=True)
        print(f"文章标题：{title}", flush=True)
        print(f"正文长度：{len(body or '')}", flush=True)
        print(f"Hashtag：{tags}", flush=True)
        print(f"封面数量：{len(resolved_covers)} {resolved_covers}", flush=True)
        print(f"信息来源：{info_source}", flush=True)
        print(f"仅预览不发布：{dry_run}", flush=True)
        app = SoHuArticle(
            title=title,
            body=body,
            tags=tags or [],
            publish_date=publish_date,
            account_file=cookie,
            dry_run=dry_run,
            cover_path=resolved_covers[0] if resolved_covers else None,
            cover_paths=resolved_covers,
            info_source=info_source,
            inline_image_paths=inline_image_paths,
            is_draft=is_draft,
            existing_draft_url=existing_draft_url,
            patch_existing_draft=patch_existing_draft,
        )
        # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
        # 如需调试可见窗口，请显式传入 headless=False
        published_url = asyncio.run(app.main(), debug=False) or ""
        print(
            f"✅ 搜狐号图文文章发布流程结束: {published_url or '未产生公开链接'}",
            flush=True,
        )
        return published_url


def post_article_zhihu(
    title,
    body,
    tags,
    account_file,
    enableTimer=False,
    videos_per_day=1,
    daily_times=None,
    start_days=0,
    dry_run=False,
    cover_path="",
    creation_statement=None,
    is_draft=False,
    inline_image_paths=None,
):
    """知乎文章发布（type=9, contentType=article）。

    cover_path: 可选封面图片，单张最大 10MB；jpg/jpeg/png。
    creation_statement: 创作声明下拉。默认「无声明」。
    is_draft: 是否仅存为知乎官方草稿（不点击发布）。
    """
    account_paths = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]

    cover = None
    if cover_path and str(cover_path).strip():
        raw = str(cover_path).strip()
        name_only = Path(raw.replace("\\", "/")).name
        candidates = [
            Path(raw),
            Path(BASE_DIR / "videoFile" / raw),
            Path(BASE_DIR / "videoFile" / name_only),
            Path(BASE_DIR / raw),
        ]
        found = None
        for cand in candidates:
            try:
                if cand.is_file():
                    found = cand
                    break
            except Exception:
                continue
        if not found:
            print(f"⚠️ 封面路径未找到，将跳过: {raw}", flush=True)
        else:
            size = found.stat().st_size
            if size > 10 * 1024 * 1024:
                print(f"⚠️ 封面超过 10MB（{size} bytes），将跳过: {found}", flush=True)
            elif found.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
                print(f"⚠️ 封面格式不支持（需 jpg/jpeg/png），将跳过: {found}", flush=True)
            else:
                cover = str(found.resolve())

    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)
        publish_date = publish_datetimes[0]
    else:
        publish_date = 0

    for cookie in account_paths:
        print(f"🟢 知乎文章发布开始: 账号={cookie}, dryRun={dry_run}, isDraft={is_draft}", flush=True)
        print(f"文章标题：{title}", flush=True)
        print(f"正文长度：{len(body or '')}", flush=True)
        print(f"Hashtag：{tags}", flush=True)
        print(f"封面：{cover}", flush=True)
        print(f"创作声明：{creation_statement}", flush=True)
        print(f"仅预览不发布：{dry_run}", flush=True)
        print(f"保存至官方草稿箱：{is_draft}", flush=True)
        app = ZhiHuArticle(
            title=title,
            body=body,
            tags=tags or [],
            publish_date=publish_date,
            account_file=cookie,
            dry_run=dry_run,
            cover_path=cover,
            creation_statement=creation_statement,
            is_draft=is_draft,
            inline_image_paths=inline_image_paths,
        )
        # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
        # 如需调试可见窗口，请显式传入 headless=False
        published_url = asyncio.run(app.main(), debug=False) or ""
        print(f"✅ 知乎文章发布流程结束: {published_url or '未产生公开链接'}", flush=True)
        return published_url


def post_article_tieba(
    title,
    body,
    tags,
    account_file,
    fid=None,
    kw=None,
    enableTimer=False,
    videos_per_day=1,
    daily_times=None,
    start_days=0,
    dry_run=False,
    cover_path="",
    is_draft=False,
):
    """百度贴吧图文帖发布（type=10）。

    支持通过 fid（贴吧 ID）或 kw（贴吧名）指定目标贴吧；正式发布时回传 /p/ 帖子链接。

    Args:
        title: 帖子标题（≤100字）
        body: 帖子正文内容
        tags: 帖子标签列表（贴吧暂不使用，保留兼容）
        account_file: Cookie文件名列表
        fid: 目标贴吧 ID（优先）
        kw: 目标贴吧名（fid 为空时使用）
        cover_path: 可选封面图片路径
        dry_run: 是否仅预览不发布
        is_draft: 是否仅存草稿（True 时点击「暂存/存草稿」而非「发布」）
    """
    account_paths = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]

    cover = None
    if cover_path and str(cover_path).strip():
        raw = str(cover_path).strip()
        name_only = Path(raw.replace("\\", "/")).name
        candidates = [
            Path(raw),
            Path(BASE_DIR / "videoFile" / raw),
            Path(BASE_DIR / "videoFile" / name_only),
            Path(BASE_DIR / raw),
        ]
        found = None
        for cand in candidates:
            try:
                if cand.is_file():
                    found = cand
                    break
            except Exception:
                continue
        if not found:
            print(f"⚠️ 封面路径未找到，将跳过: {raw}", flush=True)
        else:
            size = found.stat().st_size
            if size > 10 * 1024 * 1024:
                print(f"⚠️ 封面超过 10MB（{size} bytes），将跳过: {found}", flush=True)
            elif found.suffix.lower() not in {".jpg", ".jpeg", ".png", ".gif"}:
                print(f"⚠️ 封面格式不支持（需 jpg/jpeg/png/gif），将跳过: {found}", flush=True)
            else:
                cover = str(found.resolve())

    if not fid and not kw:
        raise ValueError("百度贴吧发帖必须指定 fid（贴吧 ID）或 kw（贴吧名）")

    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)
        publish_date = publish_datetimes[0]
    else:
        publish_date = 0

    for cookie in account_paths:
        print(f"🟢 百度贴吧图文帖发布开始: 账号={cookie}, fid={fid}, kw={kw}, dryRun={dry_run}, isDraft={is_draft}", flush=True)
        print(f"帖子标题：{title}", flush=True)
        print(f"正文长度：{len(body or '')}", flush=True)
        print(f"Hashtag：{tags}", flush=True)
        print(f"封面：{cover}", flush=True)
        print(f"仅预览不发布：{dry_run}", flush=True)
        print(f"保存至贴吧暂存箱：{is_draft}", flush=True)
        app = TiebaPost(
            title=title,
            body=body,
            tags=tags or [],
            publish_date=publish_date,
            account_file=str(cookie),
            fid=fid,
            kw=kw,
            dry_run=dry_run,
            cover_path=cover,
            is_draft=is_draft,
        )
        # dry_run 默认也使用 headless 模式（LOCAL_CHROME_HEADLESS=True），不弹窗
        # 如需调试可见窗口，请显式传入 headless=False
        post_url = asyncio.run(app.main(), debug=False)
        print(f"✅ 百度贴吧图文帖发布流程结束: {post_url or '未产生公开链接'}", flush=True)
        return post_url


def _build_bilibili_creation_extra_fields(creation_statement):
    """构建 biliup --extra-fields JSON。creation_statement 为 B 站创作声明 id。"""
    if creation_statement is None or creation_statement == "":
        return None
    try:
        statement_id = int(creation_statement)
    except (TypeError, ValueError):
        return None
    # 合法 id：-1 无需标注；1 AI；2 虚构演绎；3 营销；4 个人观点
    if statement_id not in (-1, 1, 2, 3, 4):
        print(f"⚠️ 忽略非法创作声明 id: {statement_id}", flush=True)
        return None
    import json
    return json.dumps({"creation_statement": {"id": statement_id}}, ensure_ascii=False, separators=(",", ":"))


def post_video_bilibili(title, files, tags, account_file, category=None, enableTimer=False, videos_per_day=1, daily_times=None, start_days=0, dry_run=False, creation_statement=None):
    """通过biliup CLI发布Bilibili视频

    creation_statement: B站创作声明 id
      -1 内容无需标注
       1 含 AI 生成内容
       2 含虚构演绎内容
       3 内容含营销信息
       4 个人观点，仅供参考
      None 不传（不声明）
    """
    account_file_paths = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    files = [Path(BASE_DIR / "videoFile" / file) for file in files]
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(len(files), videos_per_day, daily_times, start_days)
    else:
        publish_datetimes = [0 for i in range(len(files))]
    # Bilibili分区ID，默认21（日常）
    # 注意：Web 发布页的 category 目前只表示视频号原创，B站这里通常会落到默认 21
    tid = int(category) if category else 21
    extra_fields = _build_bilibili_creation_extra_fields(creation_statement)
    print(
        f"🎬 开始B站发布: files={len(files)}, accounts={len(account_file_paths)}, "
        f"tid={tid}, dry_run={dry_run}, creation_statement={creation_statement}",
        flush=True,
    )
    for index, file in enumerate(files):
        for cookie_file in account_file_paths:
            print(f"文件路径{str(file)}", flush=True)
            print(f"视频文件名：{file}", flush=True)
            print(f"cookie文件：{cookie_file}", flush=True)
            print(f"标题：{title}", flush=True)
            print(f"Hashtag：{tags}", flush=True)
            print(f"创作声明：{creation_statement}", flush=True)
            print(f"仅预览不发布：{dry_run}", flush=True)
            if not file.exists():
                raise FileNotFoundError(f"视频文件不存在: {file}")
            if not cookie_file.exists():
                raise FileNotFoundError(f"B站 cookie 文件不存在: {cookie_file}")
            if dry_run:
                print("🛑 【仅预览不发布】B站走 biliup CLI，无浏览器可预览，已跳过实际上传", flush=True)
                continue
            arguments = [
                "-u", str(cookie_file),
                "upload", str(file),
                "--title", title,
                "--desc", title,
                "--tid", str(tid),
                "--copyright", "1",
            ]
            if tags:
                arguments.extend(["--tag", ",".join(tags)])
            if publish_datetimes[index] != 0:
                import datetime
                if isinstance(publish_datetimes[index], datetime.datetime):
                    dtime = str(int(publish_datetimes[index].timestamp()))
                else:
                    dtime = str(int(publish_datetimes[index]))
                arguments.extend(["--dtime", dtime])
            if extra_fields:
                arguments.extend(["--extra-fields", extra_fields])
            print(f"🚀 调用 biliup: {' '.join(arguments)}", flush=True)
            result = run_biliup_command(arguments)
            stdout_text = (result.stdout or "").strip()
            stderr_text = (result.stderr or "").strip()
            if stdout_text:
                print(f"[biliup stdout]\n{stdout_text}", flush=True)
            if stderr_text:
                print(f"[biliup stderr]\n{stderr_text}", flush=True)
            if result.returncode != 0:
                error_msg = stderr_text or stdout_text
                print(f"❌ Bilibili上传失败 (code={result.returncode}): {error_msg}", flush=True)
                raise RuntimeError(error_msg or "Bilibili upload failed")
            print("✅ Bilibili上传成功", flush=True)


def _resolve_cover_helper(cover_path):
    if not cover_path or not str(cover_path).strip():
        return None
    raw = str(cover_path).strip()
    name_only = Path(raw.replace("\\", "/")).name
    candidates = [
        Path(raw),
        Path(BASE_DIR / "videoFile" / raw),
        Path(BASE_DIR / "videoFile" / name_only),
        Path(BASE_DIR / raw),
    ]
    for cand in candidates:
        try:
            if cand.is_file():
                return str(cand.resolve())
        except Exception:
            continue
    return None


def post_article_weibo(title, body, tags, account_file, enableTimer=False, videos_per_day=1, daily_times=None, start_days=0, dry_run=False, cover_path="", is_draft=False, file_list=None):
    account_paths = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    cover = _resolve_cover_helper(cover_path)
    publish_date = 0
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)
        publish_date = publish_datetimes[0]

    results = []
    for cookie in account_paths:
        print(f"🟢 微博发布开始: 账号={cookie}, dryRun={dry_run}, isDraft={is_draft}", flush=True)
        app = WeiboPost(
            title=title,
            body=body,
            tags=tags or [],
            publish_date=publish_date,
            account_file=str(cookie),
            dry_run=dry_run,
            cover_path=cover,
            is_draft=is_draft,
            file_list=file_list,
        )
        if dry_run:
            app.headless = False
        post_url = asyncio.run(app.main(), debug=False)
        results.append(post_url)
        print(f"✅ 微博发布流程结束: {post_url}", flush=True)
    return results[0] if results else ""


def post_article_wechat_mp(title, body, tags, account_file, enableTimer=False, videos_per_day=1, daily_times=None, start_days=0, dry_run=False, cover_path="", is_draft=True, file_list=None, existing_draft_title="", replacement_title="", inline_image_anchors=None, ai_declare=True):
    account_paths = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    cover = _resolve_cover_helper(cover_path)
    # 后台旧调用可能只给了封面、没给 file_list；公众号保存前图文闸门要求正文图。
    # file_list 里的图片名也需按 videoFile 目录解析成绝对路径，再把已解析封面
    # 补作正文图来源，绝不放行「无图草稿」。
    effective_inline = []
    for item in file_list or []:
        resolved = _resolve_cover_helper(item)
        if resolved and resolved not in effective_inline:
            effective_inline.append(resolved)
    # 封面不进入正文图列表：正文图必须与配图锚点一一对应。
    # 公众号只能「从正文选择」设封面，由上传器临时把封面插入正文、设完再删。
    if not effective_inline and cover:
        effective_inline = [cover]
    publish_date = 0
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)
        publish_date = publish_datetimes[0]

    for cookie in account_paths:
        print(f"🟢 微信公众号图文草稿发布开始: 账号={cookie}, dryRun={dry_run}, isDraft={is_draft}", flush=True)
        app = WechatMpPost(
            title=title,
            body=body,
            tags=tags or [],
            publish_date=publish_date,
            account_file=str(cookie),
            dry_run=dry_run,
            cover_path=cover,
            is_draft=is_draft,
            file_list=effective_inline,
            existing_draft_title=existing_draft_title,
            replacement_title=replacement_title,
            inline_image_anchors=inline_image_anchors,
            ai_declare=ai_declare,
        )
        # 公众号上传器内部已强制无头（系统 Chrome + 二维码截图落盘），
        # 这里不能再把 headless 改回 False，否则会弹出可见浏览器。
        asyncio.run(app.main(), debug=False)
        print("✅ 微信公众号发布流程结束", flush=True)


def post_article_wangyi(title, body, tags, account_file, enableTimer=False, videos_per_day=1, daily_times=None, start_days=0, dry_run=False, cover_path="", is_draft=False, file_list=None):
    account_paths = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    cover = _resolve_cover_helper(cover_path)
    publish_date = 0
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)
        publish_date = publish_datetimes[0]

    for cookie in account_paths:
        print(f"🟢 网易号文章发布开始: 账号={cookie}, dryRun={dry_run}, isDraft={is_draft}", flush=True)
        app = WangyiPost(
            title=title,
            body=body,
            tags=tags or [],
            publish_date=publish_date,
            account_file=str(cookie),
            dry_run=dry_run,
            cover_path=cover,
            is_draft=is_draft,
            file_list=file_list,
        )
        if dry_run:
            app.headless = False
        asyncio.run(app.main(), debug=False)
        print("✅ 网易号发布流程结束", flush=True)


def post_article_dayu(title, body, tags, account_file, enableTimer=False, videos_per_day=1, daily_times=None, start_days=0, dry_run=False, cover_path="", is_draft=False, file_list=None, existing_draft_url="", patch_existing_draft=False, prepare_only=False):
    account_paths = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    cover = _resolve_cover_helper(cover_path)
    publish_date = 0
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)
        publish_date = publish_datetimes[0]

    for cookie in account_paths:
        print(f"🟢 大鱼号文章发布开始: 账号={cookie}, dryRun={dry_run}, isDraft={is_draft}", flush=True)
        app = DayuPost(
            title=title,
            body=body,
            tags=tags or [],
            publish_date=publish_date,
            account_file=str(cookie),
            dry_run=dry_run,
            cover_path=cover,
            is_draft=is_draft,
            file_list=file_list,
            existing_draft_url=existing_draft_url,
            patch_existing_draft=patch_existing_draft,
            prepare_only=prepare_only,
        )
        if dry_run:
            app.headless = False
        published_url = asyncio.run(app.main(), debug=False) or ""
        print(
            f"✅ 大鱼号发布流程结束: {published_url or '未产生公开链接'}",
            flush=True,
        )
        return published_url


def post_article_qiehao(title, body, tags, account_file, enableTimer=False, videos_per_day=1, daily_times=None, start_days=0, dry_run=False, cover_path="", is_draft=False, file_list=None):
    account_paths = [Path(BASE_DIR / "cookiesFile" / file) for file in account_file]
    cover = _resolve_cover_helper(cover_path)
    publish_date = 0
    if enableTimer:
        publish_datetimes = generate_schedule_time_next_day(1, videos_per_day, daily_times, start_days)
        publish_date = publish_datetimes[0]

    for cookie in account_paths:
        print(f"🟢 企鹅号文章发布开始: 账号={cookie}, dryRun={dry_run}, isDraft={is_draft}", flush=True)
        app = QiehaoPost(
            title=title,
            body=body,
            tags=tags or [],
            publish_date=publish_date,
            account_file=str(cookie),
            dry_run=dry_run,
            cover_path=cover,
            is_draft=is_draft,
            file_list=file_list,
        )
        if dry_run:
            app.headless = False
        published_url = asyncio.run(app.main(), debug=False) or ""
        print(
            f"✅ 企鹅号发布流程结束: {published_url or '未产生公开链接'}",
            flush=True,
        )
        return published_url



# post_video("333",["demo.mp4"],"d","d")
# post_video_DouYin("333",["demo.mp4"],"d","d")
