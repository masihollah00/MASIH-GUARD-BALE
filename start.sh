#!/usr/bin/env bash
# MASIH GUARD - resilient one-command startup for Wispbyte and similar hosts
set -Eeuo pipefail

trap 'code=$?; echo "[MASIH GUARD] Startup failed at line $LINENO (exit $code). Check the first error above."; exit "$code"' ERR

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

PYTHON_BIN="${PYTHON_BIN:-}"
if [ -z "$PYTHON_BIN" ]; then
  if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3)"
  elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python)"
  else
    echo "[MASIH GUARD] ERROR: Python 3.11+ is not installed on this host."
    exit 1
  fi
fi

"$PYTHON_BIN" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11 or newer is required"; print("[MASIH GUARD] Python", sys.version.split()[0])'

BRANCH="${UPDATE_BRANCH:-main}"
AUTO_UPDATE="${AUTO_UPDATE:-1}"

# Update from GitHub when available; keep the existing checkout if the network is unavailable.
if [ "$AUTO_UPDATE" = "1" ] && [ -d ".git" ]; then
  echo "[MASIH GUARD] Checking GitHub updates: $BRANCH"
  if git remote get-url origin >/dev/null 2>&1 && git fetch --quiet origin "$BRANCH"; then
    if git show-ref --verify --quiet "refs/remotes/origin/$BRANCH"; then
      LOCAL_HEAD="$(git rev-parse HEAD)"
      REMOTE_HEAD="$(git rev-parse "refs/remotes/origin/$BRANCH")"
      if [ "$LOCAL_HEAD" != "$REMOTE_HEAD" ]; then
        if git reset --hard "$REMOTE_HEAD"; then
          echo "[MASIH GUARD] Updated to $(git rev-parse --short HEAD)"
        else
          echo "[MASIH GUARD] WARNING: update failed; continuing with the current checkout."
        fi
      else
        echo "[MASIH GUARD] Already up to date."
      fi
    else
      echo "[MASIH GUARD] WARNING: remote branch not found; using current checkout."
    fi
  else
    echo "[MASIH GUARD] WARNING: GitHub is unreachable; using current checkout."
  fi
else
  echo "[MASIH GUARD] Auto-update disabled or no Git checkout."
fi

if [ ! -f "requirements.txt" ]; then
  echo "[MASIH GUARD] ERROR: requirements.txt is missing."
  exit 1
fi

mkdir -p .runtime
REQ_HASH="$("$PYTHON_BIN" -c 'import hashlib; print(hashlib.sha256(open("requirements.txt","rb").read()).hexdigest())')"
OLD_HASH=""
if [ -f ".runtime/requirements.sha256" ]; then
  OLD_HASH="$(cat .runtime/requirements.sha256)"
fi

if [ "${FORCE_INSTALL:-0}" = "1" ] || [ "$REQ_HASH" != "$OLD_HASH" ]; then
  echo "[MASIH GUARD] Installing required packages (first run or requirements changed)..."
  if ! "$PYTHON_BIN" -m pip --version >/dev/null 2>&1; then
    echo "[MASIH GUARD] pip is missing; trying Python ensurepip..."
    "$PYTHON_BIN" -m ensurepip --upgrade || echo "[MASIH GUARD] WARNING: ensurepip is unavailable."
  fi
  if "$PYTHON_BIN" -m pip --version >/dev/null 2>&1; then
    if "$PYTHON_BIN" -m pip install --disable-pip-version-check --no-input --retries 3 --timeout 25 --prefer-binary -r requirements.txt; then
      printf '%s\n' "$REQ_HASH" > .runtime/requirements.sha256
      echo "[MASIH GUARD] Dependencies are ready."
    else
      echo "[MASIH GUARD] WARNING: package server unavailable; checking installed dependencies."
      "$PYTHON_BIN" -c 'import requests, jdatetime, hijridate, dotenv, PIL, arabic_reshaper, bidi.algorithm, chess' || {
        echo "[MASIH GUARD] ERROR: required packages are missing and could not be installed."
        exit 1
      }
    fi
  else
    echo "[MASIH GUARD] WARNING: pip unavailable; checking installed dependencies."
    "$PYTHON_BIN" -c 'import requests, jdatetime, hijridate, dotenv, PIL, arabic_reshaper, bidi.algorithm, chess' || {
      echo "[MASIH GUARD] ERROR: required packages are missing and pip is unavailable."
      exit 1
    }
  fi
else
  echo "[MASIH GUARD] Dependencies unchanged; skipping installation."
fi

echo "[MASIH GUARD] Checking Python files and required imports..."
"$PYTHON_BIN" -m py_compile main.py
"$PYTHON_BIN" -c 'import main; print("[MASIH GUARD] Startup checks passed.")'

echo "[MASIH GUARD] Starting MASIH GUARD with automatic crash recovery..."

# Wispbyte starts this script as the server process. Keep the shell alive and
# relaunch the Bale polling process after unexpected exits. Host-level stops
# still work because SIGTERM/SIGINT are forwarded to the child.
STOP_REQUESTED=0
CHILD_PID=""
RESTART_DELAY=2

request_stop() {
  STOP_REQUESTED=1
  echo "[MASIH GUARD] Stop signal received; shutting down the bot..."
  if [ -n "$CHILD_PID" ]; then
    kill -TERM "$CHILD_PID" 2>/dev/null || true
  fi
}
trap request_stop TERM INT

while [ "$STOP_REQUESTED" -eq 0 ]; do
  STARTED_AT="$(date +%s)"
  "$PYTHON_BIN" -u main.py &
  CHILD_PID=$!
  set +e
  wait "$CHILD_PID"
  EXIT_CODE=$?
  set -e
  CHILD_PID=""

  if [ "$STOP_REQUESTED" -eq 1 ]; then
    break
  fi

  RUNTIME="$(( $(date +%s) - STARTED_AT ))"
  if [ "$RUNTIME" -ge 300 ]; then
    RESTART_DELAY=2
  fi
  echo "[MASIH GUARD] Bot process exited (code=$EXIT_CODE, runtime=${RUNTIME}s). Restarting in ${RESTART_DELAY}s..."
  sleep "$RESTART_DELAY" &
  SLEEP_PID=$!
  wait "$SLEEP_PID" || true
  RESTART_DELAY=$(( RESTART_DELAY * 2 ))
  if [ "$RESTART_DELAY" -gt 60 ]; then
    RESTART_DELAY=60
  fi
done

echo "[MASIH GUARD] Supervisor stopped cleanly."
