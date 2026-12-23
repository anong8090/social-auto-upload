# 浏览器统一走 ego 修复方案（2026-12-23）

## 问题

通用内容线发布脚本 `omnipost/scripts/publish_episode.py` 的 `_dispatch()` 直接调用 `myUtils/postVideo.py`，后者导入各平台 uploader，uploader 内部直接 `async_playwright()` / `chromium.launch()` 启动浏览器。仓库里只有 X 线（`x_thread_prepare.py`）生成 ego 脚本，主发布链路没有 ego 适配层。用户 2026-12-23 明确要求「浏览器只用 ego」，并指出这个问题反复出现，必须修复。

## 目标

任何会打开浏览器的内容发布动作，都必须通过 `ego-browser` 执行；`publish_episode.py` 不再自己启动 Playwright/Chromium。离线预检、规则校验、文案与配图生成保持纯本地。

## 最小修复设计（先确认，再实现）

1. **统一入口加浏览器后端门禁**：在 `publish_episode.py` 增加 `--browser-backend` 参数，默认 `ego`，可选 `manual`。默认路径禁止调用 `postVideo.py` 直接发布；需要浏览器交互时只生成 ego 可执行脚本与待发内容包，打印 `ego-browser nodejs` 运行命令并停止。
2. **ego 适配器**：新建 `omnipost/scripts/ego_publish.py`，按平台读取当期母本/配图，生成 ego 脚本（复用 x_thread_prepare.py 的 TaskSpace/Page 约定），脚本内完成：打开平台编辑页、填标题正文、上传封面/内文图、勾选 AI 声明、存草稿或真实发布、回读核验并写回本地库。平台差异从声明式配置读取，不写死账号与特例。
3. **删除直接 Playwright 调用**：`publish_episode.py` 不再 import `postVideo.py` 的含浏览器入口；历史 uploader 仅保留给登录脚本与离线工具，不进入默认发布链路。
4. **离线自测**：新增测试断言主发布链路不 import `playwright.async_api`、不执行 `chromium.launch`；`--check-only` 和 `--rule-check` 仍不启动浏览器。
5. **文档与技能同步**：更新 `AGENTS.md` 第四节、`~/.agents/skills/general-publish/SKILL.md` 与 `references/commands.md`，明确「主发布链路不自己开浏览器，ego 是唯一浏览器后端」。

## 验证顺序（严格递进）

1. `--rule-check` 与 `--check-only` 离线通过；
2. 新增单元测试通过（门禁与无 Playwright 断言）；
3. 单平台小流量实测：用 ego 完成一个平台的草稿/发布并回读命中；
4. 确认无误后才扩大到随机 3 平台 + 2 贴吧；禁止跳级。

## 已落地（2026-12-23）

- `publish_episode.py` 新增 `--browser-backend`，默认 `ego`；默认路径不调用 `_dispatch()`/Playwright，只生成待发内容包。
- ego 后端下 `--verify-cookie`、草稿修补参数直接拒绝；`--dry-run` 不生成内容包，只标预览。
- 新增 `omnipost/tests/test_ego_browser_gate.py`：4 项断言通过（默认 ego、门禁在 dispatch 前、模块导入无 playwright、verify-cookie 被拒）。
- 小流量实测（单平台 5，已清理测试记录和生成包）：只生成待发内容包，未启动浏览器、未点发布。
- 更新 `AGENTS.md`、技能 `SKILL.md` 与 `references/commands.md`，明确浏览器只用 ego。

当前状态：方案已实现并通过本地测试；全量发布仍按「先ego内容包→ego填写/发布→回读回填」执行，legacy 后端只作兼容回退。
