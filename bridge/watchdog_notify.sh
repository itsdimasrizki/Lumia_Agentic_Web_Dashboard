#!/usr/bin/env bash
set -euo pipefail

UNIT="${1:-unknown}"
RESULT="${SERVICE_RESULT:-failed}"

# Only alert on non-success / crash (when invoked via OnFailure, SERVICE_RESULT may be unset -> default failed)
if [ "$RESULT" = "success" ]; then
  exit 0
fi

ENV_FILE="/home/wortellemez/.hermes/.env"
if [ ! -r "$ENV_FILE" ]; then
  exit 0
fi

BOT_TOKEN=$(grep -E "^TELEGRAM_BOT_TOKEN=" "$ENV_FILE" | head -n1 | cut -d= -f2- | tr -d "\"\x27")
CHAT_ID=$(grep -E "^TELEGRAM_HOME_CHANNEL=" "$ENV_FILE" | head -n1 | cut -d= -f2- | tr -d "\"\x27")
if [ -z "$CHAT_ID" ]; then
  CHAT_ID=$(grep -E "^TELEGRAM_ALLOWED_USERS=" "$ENV_FILE" | head -n1 | cut -d= -f2- | cut -d, -f1 | tr -d "\"\x27")
fi

if [ -z "$BOT_TOKEN" ] || [ -z "$CHAT_ID" ]; then
  exit 0
fi

MSG="[Hermes Watchdog] Service ${UNIT} crash/gagal (result=${RESULT}, exit=${EXIT_STATUS:-?}). Systemd akan memulihkan otomatis."
curl -fsS --max-time 10 -X POST "https://api.telegram.org/bot${BOT_TOKEN}/sendMessage" \
  -H "Content-Type: application/json" \
  -d "{\"chat_id\":\"${CHAT_ID}\",\"text\":\"${MSG}\"}" >/dev/null || true
