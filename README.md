# 自媒体发布平台 —— 多内容线自动化生产与发布

本项目是一个**自媒体发布平台**，不绑定单一品牌或主体：账号管理、内容生产规范、多平台发布与台账回填这些通用能力都在这里；**内容线有三条：通用宣发内容（瑞信河狸云全产品，含官网全部模块与本机在研功能）、个人 IP 图文内容（小红书/微信公众号/X）与视频线（个人 IP 短视频：视频号/抖音/快手/B站）**；蓝枢、意枢、知枢只是河狸云的产品与素材归属标记，不是内容线。内容可以是河狸云的，也可以是其它品牌、客户或主题，各自按自己的选题、母本和配图规范生产，共用同一套分发引擎。

技术上集成了开源自媒体分发引擎 **OmniPost** 与面向 AI Agent（如 Antigravity、Cursor、Windsurf、Claude Code 等）的自动化流水线规范（[AGENTS.md](AGENTS.md)）。当前文档主要覆盖通用宣发主线的「一稿五投」流程：**1 个选题生成双版本文案 + 3 张 `16:9` 专版横图，并从可用平台池中随机抽取 4 个平台 + 随机 1 个贴吧（每天共 5 篇封顶）生成待发包，由 `ego-browser` 填完直接发布、回填飞书台账**；个人 IP 内容线（小红书、微信公众号、X）的口径与发布规则见 [docs/rules/personal-ip.md](docs/rules/personal-ip.md)；视频线（短视频）见 [docs/rules/video.md](docs/rules/video.md) 与生产方法正本 [docs/video/VIDEO_PRODUCTION_WORKFLOW.md](docs/video/VIDEO_PRODUCTION_WORKFLOW.md)。

> **现行口径（与 AGENTS.md 一致，2026-12 更新）**
> - **Ego 浏览器直接发布 + 回读核验**：`publish_episode.py` 默认 `--browser-backend ego` 离线生成待发内容包（自动剥离 `[[插图N]]` 并附锚点提示），由 `ego-browser` 填入各平台后台并直接点「发布 / 发表」（今日头条为「预览并发布」），再回内容管理页/公开页按标题回读核验「已发布 / 审核中」；`publish_episode.py` 的 `--publish` 只约束其 legacy 自动上传路径，日常 ego 填发一律直接公开。发布前必跑 `--check-only` 与 [REVIEW.md](REVIEW.md) 闸门。
> - **随机 4 平台 + 随机 1 贴吧 = 5 篇封顶**：每期从有效账号池（百家号、今日头条、搜狐号、知乎、微博、网易号、大鱼号、企鹅号）随机抽 4 个平台，再从 `tieba_candidate_bars` 随机抽 1 个贴吧，每天共 5 篇封顶。
> - **小红书与微信公众号仅走个人 IP 线**：不进通用随机池、不占通用线飞书台账槽；个人 IP 线走 `publish_ai_share.py` / `publish_ai_share_longform.py` / `x_thread_prepare.py`。
> - **统一发布与回填入口**：日常出包与发后一键落库/台账回填（`--record-published`）统一走 `omnipost/scripts/publish_episode.py`；历史根目录一次性脚本已全部清零。
> - **视频线（短视频，2026-12-29 新增）**：物料根 `河狸云_短视频物料包/<期数>_<主题>/`（`脚本.md` + `成片.mp4` + `封面.png` + 可选 `发布说明.md`），平台池 视频号/抖音/快手/B站，每天 1 条封顶；统一走 `omnipost/scripts/publish_video.py`（离线预检 / 待发信息 / `--record-published` 写本地库），浏览器填写与发布走 `ego-browser` 并回读核验。

---

## 目录结构

```
market_for_team/
├── AGENTS.md                  # 🌟 最高执行准则：AI Agent 每次必读的核心生产与合规总纲
├── REVIEW.md                  # ✅ 发布闸门：发布前合规自检与代码变更自查清单
├── README.md                  # 📖 新人同事上手指引（本文件）
├── docs/                      # 📚 仓库文档：执行细则、仓库结构、自动化路线、个人 IP 规范与台账
│   ├── rules/                 # 📏 三线执行细则（general-publish.md / personal-ip.md / video.md）
│   ├── video/                 # 🎬 视频线生产方法正本（AI + 代码动效工作流）
│   ├── 仓库结构.md             # 🗂️ 目录职责与新增文件放置规则
│   ├── AUTOMATION_ROADMAP.md  # 🧭 预检、合规、巡检、失败分类总纲与现状
│   └── personal-ip/           # ✍️ 个人 IP 独立线：框架、Runbook、选题与序列台账、配图规范
├── setup.command / setup.bat  # 🛠️ 一键初始化运行环境（创建 Python venv 并安装依赖）
├── start.command / start.bat  # 🚀 一键启动本地 OmniPost 控制台面板
├── stop.command / stop.bat    # 🛑 一键关闭后台面板进程
├── omnipost/                  # ⚙️ 分发引擎核心（后台 API、数据库、单测与自动化脚本）
│   ├── myUtils/content_lines.json   # 🧩 内容线配置：三线隔离、品牌资产、贴吧候选池与每日对账目标
│   ├── scripts/publish_episode.py   # 📣 通用线统一入口：合规预检 → 随机 4 台 + 1 贴吧出包 → --record-published 落库回填
│   ├── scripts/publish_video.py     # 🎬 视频线统一入口：短视频离线预检 → 待发信息 → --record-published 写本地库
│   └── scripts/run_daily_preflight.py # 🔔 08:30 每日双线对账与账号容量巡检（全绿静默、异常飞书告警）
├── logs/                      # 🖼️ 发布核验截图与运行日志
├── 河狸云_通用宣发物料包/    # 🎨 品牌标准资产、正版 Logo、实机截图、文案合集与个人 IP 素材目录
├── 河狸云_短视频物料包/      # 🎬 视频线期数目录（<期数>_<主题>/ 脚本、成片、封面、发布说明）
└── 飞书文档_通用宣发使用指南.md  # 📘 飞书版使用指南
```

