# 个人 IP 配图规范

> 适用：`河狸云蓝枢_自媒体物料包/AI能力分享内容线/` 下的短稿与长文。
>
> 检查入口：`~/.agents/skills/personal-ip-ai-content/scripts/check_draft.py` 的 `check_images`。
> 生成入口：`河狸云蓝枢_自媒体物料包/配图工坊/render.py`（规格 `line` 用 `personal`）。
> 校验入口：`~/.agents/skills/personal-ip-ai-content/scripts/validate_images.py`（v2.4.4+）。

## 一、规格

| 场景 | 比例 | 建议分辨率 | 最小宽度 | 用途 |
| --- | --- | --- | --- | --- |
| 公众号内文横图 | 16:9 | 1920×1080 | 1200 | 正文按段落穿插 |
| 公众号封面 | 2.35:1 | 2160×920 | 900 | 分享卡片封面，微信还会按 1:1 居中裁切 |
| 小红书 / 短稿 | 3:4 | 1080×1440 | 1000 | 一图一概念的竖版卡片 |

- 比例容差 ±2%；超出范围会提示「配图比例不是 16:9 / 3:4」。
- 长文至少 1 张 16:9 横图；短稿至少 1 张 3:4 竖图。
- **公众号封面单独出图**：文件名以 `00_封面_2.35x1_` 开头，`collect_images()` 会把它排除在正文配图之外。封面只放三层——短标签（≤6 字）、主标题（≤10 字）、副标题（≤16 字），且必须落在中心 920px 宽的 1:1 安全区内。不得直接把正文第一张 16:9 图当封面。
- 尺寸问题只提醒，不阻断；是否重做由人决定。

## 二、命名

- 横图：`01_16x9_<主题>.png`、`02_16x9_<主题>.png`
- 竖图：`01_3x4_<主题>.png`
- 文件名不出现「个人 IP」「AI 应用思考」「素材」「第 N 期」等内部生产标签。

## 三、内容规则

- 一图一事：每张图只回答一个问题，封面与内页不复述同一组概念。
- 图中不出现客户名、项目名、真实人名、内部数据、未授权截图。
- 不复用往期配图，也不复用蓝枢主线的头图与素材。
- 不绘制 Emoji；用几何图形、数字圆标或文字块表达。

## 四、正确与错误示例

**正确**
- `1920×1080` 的 16:9 横图，标题短、留白足，用于公众号封面。
- `1080×1440` 的 3:4 竖图，一个核心判断 + 两三个要点，用于小红书。

**错误**
- `1000×1000` 的 1:1 方图放进短稿目录 → 提示「不是 3:4」。
- `640×360` 的低分辨率横图用于长文 → 提示「宽度低于 1200」。
- 文件名含「个人IP」或「素材」 → 提示内部标签。
- 与往期图片完全相同或视觉高度相似 → 提示复用/视觉重复。

## 五、视觉工艺（强制）

与技能 `personal-ip-ai-content` 的 `references/image-craft.md` 同一套，不要等用户再说明。生成入口：`河狸云蓝枢_自媒体物料包/配图工坊/render.py`，规格 `line` 用 `personal`。不要再复制各期自己的 `生成配图.py`。

- 画布 `1920×1080`，按微信缩到约 390px 后仍能读。走字号阶梯：标题 96、主张 62、正文 44–46、注释 38–40；正文不低于 40px。
- 苹方 PingFang 的 medium / semibold。不用 STHeiti 细体堆小字。
- 底由 `craft.backdrop()` 生成：浅冷渐变（`#FCFEFF → #EBF2FB`）+ 两团低对比柔光 + 极细噪点，不铺工程网格，不是纯色平涂。
- 卡片用 `Board.card()` 的「白底 + 发丝描边 + 柔和投影」；大面积用深色 `NIGHT` 与浅底，蓝/青绿/橙只出现在序号徽章、色条等小面积强调上。白字在色块上对比度至少 4.5。
- 一张图只讲一件事。图中不出现「个人 IP」「AI 应用思考」等内部标签。
- **工艺统一不等于版式统一**：同一套字号、配色和留白下，要按内容关系选构图。可用 `cards`、`split`、`rows`、`statement`、`compare`、`path`；一篇三图不得连续用同一版式，也不要让不同期文章看起来只是换了文字。
- 生成时检查每行文字不超出卡片宽度。超了就改文案，不把字缩到 40px 以下。
- 公众号文章默认按长文制作：3 张 16:9 横图，按 `配图位置.json` 穿插在段落后，不堆在文首或文末。`01_3x4_*.png` 是小红书短稿规格，不得直接用于公众号文章。
- 公众号长文走 `omnipost/scripts/publish_ai_share_longform.py`，短稿走 `omnipost/scripts/publish_ai_share.py`；脚本选择错误会把低配竖图带进公众号。

## 六、整篇模式生成（v2.4.4+ 推荐）

长文配图建议使用「父规格」+ `--mode episode` 一次性生成 3 张图：

```bash
python3 河狸云蓝枢_自媒体物料包/配图工坊/render.py \
  <父规格.json> --mode episode
```

父规格示例（见 `references/image-craft.md`）：
- 自动分配互不相同版式（从 `cards/split/rows/statement/compare/path` 无放回抽取）
- 自动按固定色序分配色块（navy→blue→teal→orange，不撞色）
- 自动生成文件名、kicker、footer
- 输出联排预览图 `preview_联排.png` 供快速确认
- 自动写入 `assets/image-registry.json` 做跨期去重

## 七、自动化校验（v2.4.4+ 新增）

落盘前/发布前建议跑一遍：

```bash
RENDER_DIR=/path/to/配图工坊 python3 ~/.agents/skills/personal-ip-ai-content/scripts/validate_images.py \
  --dir <长文目录> --mode longform \
  --registry /path/to/配图工坊/assets/image-registry.json
```

校验项：尺寸比例、跨期去重（SHA-256 + 感知哈希）、色块对比度、版式唯一性、禁词、文本溢出预检。

## 八、检查命令

```bash
# 短稿
omnipost/.venv/bin/python "$HOME/.agents/skills/personal-ip-ai-content/scripts/check_draft.py" \
  --dir "河狸云蓝枢_自媒体物料包/AI能力分享内容线/<YYYY-MM-DD>" \
  --mode daily --platform auto --project-strict

# 长文
omnipost/.venv/bin/python "$HOME/.agents/skills/personal-ip-ai-content/scripts/check_draft.py" \
  --dir "河狸云蓝枢_自媒体物料包/AI能力分享内容线/<长文目录>" \
  --mode longform --platform auto --project-strict
```

Pillow 不可用时只提示「未安装 Pillow，跳过配图尺寸校验」，脚本不会崩溃。