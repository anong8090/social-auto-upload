# 自媒体发布平台 —— 核心规范与执行总纲 (AGENTS.md)

> **平台定位**：本仓库是通用自媒体发布平台。**2026-12-23 用户定版只有两条内容线，2026-12-29 新增第三条视频线**——
> 1. **通用宣发内容**（瑞信河狸云全产品公开宣发，含官网 https://www.ricent.com/ 全部模块与本机在研功能）；
> 2. **个人 IP 内容**（小红书、微信公众号、X 图文）；
> 3. **视频线**（个人 IP 短视频：视频号/抖音/快手/B站，每天 1 条封顶，走 `publish_video.py`）。
>
> 蓝枢、意枢、知枢只是河狸云的产品/素材归属标记，不是内容线，也不限定通用宣发选题范围。差异集中在 [omnipost/myUtils/content_lines.json](omnipost/myUtils/content_lines.json)（`lines` 为 `general`[兼容别名 `lanxu`]、`personal` 与 `video`[别名 `short-video`]；`yishu`/`zhishu` 在 `product_markers` 段兼容第 39~48 期旧目录）。历史记录与 `NULL` 值已统一回填为 `general`。物料包目录为 `河狸云_通用宣发物料包/`，视频线为 `河狸云_短视频物料包/`。
>
> **最高优先级准则**：本文件是总纲（精简防截断），新会话先读本文件，按任务加载对应细则：
> - 通用宣发细则：[docs/rules/general-publish.md](docs/rules/general-publish.md) · 技能 `general-publish`
> - 个人 IP 细则：[docs/rules/personal-ip.md](docs/rules/personal-ip.md) · 技能 `personal-ip-ai-content` · 框架正本 [docs/personal-ip/PERSONAL_IP_FRAMEWORK.md](docs/personal-ip/PERSONAL_IP_FRAMEWORK.md)
> - 视频线细则：[docs/rules/video.md](docs/rules/video.md) · 技能 `video-shortform` · 生产方法正本 [docs/video/VIDEO_PRODUCTION_WORKFLOW.md](docs/video/VIDEO_PRODUCTION_WORKFLOW.md)
> - 跨平台评论与互动回复细则：[docs/rules/reply-engagement.md](docs/rules/reply-engagement.md)（三条线全平台评论区通用：说人话五铁律 + ≥60~120s 防风控间隔）
> - 平台排障与 DEAD ENDS：[docs/平台排障与实测记录.md](docs/平台排障与实测记录.md)
> - 发布前闸门：[REVIEW.md](REVIEW.md)
>
> 技能与本文件或代码冲突时，以本文件和当前代码为准，并回写技能。

---

## 一、 核心红线（三条线通用）

1. **三条线彻底隔离**：
   - 通用宣发：**随机 4 平台 + 随机 1 贴吧 = 每天 5 篇封顶**（2026-12-25 用户定版；`AUTO_PUBLISHABLE_PLATFORMS = (5, 7, 8, 9, 11, 13, 14, 15)`，贴吧候选见 `content_lines.json` 的 `tieba_candidate_bars`，不要误用 `preflight.DEFAULT_POOL` 账户巡检全集）。显式 `--platforms` 同受配额约束，发满 5 篇返回 0。
   - 小红书 (`1`) 账号已恢复、`BANNED_PLATFORMS` 已清空，但**仅个人 IP 线**，不进通用随机池。
   - 微信公众号 (`12`) `MAINLINE_FORBIDDEN_PLATFORMS[12]` 硬拦截，**仅个人 IP 线**。
   - 个人 IP 线不进通用随机池、不回填通用线飞书台账、不复用主线母本与配图。
   - 视频线 (`video`，别名 `short-video`) 独立于另两条线：物料根 `河狸云_短视频物料包/`，平台池 视频号 (`2`) / 抖音 (`3`) / 快手 (`4`) / B站 (`6`)，**每天 1 条封顶**（`video.daily_target=1`），只走 `publish_video.py`（`publish_episode.py` 拒绝 `--content-line video`），不回填通用线飞书台账；个人 IP 口径（不提 `蓝枢/意枢/知枢/瑞信` 等品牌与公司词），`video.ai_declare=true` 按提示勾选「含 AI 生成内容」声明并回读确认。细则见 [docs/rules/video.md](docs/rules/video.md)。
