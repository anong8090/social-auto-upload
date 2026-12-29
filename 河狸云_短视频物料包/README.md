# 河狸云 · 短视频物料包

> 视频线（`content_line=video`）的期数物料根目录。生产方法见 [docs/video/VIDEO_PRODUCTION_WORKFLOW.md](../docs/video/VIDEO_PRODUCTION_WORKFLOW.md)，发布规则见 [docs/rules/video.md](../docs/rules/video.md)，技能 `video-shortform`。

## 目录规范

```
河狸云_短视频物料包/
└── <期数>_<主题>/            # 如 01_AI建单怎么做
    ├── 脚本.md              # 必需；首行 `# 标题`，正文为口播稿 + 分镜表（每段标注画面类型：真人口播/实拍/AI视频素材/代码动效）
    ├── 成片.mp4             # 必需（也支持 成片.mov）；9:16 或 16:9
    ├── 封面.png             # 必需（也支持 jpg/jpeg/webp）
    └── 发布说明.md           # 可选；`# 标题` 可覆盖脚本标题，单独一行 `标签：a, b` 作标签，其余正文作简介
```

## 平台与配额

- 平台池：视频号 (`2`)、抖音 (`3`)、快手 (`4`)、B站 (`6`)，每天 1 条封顶。
- 标题上限：视频号/抖音/快手 30 字，B站 80 字。
- AI 声明：按平台提示勾选「含 AI 生成内容」并回读确认。

## 常用命令

```bash
# 离线预检
omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1 --check-only
# 输出逐平台待发信息
omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1
# 发布后回填本地 publish_history
omnipost/.venv/bin/python omnipost/scripts/publish_video.py --episode 1 \
  --record-published --platforms 3 --url "https://www.douyin.com/video/..."
```
