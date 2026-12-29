#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON_BIN="${PROJECT_DIR}/.venv/bin/python"
LOG_FILE="${PROJECT_DIR}/output/cron.log"
CRON_EXPR="0 10 * * 6"
CRON_CMD="cd ${PROJECT_DIR} && ${PYTHON_BIN} ${PROJECT_DIR}/run_weekly.py >> ${LOG_FILE} 2>&1"
TAG="# shareholder-return-weekly"

(crontab -l 2>/dev/null | grep -v "${TAG}" || true; echo "${CRON_EXPR} ${CRON_CMD} ${TAG}") | crontab -
echo "Installed weekly Saturday 10:00 cron job:"
crontab -l | grep "${TAG}"