2. **口径边界**：官网已公开口径据实表述；本机在研功能标明在研方向，不把规划写成上线，不编造效果数字，不引用客户名、内部数据或未授权截图。
3. **ego 操作通用内容一律直接发布 + 回读核验（2026-12-28 用户定版）**：
   - 凡通用线通过 `ego-browser` 填写的内容，一律点「发布 / 发表」直接公开，不再走存草稿；`publish_episode.py` 默认 `draft=True` 仅约束其自身 legacy 自动上传路径，ego 手动填发不受此限。微博 (`11`)、贴吧 (`10`)、知乎 (`9`，草稿仅存本地)、今日头条 (`7`，2026-12-29 起) 均直接发布；头条点「预览并发布」并回读内容管理页。
   - 个人 IP `publish_ai_share*.py` 不提供 `--publish`，传入发布意图参数直接退出；个人 IP 的 X 仍按第 8 条当次确认。
   - 直接发布后必须回平台内容管理页/公开页按标题回读核验（并确认「已发布 / 审核中」等非草稿状态），未命中必须抛错，不得凭 toast/截图宣称成功；公开链接或待审核状态按台账规则回填。
4. **禁止重复发布**：同内容线同「期数 + 平台」已有记录不得普通重发；今日头条 (`7`) `REPUBLISH_FORBIDDEN_PLATFORMS` 连 `--force` 也拦，须确认未发布后用 `--force-retry-failed`。
5. **浏览器只用 ego**：`publish_episode.py` 默认 `--browser-backend ego`，只离线生成待发内容包，不启动 Playwright/Chromium；实际填写/发布走 `ego-browser`。legacy 后端仅作显式回退，日常发布禁用。
6. **零容忍禁用词**：真源在 `omnipost/myUtils/preflight.py:STATIC_BANNED_WORDS`（禁免费试用/导流词、外部网址与联系方式、绝对化用语；`第一` 仅由 `absolute_first_hits()` 拦绝对化语境）。
7. **今日头条 (`7`) 关键约束**：2026-12-22 回通用随机池；**2026-12-29 用户定版：与其它通用平台一致，ego 填完直接点「预览并发布」并回内容管理页按标题回读核验**（不再默认代填；`--toutiao-prepare-only` 仅显式要求人工点发布时用；历史 `save=0` 存草稿仍可能被 `7050` 拒绝，仅影响 legacy 草稿路径，不影响直接投稿）；`save=1` 是直接投稿绝不可改写；正文只能放 **1 张内文图**；禁对正文全选+删除（`code=4017`）；历史 `7050` 阻塞与排除清单见 [docs/平台排障与实测记录.md](docs/平台排障与实测记录.md)。
8. **个人 IP / X / 公众号硬红线**：
   - **个人 IP 定位（2027-01-02 用户定版减量提质）**：小红书/公众号/X 用于**打造个人 IP**，**比通用宣发主线更精炼**，且**不得重复发布通用宣发内容**；摒弃机械日更刷屏（发稿日单日上限仍**每天只发一条**短稿），周频统一按 `content_lines.json` 的 `personal.operating_report` 控频（小红书每周 2~3 篇且间隔 ≥48h、公众号每周 2 篇精品长文、X 每天人工手写 2~3 条热帖真话回复 + 每周 1~2 篇原生长文）。
   - **不勾选 AI 生成声明（2026-12-25 用户定版）**：个人 IP 线（小红书、微信公众号、X）一律**不勾选**「含 AI 生成/合成内容」声明（由 `content_lines.json` 的 `personal.ai_declare=false` 统一驱动）；通用宣发主线仍按各平台原规则不变。
   - **小红书必勾原创且关闭正文复制（2026-12-27 用户定版）**：小红书笔记一律开启「**原创声明**」并关闭「**允许正文复制**」（由 `content_lines.json` 的 `personal.xhs_original_declare=true`、`personal.xhs_allow_copy=false` 统一驱动，脚本、桥接扩展与 `ego-browser` 填发/编辑均须遵循并回读核验）。
   - **X Thread / 短帖当次确认**：compose 可一次加多帖、可存草稿、可排程。图片描述只写这张图表达什么。填完停预览；用户对该帖当次明确说「发布/可以发」才点「全部发帖」或排程确认。授权不顺延。细则见 [docs/rules/personal-ip.md](docs/rules/personal-ip.md)。
   - **X 文章说明文字必填**：概括全文判断/机制/结论，上限 256，禁品牌/公众号/外链；先过 `x_article_caption_check.py`。
   - **反垃圾与跨平台回复红线（2026-12-27 定版，2027-01-02 升级全平台通用并隔离 X Grok Bot）**：不自动点赞；原创 Thread / 短帖 / X 文章 / 引用转发仍须当次确认。**本仓定时/自动回复已彻底废止**（三条定时任务已全部删除）；**X (`@Mason8090`) 日常评论与回复现由外部 `Grok Bot` 托管运行，本机 Agent 日常巡检/回评默认跳过 X（只回微信公众号与小红书），严禁重复回帖**；若用户当次明确点名在 X 人工补回某帖，发前必查 `https://x.com/Mason8090/with_replies` 确认未回（禁只看 `/status/<id>` 详情页，防折叠漏检撞车）。其余平台只保留人工少量对口互动（或当次明确授权定制回复），不设配额、不批量、不连发（**同平台连续回复间隔 ≥60~120s、单批 ≤3~5 条、禁翻 5 天以上旧评刷屏**）；文案严守「直咬原话去捧场帽 + 带战壕细节/小自嘲 + 废除句尾强制反问 + 零符号装甲 + 英帖英回」，细则见 [docs/rules/reply-engagement.md](docs/rules/reply-engagement.md)。2026-12-27 临时「平台操纵」标签经申诉审查不成立、已取消，不另设静养期。
   - **公众号封面独立 2.35:1**，绝不混入正文图列表（锚点数不匹配直接抛错）。
   - **公众号禁按图标序号点击草稿卡片**（2026-12-07 误发事故）：必须按文本定位「编辑」，删前先 `preview_wechat_draft.py` 确认形态（`format=0` 长文 vs `format=8` 图文消息）。
   - **公众号必须走系统 Chrome**；小红书 `--visible-xhs` 独立进程 attach 同一 profile。
