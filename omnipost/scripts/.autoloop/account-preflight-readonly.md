---
title: "account-preflight-readonly"
project: "market_for_team"
type: "task-category"
status: "level-2-observe"
date: "2026-11-05"
updated: "2026-12-26"
author: "Agent"
---

# 任务类别：每日双线发稿对账与账号容量只读巡检

## 级别：第 2 级（自动触发，全绿静默，仅真实异常/对账缺口发飞书预警）

### 目标
每日 08:30 自动按 `omnipost/myUtils/content_lines.json` 的声明式配额核对昨日双线发稿闭环（通用宣发 5 篇与飞书台账回填一致性、个人 IP 每日 1 条与目录登记）及已绑启用账号凭据完整性；全绿静默落日志，存在未完结草稿、漏回填台账、容量不足或凭据损坏时发送极简可操作飞书预警。

### 边界
- 只读：读取 `user_info` 已启用记录与本地 cookie JSON、`publish_history`、`docs/personal-ip/PERSONAL_IP_TOPICS.md`、通用宣发飞书台账（`lark-cli sheets +csv-get`）
- 写入：`logs/preflight/` 结果 JSON、`runs.jsonl`、通知去重标记，以及静默回收效果到 `effect_snapshots` / `logs/effect_stats/`
- 禁止：发布内容、修改业务表、重新绑定账号、运行无登录态外链裸爬或写入飞书人工复核多维表格

### 验收清单
- [x] 口径声明式驱动：配额、工作日规则、候选池与台账地址全部从 `content_lines.json` 推导
- [x] 去假警：未绑定的可选候选平台不误报异常；仅当已绑启用账号损坏或可用候选池不足配额时告警
- [x] 双线对账：通用宣发核对本地公开数、卡草稿项与飞书台账链接槽/完成数；个人 IP 核对 `PERSONAL_IP_TOPICS.md` 实际发布与漏登记目录
- [x] 每日 08:30 LaunchAgent（`com.helicloud.preflight.plist`，含 `~/.local/bin` PATH）已安装并加载
- [x] 严格只读预演：支持 `--dry-run` 与 `--reconcile-date YYYY-MM-DD`
- [x] 退出码规范：0=全部正常/已完成，1=发现对账缺口或账号异常，2=配置/参数错误，3=运行故障或告警结果未知
