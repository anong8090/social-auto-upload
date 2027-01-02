# 视频线执行细则（短视频）

> 总纲与阻断红线见根目录 [AGENTS.md](../../AGENTS.md)。本文件承载视频线（`content_line=video`）的定位、平台、目录与发布规范；生产方法正本见 [docs/video/VIDEO_PRODUCTION_WORKFLOW.md](../video/VIDEO_PRODUCTION_WORKFLOW.md)，技能 `video-shortform`。

## 一、 定位与隔离

- **内容线**：`video`（别名 `short-video`），物料根目录 `河狸云_短视频物料包/`（`content_lines.json` 的 `video.material_root`）。
- **形态**：个人 IP 短视频（真人口播 + 实拍 + AI 视频素材 + 代码动效，方法见生产工作流）。
- **与另两条线隔离**：不进通用宣发随机池、不回填通用线飞书台账、不复用通用线母本与配图；与个人 IP 图文线共用个人 IP 口径（不提 `蓝枢 / 意枢 / 知枢 / 瑞信` 等品牌与公司词，由 `video.forbidden_brand_terms` 硬拦）。
- **平台池（声明式，`video.daily_reconcile.platforms`）**：视频号 (`2`)、抖音 (`3`)、快手 (`4`)、B站 (`6`)。
- **每日配额**：`daily_target=1`，每天 1 条封顶（`--record-published` 达到上限拒绝继续记录；默认模式提示配额已满）。
- **AI 声明**：视频线使用 AI 视频素材与代码动效，`video.ai_declare=true`，各平台发布时按提示勾选「含 AI 生成内容」声明并回读确认。
- **标题上限（`video.daily_reconcile.title_limits`）**：视频号/抖音/快手 30 字，B站 80 字；预检按所选平台逐项校验。
- **合规**：标题/简介/标签统一扫 `preflight.STATIC_BANNED_WORDS` 零容忍词、`preflight.absolute_first_hits` 绝对化「第一」、`video.extra_banned_terms` 与 `video.forbidden_brand_terms`。

## 二、 期数目录规范

```
河狸云_短视频物料包/
└── <期数>_<主题>/            # 如 01_AI建单怎么做
    ├── 脚本.md              # 必需；首行 `# 标题`，正文为口播稿 + 分镜表（每段标注画面类型：真人口播/实拍/AI视频素材/代码动效）
    ├── 成片.mp4             # 必需（也支持 成片.mov）；9:16 或 16:9，其他比例预检告警
    ├── 封面.png             # 必需（也支持 jpg/jpeg/webp）
    └── 发布说明.md           # 可选；`# 标题` 可覆盖脚本标题，单独一行 `标签：a, b` 作标签，其余正文作简介
```

## 三、 入口与流程

```bash
# 1) 离线预检（不读不写数据库、不发布）：文件齐全、标题字数、合规扫描、成片时长/分辨率
omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1 --check-only
# 指定单期目录或只校验部分平台
omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1 \
  --dir "河狸云_短视频物料包/01_AI建单怎么做" --platforms 2,3 --check-only

# 2) 输出逐平台待发信息（标题/简介/标签/成片/封面/AI 声明/回填命令）+ 当日配额核对
omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1

# 3) ego-browser 逐平台填写并直接发布 → 回平台内容管理页按标题回读核验（见技能 video-shortform）

# 4) 发布后回填本地 publish_history（content_line=video, content_type=video）
omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1 \
  --record-published --platforms 3 --url "https://www.douyin.com/video/..."
```

- `publish_episode.py` 对 `--content-line video` 直接报错，视频线只走 `publish_video.py`。
- 同「期数 + 平台」已有已发布记录时 `--record-published` 跳过，不重复写入。
- `--record-published` 只写本地 SQLite `publish_history`，不写飞书台账；`--platforms` 必须明确指定，不能是 `auto`。

## 四、 浏览器发布与回读

- 浏览器只用 `ego-browser`，不启动 Playwright/Chromium；本仓库脚本只做离线预检与记录回填。
- 每个平台按 `publish_video.py` 输出的待发信息填写：上传成片与封面、填标题/简介/标签、按提示处理 AI 声明，**点「发布」直接公开**（不存草稿）。
- 发布后必须回平台内容管理页/公开页按标题回读核验，并确认「已发布 / 审核中」等非草稿状态；未命中必须报错，不得凭 toast/截图宣称成功。
- 公开链接与状态按台账规则用 `--record-published --url` 回填。
- **评论区互动回复**：视频号/抖音/快手/B站评论区统一遵循 [跨平台评论与互动回复通用细则](reply-engagement.md)（直咬原话去客服帽、带战壕细节/小自嘲、废除句尾强制反问、同平台连续回复间隔 ≥60~120s、单批 ≤3~5 条、零导流防风控）。
