#!/usr/bin/env bash
# Safe updater for MASIH GUARD host restarts.
# .env and ignored data files are not cleaned or overwritten.
set -u
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"
BRANCH="${UPDATE_BRANCH:-main}"
AUTO_UPDATE="${AUTO_UPDATE:-1}"
if [ "$AUTO_UPDATE" = "1" ] && [ -d ".git" ]; then
  echo "[MASIH GUARD] Checking GitHub updates: $BRANCH"
  if git remote get-url origin >/dev/null 2>&1 && git fetch --quiet origin "$BRANCH"; then
    if git show-ref --verify --quiet "refs/remotes/origin/$BRANCH"; then
      git reset --hard "origin/$BRANCH"
      echo "[MASIH GUARD] Updated to $(git rev-parse --short HEAD)"
    else
      echo "[MASIH GUARD] Remote branch missing; using current checkout."
    fi
  else
    echo "[MASIH GUARD] Fetch failed; using last local version."
  fi
else
  echo "[MASIH GUARD] Auto-update disabled or no Git checkout."
fi
exec python main.py
