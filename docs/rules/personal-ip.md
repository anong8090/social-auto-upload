# 个人 IP 内容线执行细则（从 AGENTS.md 下沉）

> 总纲与阻断红线见根目录 [AGENTS.md](../../AGENTS.md)。本文件承载个人 IP 内容线（小红书 + 微信公众号 + X）的完整操作规范；框架正本见 [PERSONAL_IP_FRAMEWORK.md](../personal-ip/PERSONAL_IP_FRAMEWORK.md)，同目录另有 ROADMAP / RUNBOOK / SEQUENCE / TOPICS / IMAGE_GUIDE / CASES。

## 一、 平台定位与硬红线

- **平台组合（2026-12-22 定版）**：小红书 (`1`，账号已恢复但不进通用随机池)、微信公众号 (`12`，通用线硬拦截)、X（无平台 type，离线拆帖 `x_thread_prepare.py` + `ego-browser` 填帖）。今日头条 (`7`) 已回通用内容线，`publish_ai_share*.py` 不再接受 `--platforms 7`。
- **与通用宣发完全隔离**：不进通用随机池、不回填通用线飞书台账、不复用主线母本/段落/话题/配图。
- **只存草稿，绝不发布**：`publish_ai_share.py` 与 `publish_ai_share_longform.py` 均不提供 `--publish`，传入 `--publish` / `--no-draft` / `--direct` 直接报错退出；强制 `is_draft=True`。
- **不勾选 AI 生成声明（2026-12-25 定版）**：个人 IP 线（小红书、微信公众号、X）一律**不主动勾选**「笔记含AI合成内容 / 含AI生成内容」声明（由 `omnipost/myUtils/content_lines.json` 的 `personal.ai_declare = false` 声明式驱动，脚本、桥接扩展与 `ego-browser` 填草稿统一遵循，回读时确认未误勾；通用宣发主线仍按各平台原规则执行）。
- **X 发布与反垃圾红线**：
  - **Thread / 短帖填发（2026-12-23 定版）**：X 文章仍走下方说明文字流程。Thread 与短帖按下面做，浏览器只用 ego，不碰无关旧草稿。
    1. 写稿。Thread 用手写 `x_thread.md`，一帖一个判断，每帖中文计权 ≤280（`tweet_weight`，CJK 按 2）。短帖同样一帖一个判断。`x_thread_prepare.py` 只做离线计权和拆帖准备，不打开浏览器、不点发布；热点 Thread 不默认拿每日 `内容.md` 自动拆。**长文拆 Thread 五步适配（2026-12-26 固化）**：①保留已发 X 文章作主页货架不删重发；②首帖前 2~3 行直抛身份反差与硬数字结果，不拿 `1/` 占首行；③正文与配图全量剥离 `Magpie / T3 Code / Ego / Cua / Device Hub` 等私有/小众工具名，译为通用工程概念；④一帖一图 `3:4` 可独立截图收藏的模块卡（对比表/职责表/目录树/流程图/一页纸自查单）；⑤尾帖用同行 A/B/C 具象选择题+自亮底牌收口，禁问「你怎么看」。
    2. 配图。要改的图只给提示词，由画图 AI 出图。用户说图已更新后，先核画面口径，再把文件名改成能看出对应哪一帖，例如 `01_判断不了对齐.jpeg`。
    3. 打开 `https://x.com/compose/post`。多帖用 `data-testid="addButton"` 一次加齐；每帖填正文，并用当前 compose 对话框内的 `input[data-testid="fileInput"]` 上传对应图。配图是否挂上，看对话框内 `img[src^=blob:]` 或 `[data-testid="attachments"]` 数量。「移除媒体」只出现在当前聚焦帖，不能当全量计数。页面上若有多个 `input[type=file]`，不要用这个宽选择器。
    4. 每张图写图片描述：只简单说明这张图表达什么，一句即可。改描述走 `/compose/post/media` 的 `textarea[data-testid="altTextInput"]`，再点「保存」。compose 上的 `ALT` 只是只读查看。media 页可能按单图打开，导航是「上一个/下一步」且可能不可用，就逐张打开再改。保存后重新打开描述页回读原文。
    5. 可存草稿（`data-testid="unsentButton"`），也可排程（`data-testid="scheduleOption"`）。用户指定时间时先设好排程，停在确认前。关掉排程页会把时间冲回当前时刻，设完后把确认页留着。
    6. 填完停预览。用户对该帖当次明确说「发布/可以发」之前，不点「全部发帖」、不点排程「确认」或「安排表」。一帖授权不顺延。
  - **提问帖与同行连接帖（2026-12-24 用户定，2026-12-26 实测补强）**：每天 2~3 条短推里留 1 条提问帖，用来激起讨论、拉活跃。写法：具体、有得答，不写「你怎么看」——①让读者讲故事 ②站队/投票（附自己的答案）③场景追问；选题要蹭近期热门关注的问题，且**切同行亲历的具象两难**（如招人选 AI 快手 A 还是手写强 B、非研发 AI 提代码进主仓选 A/B/C，样本池实测评赞比达 72.7%），**冷启动期（<1,000 粉）禁发纯自我调侃水帖与人人都在蹭的宏观大新闻站队投票**；每条自己先答，发出后首小时**逢评必追问**（把单向留言滚成双倍双向对话链）。可低频（每 1~2 周 ≤1 条）发**高门槛同行连接帖**（「带词不带 `#` 井号、带蓝 V 同行不带互关」：首句可自然写 `X 新号`、`同频的 AI 圈蓝 V` 吃检索流量与认证粉权重，接强身份实证 + 请同行留一句正在死磕的方向），**严禁出现 `互关 / 必回 / #蓝V互关 / #浇朋友` 等关注交换词**。主页置顶优先采用「4 行带真实数字与反差经历的自我介绍/代表实证帖」承接回复访客转粉。详见 Obsidian `X运营攻略｜个人IP账号.md` 第 2~5 节。
  - **X 文章说明文字必填**：`textarea[name="articleTweetText"]` 不得留空，须概括全文核心判断/机制/结论（上限 256），不写品牌名、公众号信息和外链；先跑 `omnipost/.venv/bin/python omnipost/scripts/x_article_caption_check.py --file <发布说明.md>`，通过后再进确认；发布后 reload 主页确认说明文字在卡片上方。引用转帖仅用户明确要求时做。
  - **X 已发布文章原位编辑（2026-12-26 纠正固化）**：已发布的 X 文章**支持无损原位编辑**——入口不在 `/compose/articles` 已发布列表的「取消发布，移至草稿」，而在原帖 `https://x.com/<handle>/status/<id>` 右上角 `article [data-testid="caret"]` 菜单 → **`loc=role:menuitem[name="编辑文章"]`** → 点弹窗 `confirmationSheetConfirm`（「重新发布更新版本时，所有现有的互动量都将被保留并结转」）。进入编辑态后，标题改 `textarea[name="文章标题"]`，正文按 Draft.js `[data-block="true"]` 块级定位替换（不整篇重贴，保住已插配图），改完立即点「发布 → 弹窗内 `button[aria-label="发布"]`」，回读原 URL 与个人主页确认置顶及赞藏回复数完整结转。
  - **已发布 X 文章支持原位编辑（2026-12-26 实测固化）**：已发布的 X 文章**绝不要点 `/compose/articles/edit/<article_id>` 管理预览页的「取消发布，移至草稿」**（会撤下原帖）。正确原位修改入口：打开已发文章阅读页（`https://x.com/<handle>/status/<tweet_id>`，即「查看文章」）→ 点右上角更多菜单 `article button[data-testid="caret"]` → 点 `[data-testid="editArticle"]`（「编辑文章」），即可将 `/compose/articles/edit/<article_id>` 解锁为修订草稿态（线上原帖期间保持在线）。改完点右上角「发布」→ 弹窗 `button[aria-label="发布"]`，即可原位覆盖更新封面、标题、正文与配图，**原帖链接、置顶状态、既有说明文字及点赞/书签/评论全部保留**（纯第三方网页 UI 交互无本地上传脚本，故固化精确选择器至此）。
  - **反垃圾与自动化红线（2026-12-25 更新）**：不大量/频繁/主动提及私信陌生人；不在他人帖下推广；不重复发相似内容或套用同一句开头；不堆无关标签；不自动点赞。原创 Thread / 短帖 / 文章 / 引用转发仍须用户当次确认。**定时回复例外（用户 2026-12-25 明确授权承担风控风险）**：仅在 07:00~23:00 运行、随机间隔 10~30 分钟、每天最多 40 条；**只回复点赞过 300 且曝光过 2 万的 AI/科技相关帖子**（跳过政治、擦边、引流帖）；每轮先查自己主页/通知里的新评论，有真人评论就把「回自己帖下的评论」作为当轮首要动作（无门槛、不计入 40 条外发热帖回复上限，但要去重、不回复垃圾/引流评论）；回复一定要自然说人话、去 AI 化、口语化、大白话（像真人随口搭一句，禁排比升华、金句总结、术语堆砌、夸夸体、Emoji 表情与「我以前做…/我好奇的是…」这类固定起手式；句子长短错落，可只接半句或问个具体小问题，不端着、不像机器人）；每次经 ego 发出后必须回读 `with_replies` 核验实测链接，并向用户发消息汇报原帖链接、点赞/曝光数、回复全文和实测链接。详见 Obsidian `11-新媒体与分享/个人IP运营/X运营攻略｜个人IP账号.md` 第 10 节。