9. **视觉排版与个人 IP「去 AI 味」标准（2026-12-29 定版，2027-01-02 个人 IP 修订）**：所有平台禁止输出密恐文字墙，但**通用宣发**与**个人 IP**严格分轨：
   - **个人 IP 线（去 AI 味 · 活人口述优先 · 文热图硬，2027-01-02 用户定版）**：**严禁让 AI 从 PRD/提交记录直接套模具代笔**，动笔前先由作者录/敲 3 分钟大白话真话底稿（哪一刻最火大/被气笑、试过什么笨办法、最后砍了哪一刀）；**废除个人 IP 正文强制 `01 / 小标题` + 满屏功能 Emoji（`❌/✅/📌/👉/⚠️/👇`）+ 密集 `【】` 伪加粗 + 节末对称排比总结句**（已被全网 Agent 用成 AI 营销号指纹），改用**真人口语短句 + 自然空行**保留情绪毛边；干货清单收进**最后 1 张可截图工具图卡**（「文是热的立信任，图是硬的拿收藏」）。
   - **通用宣发纯文本/轻文本短文平台**（微博、百度贴吧）：可沿用清晰章节锚点、克制语义符号与 1~3 行短段留白；
   - **富文本长文平台**（公众号文章、小红书长文、X 文章、百家号、知乎、今日头条、搜狐号、网易号、大鱼号、企鹅号）：清晰小标题层级 + 1~3 行短段留白 + 高清配图按段落穿插（严禁堆在文首或文末；个人 IP 长文同样禁 PRD 汇报腔与节末口号式排比）。

---

## 二、 常用入口速查

```bash
# 通用宣发（默认 ego 后端 + 草稿模式 + 通用宣发线）
omnipost/.venv/bin/python omnipost/scripts/publish_episode.py --episode 38 --check-only
omnipost/.venv/bin/python omnipost/scripts/publish_episode.py --episode 38 --seed 20261223
# 已有产品素材目录（39-47 意枢 / 48 知枢）
omnipost/.venv/bin/python omnipost/scripts/publish_episode.py --episode 48 --content-line zhishu --check-only
# ego 后台发布完成后一键落库 + 回填飞书台账并双端回读核验
omnipost/.venv/bin/python omnipost/scripts/publish_episode.py \
  --episode 50 --record-published --platforms 5 --url "https://baijiahao.baidu.com/s?id=..."
# 每日双线对账与已绑账号容量只读预检（08:30 定时任务同源）
omnipost/.venv/bin/python omnipost/scripts/run_daily_preflight.py --dry-run

# 个人 IP 每日短稿（小红书/公众号，只存草稿）
omnipost/.venv/bin/python omnipost/scripts/publish_ai_share.py --date 2026-11-09 --check-only
# 个人 IP 公众号长文（3 张 16:9，按段落插图）
omnipost/.venv/bin/python omnipost/scripts/publish_ai_share_longform.py \
  --dir "河狸云_通用宣发物料包/AI能力分享内容线/长文-<主题>" --check-only
# X 文章说明文字检查
omnipost/.venv/bin/python omnipost/scripts/x_article_caption_check.py --file <发布说明.md>

# 个人 IP 三端数据同步与运营报告更新（每日 08:40 / 20:40 LaunchAgent 同源）
omnipost/.venv/bin/python omnipost/scripts/sync_ip_report.py
omnipost/.venv/bin/python omnipost/scripts/sync_ip_report.py --report-only

# 视频线（短视频，视频号/抖音/快手/B站，每天 1 条封顶）
omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1 --check-only
omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1
omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1 \
  --record-published --platforms 3 --url "https://www.douyin.com/video/..."
```

