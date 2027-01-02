#!/usr/bin/env bash
# 从 content_lines.json 单一真源生成并安装/卸载/验证个人 IP 运营报告 LaunchAgent
# 用法：
#   ./install_ip_report_launchd.sh install
#   ./install_ip_report_launchd.sh uninstall
#   ./install_ip_report_launchd.sh status
#   ./install_ip_report_launchd.sh test

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
PYTHON_BIN="${PROJECT_DIR}/omnipost/.venv/bin/python"
RUN_SCRIPT="${PROJECT_DIR}/omnipost/scripts/sync_ip_report.py"

LAUNCHD_LABEL="$("${PYTHON_BIN}" -c '
import sys; sys.path.insert(0, sys.argv[1])
from myUtils import content_lines
print(content_lines.operating_report_config("personal").get("launchd_label") or "com.omnipost.ip_report")
' "${PROJECT_DIR}/omnipost")"

SCHEDULE_TEXT="$("${PYTHON_BIN}" -c '
import sys; sys.path.insert(0, sys.argv[1])
from myUtils import content_lines
print(" / ".join(content_lines.operating_report_config("personal")["schedule_times"]))
' "${PROJECT_DIR}/omnipost")"

PLIST_SRC="${SCRIPT_DIR}/${LAUNCHD_LABEL}.plist"
PLIST_DST="${HOME}/Library/LaunchAgents/${LAUNCHD_LABEL}.plist"

mkdir -p "${PROJECT_DIR}/logs/ip_report"

cmd="${1:-status}"
case "$cmd" in
    install)
        "${PYTHON_BIN}" "${RUN_SCRIPT}" --render-plist "${PLIST_SRC}"
        plutil -lint "${PLIST_SRC}" >/dev/null
        mkdir -p "${HOME}/Library/LaunchAgents"
        cp "${PLIST_SRC}" "${PLIST_DST}"
        chmod 644 "${PLIST_DST}"
        launchctl bootout "gui/$(id -u)" "${PLIST_DST}" 2>/dev/null || true
        launchctl bootstrap "gui/$(id -u)" "${PLIST_DST}"
        echo "✅ 已从 content_lines.json 生成并启用 ${LAUNCHD_LABEL}（每日 ${SCHEDULE_TEXT}）"
        ;;
    uninstall)
        launchctl bootout "gui/$(id -u)" "${PLIST_DST}" 2>/dev/null || true
        rm -f "${PLIST_DST}"
        echo "✅ 已卸载 ${LAUNCHD_LABEL}"
        ;;
    status)
        launchctl print "gui/$(id -u)/${LAUNCHD_LABEL}" | head -n 35
        ;;
    test)
        "${PYTHON_BIN}" "${RUN_SCRIPT}" --trigger launchd
        ;;
    *)
        echo "用法: $0 {install|uninstall|status|test}" >&2
        exit 1
        ;;
esac