## 二、 内容规则与深度闸门

- **调性**：第一人称「一个做工程数字化产品的人，今天想明白的一件小事」，重判断、边界与反思，轻功能清单。定位为企业 AI 落地（**可以讲「小团队」做法**，不讲个人副业）；不提及 `蓝枢 / Planora` 等具体产品名与功能清单。
- **传播双漏斗闸门（2026-12-25 实测固化）**：
  - **门面去黑话与戏剧钩子（保前 3 秒 CTR）**：标题与首句禁裸露 `本体 / Ontology / 对齐 / 放权 / 口径 / 影子期 / Autoloop / 底座 / 缺口台账` 等内部抽象词（由 `check_draft.py` 自动提醒），避免只对乙方老板说话的窄切口；翻译为广大产品、研发与管理者共鸣的「具体人 + 反常冲突或切身代价」（身份/结果极端反差、现场翻车破案悬疑、替人踩坑后的省命捷径）。
  - **尾页必交 1 件「骗收藏资产」（保 ≥30s 停留与 10~20 倍收藏/转发权重）**：小红书/公众号贴图**最后 1 张图**或长文收尾卡片，固定交付读者可直接截图复用的自查红线表、验货动作清单或脱敏结构卡；**严禁拿自家产品一期/二期开发排期或演进规划图充当尾图**。
  - **发前 5 秒双问**：① 陌生同行摸鱼刷到首句会不会好奇“怎么回事、后来怎么解决”？② 有没有 1 张图让他觉得“现在记不住，必须点收藏或转给同事”？
