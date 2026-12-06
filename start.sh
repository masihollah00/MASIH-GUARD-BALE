
#!/usr/bin/env bash
# MASIH GUARD - safe Wispbyte startup
set -u

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

BRANCH="${UPDATE_BRANCH:-main}"
AUTO_UPDATE="${AUTO_UPDATE:-1}"

# حفظ به‌روزرسانی خودکار قبلی
if [ "$AUTO_UPDATE" = "1" ] && [ -d ".git" ]; then
  echo "[MASIH GUARD] Checking GitHub updates: $BRANCH"
  if git remote get-url origin >/dev/null 2>&1 && git fetch --quiet origin "$BRANCH"; then
    if git show-ref --verify --quiet "refs/remotes/origin/$BRANCH"; then
      if git reset --hard "origin/$BRANCH"; then
        echo "[MASIH GUARD] Updated to $(git rev-parse --short HEAD)"
      else
        echo "[MASIH GUARD] Update failed; using current files."
      fi
    else
      echo "[MASIH GUARD] Remote branch missing; using current checkout."
    fi
  else
    echo "[MASIH GUARD] Fetch failed; using last local version."
  fi
else
  echo "[MASIH GUARD] Auto-update disabled or no Git checkout."
fi

# نصب وابستگی‌ها فقط در صورت تغییر requirements
if [ -f "requirements.txt" ]; then
  mkdir -p .runtime
  REQ_HASH="$(python -c 'import hashlib; print(hashlib.sha256(open("requirements.txt","rb").read()).hexdigest())')" || exit 1
  OLD_HASH=""
  [ -f ".runtime/requirements.sha256" ] && OLD_HASH="$(cat .runtime/requirements.sha256)"

  if [ "${FORCE_INSTALL:-0}" = "1" ] || [ "$REQ_HASH" != "$OLD_HASH" ]; then
    echo "[MASIH GUARD] Installing dependencies..."
    if python -m pip install --disable-pip-version-check --no-input -r requirements.txt; then
      printf '%s\n' "$REQ_HASH" > .runtime/requirements.sha256
      echo "[MASIH GUARD] Dependencies ready."
    else
      echo "[MASIH GUARD] ERROR: dependency installation failed."
      exit 1
    fi
  else
    echo "[MASIH GUARD] Dependencies unchanged; skipping install."
  fi
else
  echo "[MASIH GUARD] ERROR: requirements.txt is missing."
  exit 1
fi

echo "[MASIH GUARD] Starting bot..."
exec python -u main.py