目录职责与「新文件放哪」的判定规则见 [docs/仓库结构.md](docs/仓库结构.md)。

---

## 一、 新人同事极速上手（3 步走）

### 步骤 1：一键初始化运行环境
在 macOS 访达（Finder）中直接**双击运行 `setup.command`**（Windows 用 `setup.bat`）：
> 该脚本会自动创建 `omnipost/.venv` 虚拟环境、安装 Python 依赖库并下载 Chromium 浏览器内核。

### 步骤 2：启动控制台并绑定账号
双击运行 **`start.command`**，系统将自动拉起服务并在浏览器中打开控制台：
- 控制台地址：`http://localhost:5173`
- 进到左侧 **「账号管理」** 页面登记平台账号，并在日常 `ego-browser` 中保持各创作后台登录态：
  - **通用宣发随机池**：**百家号** (`type=5`)、**今日头条** (`type=7`)、**搜狐号** (`type=8`)、**知乎** (`type=9`)、**微博** (`type=11`)、**大鱼号** (`type=14`)、**企鹅号** (`type=15`)、**网易号** (`type=13`，未绑号时自动跳过)，以及每日随机 1 个 **百度贴吧** (`type=10`)
  - **个人 IP 专属线**：**小红书** (`type=1`)、**微信公众号** (`type=12`)、**X**（均不进通用随机池）
  - **视频线专属**：**视频号** (`type=2`)、**抖音** (`type=3`)、**快手** (`type=4`)、**B站** (`type=6`)，每天 1 条封顶
- 账号启用状态以本地数据库 `user_info` 表（`status=1`）为准；每日 `08:30` 定时任务 `run_daily_preflight.py` 会自动核对双线对账与已绑候选池容量。

### 步骤 3：让您的 AI Agent 接管内容生产
将下方话术复制给您的 AI Agent（推荐 Antigravity / Cursor / Windsurf / Claude Code），给出选题即可全自动一步到位生产发布。

---

## 二、 复制给 AI Agent 的执行话术

请直接复制以下内容发送给您的 AI Agent：

```markdown
请首先读取当前项目根目录下的 `AGENTS.md` 与 `REVIEW.md`。本项目是自媒体发布平台，内容线有通用宣发、个人 IP 图文与视频线三条；本次按通用宣发「一稿五投」流程执行。现行模式为：通用内容经 `ego-browser` 填完直接点「发布 / 发表」（今日头条为「预览并发布」）并回读核验。

我的目标是针对我给出的选题，采用「全自动一步到位」模式：
1. 严格按照 AGENTS.md 与 docs/rules/general-publish.md 规范撰写双版本正文（动态短图文 300~500字 + 长文平台通用精炼文 800~1100字），并为各平台定制专属合规标题与标签（注意各平台标题字数红线，杜绝任何违规词，勾选对应 AI 声明）；
2. 生成 3 张 `16:9`（1920×1080）专版横图（01 头图封面 + 02/03 内文图），必须使用品牌标准资产目录下的正版河狸云 Logo 与真实产品截图，严禁 AI 假 Logo 与文字乱码框；
3. 先跑 `omnipost/.venv/bin/python omnipost/scripts/publish_episode.py --episode <期数> --check-only` 过离线合规闸门，再生成「随机 4 个平台 + 随机 1 个贴吧」待发包（小红书与公众号不进通用随机池），使用 `ego-browser` 按锚点逐段插图填稿并直接点发布，回内容管理页/公开页按标题回读核验；
4. 已公开平台通过 `publish_episode.py --episode <期数> --record-published --platforms <type> --url "<公开链接>"` 一键写入本地 OmniPost 数据库（`publish_history`）并回填飞书每日动作台账（含双端回读校验）；
5. 最终输出本期 5 个平台名单、公开链接或审核中状态、核验截图路径与台账回填结果。

请先执行 `omnipost/.venv/bin/python omnipost/scripts/run_daily_preflight.py --dry-run` 检查当前账号池与台账状态并向我汇报，确认无误后我将提供接下来的核心选题。
```

---

## 三、 日常发布与运营节奏

1. **每天 5 篇封顶（4+1）**：Agent 全自动完成双母本、3 张 `16:9` 配图、离线合规预检、随机 4 平台 + 随机 1 贴吧出包与 `ego-browser` 填发/回填；ego 填完直接发布并回读核验。
2. **核对入口**：本地面板 `http://localhost:5173/#/publish-history` 查看当期 5 个平台的发布记录与链接；飞书「GEO 每日动作台账」核对链接回填与完成数。发布失败的平台按汇报如实处理，不虚报。
3. **关闭服务**：不再使用时，双击运行 **`stop.command`** 即可安全退出所有后台进程。