- **平台形态分流**：
  - **小红书/每日短稿**：180~320 中文字符、最多 3 个自然段、最多 1 个小标题、3:4 竖图。
  - **公众号文章**：按长文制作（≥500 字、2~3 个小标题、3 张 `16:9` 横图按段落穿插）。双平台同题先写长文再单独提炼短稿，禁止短稿+竖图充公众号文章。
  - **图文（2026-12-24 定版）**：公众号贴图/图片消息与小红书图文是**同一种模式**——同一套 3:4 AI 图、同一份纯文本配文（小红书版末尾加话题标签）、同一个 ≤20 字标题，一个内容目录两边共用（如 `共用图文/`），不各写一稿。配文按纯文本渲染（编号 + ▍小标题、`· ` 清单），按当前后台描述容量核验（公众号贴图描述框实测 1000 字）。
- **深度与去重**：
  - 对照最近 10 篇一句话判断与 Obsidian（`11-新媒体与分享`、`09-指南与技能库`）+ 可访问的 muse 记录；写清「旧文答过什么、本稿推进哪个追问、取舍与改判条件」。
  - 假定推演标明「假设/如果」，禁编造经历、对话、数字。
  - 交稿前按技能 `personal-ip-ai-content` 的「内容价值审查」对读最接近已发正文；无实质新增则合并或改写。