---

## 三、 经验归档、纠正即固化与存量基线

- **Obsidian 归档**：每次收尾如有新经验，更新「瑞信产品」下对应复盘：
  - 通用宣发：`01-河狸云/自媒体分发/通用宣发一稿五投｜内容生产与分发自动化复盘.md`
  - 个人 IP：`11-新媒体与分享/个人IP运营/个人IP内容生产｜论点去重与图文交付经验.md`
- **纠正即固化**：被纠正/警告/出事故的问题，同一轮必须落到脚本检查或结构硬拦截，都做不到才补文字规矩并写明原因。
- **排障留 DEAD ENDS**：排障收尾逐条记下已试且不通的路及原因，写进对应规则或 [docs/平台排障与实测记录.md](docs/平台排障与实测记录.md)。
- **存量脚本基线（只许减不许增）**：2026-12-26 已清零：历史 `legacy_scripts/`（60 个）与根目录 `login_*.py`（7 个）共 67 个一次性脚本已全部清理归零（当前基线 **0** 个，严禁回潮）。所有发布、回填、对账与预检能力一律进 `omnipost/` 统一入口。

---

## 四、 审查分级与大方案（发布域）

- **五类阻断项（挡发布/挡合并）**：① 发错内容；② 合规事故（零容忍词/导流/漏 AI 声明）；③ 账号与凭据泄露；④ 台账与数据错（链接错列/完成数虚报/OmniPost 不一致）；⑤ 发布链路破坏（未 dry-run/小流量验证就全量、绕过统一入口）。
- **轮次上限**：审查最多 **2 轮**，过不去交用户拍板；同一任务被纠正 **2 次**还不对，重启会话带上教训重开。
- **深审分档**：动发布脚本、平台规则表、账号登录、统一入口的改动深审到底；单期稿件按 [REVIEW.md](REVIEW.md) 常规过。
- **大方案双独立出稿**：新平台接入、链路大改、方向调整先让不同家族模型独立再出一稿，逐条核验合并。

---

## 五、 研发编程铁律与汇报规范（一票否决项；v1.1）

### 五条编程铁律
1. **禁止硬编码**：平台/内容线差异从声明式配置（如 `content_lines.json`、规则表）推导；禁止硬编码搬家。
2. **禁止 Mock 自欺**：核心链路（选台、存草稿、回读核验、台账回填）严禁用 mock 绕过，假数据/占位稿禁入正式链路。
3. **禁止堆砌规则**：查真实代码找根因抽象通用机制，禁止叠 if/else 或一次性脚本掩盖问题。
4. **禁止静默吞错**：严禁空 catch、静默返回空结果或用默认值掩盖缺损；回读未命中必须抛错。
5. **严格递进交付（PR 合并硬门禁）**：先 `--dry-run`/离线自检 → 小流量（单平台/单期）→ 全量；禁跳级、禁夹带无关提交。**禁止在默认分支 `main` 直接提交或推送**（GitHub 远端 Ruleset `protect-main-pr-only` + 本地 `.githooks/` 双重硬拦截），所有改动必须拉功能分支提交并走 PR 合并；合入后同步 `main` 并用 `git branch -d` 安全删除本地分支；首次克隆执行 `git config core.hooksPath .githooks` 启用本地钩子。

### 每次动手两个动作 & 交付四段式
- **动手前先自审**：读真实代码、核调用方与五条铁律；**交付给实证**：附命令与输出，未测直说「未验证」。
- **阶段汇报四段式**：①做了什么（≤2 句）②实测结果 ③与预期偏差 ④下一步（需拍板只提 1 个问题 + 推荐项与理由）。
