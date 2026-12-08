#!/usr/bin/env bash
set -u

cd "$(dirname "$0")" || exit 1

export RUN_ONCE="false"
export SCAN_INTERVAL_SEC="${SCAN_INTERVAL_SEC:-120}"

while true; do
  echo "[WATCHDOG] Запуск бота..."
  python3 main.py
  EXIT_CODE=$?
  echo "[WATCHDOG] Процес завершився з кодом ${EXIT_CODE}. Перезапуск через 10 сек..."
  sleep 10
done