- **视角边界**：不把规划写成上线，不引用客户名、内部数据、演示数据或未授权截图。

## 三、 公众号专属安全规范

- **封面单独出图**：`00_封面_2.35x1_<主题>.png`（2.35:1，建议 `2160×920`），文字落在中心 `920px` 宽 `1:1` 安全区内（短标签 ≤6 字、主标题 ≤10 字、副标题 ≤16 字）。`collect_images()` 自动排除封面出正文图列表，避免锚点数不匹配退回批量插入；上传器锚点数与正文图数不一致直接抛错。
- **形态核对（`format=0` 长文 vs `format=8` 图文消息）**：后台草稿箱卡片不区分双形态，`inspect_wechat_drafts.py` 会标 `draft_shape_unconfirmed=true`。同题双形态正常，判定残稿/删除前必须用 `preview_wechat_draft.py "<标题>"` 确认形态，删除走 `delete_wechat_drafts.py` 只读预演 + `--confirm`。
- **禁止按图标序号点击草稿卡片**（2026-12-07 误发事故）：打开草稿编辑页必须按文本定位「编辑」（`.weui-desktop-card__action .weui-desktop-tooltip__wrp` + `has_text="编辑"`），禁止 `nth(i)` 或坐标点击。
- **同类查重与已发纠错**：走 `omnipost/scripts/wechat_published.py`（`check-delete` / `patch`）。
- **浏览器要求**：公众号必须走系统 Chrome（bundled Chromium 必 `Page crashed`）。

## 四、 素材路径与常用命令

素材目录集中配置在 `omnipost/myUtils/content_lines.json` 的 `personal.ip_material_root`（当前 `河狸云_通用宣发物料包/AI能力分享内容线/`），所有脚本统一通过 `content_lines.require_path("personal", "ip_material_root")` 读取：
- 每日短稿：`<ip_material_root>/<YYYY-MM-DD>/`（仅一份 `内容.md`）
- 公众号长文：`<ip_material_root>/长文-<主题>/`（`内容.md` + `正文排版.html` + `配图位置.json` + 3 张 `16:9` + 可选 `00_封面_2.35x1_*.png`）

```bash
# 每日短稿预检 / 存草稿 / 小红书可见窗口（方案 A）
omnipost/.venv/bin/python omnipost/scripts/publish_ai_share.py --date 2026-11-09 --check-only
omnipost/.venv/bin/python omnipost/scripts/publish_ai_share.py --date 2026-11-09
omnipost/.venv/bin/python omnipost/scripts/publish_ai_share.py --date 2026-11-09 --platforms 1 --visible-xhs

# 公众号长文预检 / 存草稿 / 原位修补既有草稿
omnipost/.venv/bin/python omnipost/scripts/publish_ai_share_longform.py \
  --dir "河狸云_通用宣发物料包/AI能力分享内容线/长文-<主题>" --check-only
omnipost/.venv/bin/python omnipost/scripts/publish_ai_share_longform.py \
  --dir "河狸云_通用宣发物料包/AI能力分享内容线/长文-<主题>"
omnipost/.venv/bin/python omnipost/scripts/publish_ai_share_longform.py \
  --dir "河狸云_通用宣发物料包/AI能力分享内容线/长文-<主题>" \
  --patch-existing --existing-title "<草稿箱当前标题>"
```

- **小红书可见窗口（方案 A）**：草稿存在 `omnipost/browser_profiles/xiaohongshu` 的 IndexedDB 里，`--visible-xhs` 以独立进程 + `--remote-debugging-port=9333` 拉起可见 Chrome 并 attach，结束后仅断 CDP 不关窗。回读必须 attach 同一 profile。
- **日常浏览器直填**：启动只读桥接 `xhs_fill_bridge.py` + 加载 `omnipost/chrome_extension_xhs/`，打开带 `lx_fill=<目录>&lx_kind=<daily|long>` 的发布页自动填表；备选 AppleScript 走 `fill_daily_browser.py`。人复核后自点暂存/发布。
- **账号实测记录**：见 [平台排障与实测记录.md](../平台排障与实测记录.md)。
