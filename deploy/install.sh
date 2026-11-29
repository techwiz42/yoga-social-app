#!/usr/bin/env bash
# Install or update the social app on this VM. Idempotent: safe to run again.
# Usage: sudo deploy/install.sh /path/to/checkout
set -euo pipefail

SRC="${1:?usage: sudo deploy/install.sh /path/to/checkout}"
APP=/opt/social-app
CONF=/etc/social-app
ENV_FILE="$CONF/env"
PORT=8100

if [[ $EUID -ne 0 ]]; then
  echo "run as root" >&2
  exit 1
fi

id social-app >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin social-app
install -d -o social-app -g social-app -m 750 /var/lib/social-app /var/backups/social-app
install -d -o root -g root -m 755 "$APP" "$CONF"

rsync -a --delete --exclude .venv --exclude node_modules --exclude .git "$SRC"/ "$APP"/
chown -R root:root "$APP"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! "$PYTHON_BIN" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'; then
  echo "need Python 3.12 or newer; set PYTHON_BIN" >&2
  exit 1
fi
if [[ ! -x "$APP/.venv/bin/python" ]]; then
  "$PYTHON_BIN" -m venv "$APP/.venv"
fi
"$APP/.venv/bin/pip" install --quiet --upgrade pip
"$APP/.venv/bin/pip" install --quiet "$APP/backend"

if [[ ! -f "$APP/frontend/dist/index.html" ]]; then
  # Build on a machine with Node 22 and copy frontend/dist into the checkout; a small VM should not run npm.
  (cd "$APP/frontend" && npm ci --no-audit --no-fund && npm run build)
fi

if [[ ! -f "$ENV_FILE" ]]; then
  install -m 600 -o root -g root "$APP/deploy/env.example" "$ENV_FILE"
  echo "created $ENV_FILE from the example; fill it in, then run this script again" >&2
  exit 2
fi
chmod 600 "$ENV_FILE"

set -a
# shellcheck source=/dev/null
. "$ENV_FILE"
set +a
for name in DATABASE_PATH BACKUP_DIR OWNER_PASSWORD_HASH INSTRUCTOR_PASSWORD_HASH TOKEN_ENC_KEY IMAGE_URL_SECRET; do
  if [[ -z "${!name:-}" ]]; then
    echo "$name is empty in $ENV_FILE" >&2
    exit 3
  fi
done

(cd "$APP/backend" && runuser -u social-app -- env DATABASE_PATH="$DATABASE_PATH" "$APP/.venv/bin/python" -m social_app.init_db)

install -m 644 "$APP/deploy/social-app.service" /etc/systemd/system/social-app.service
systemctl daemon-reload
systemctl enable social-app.service >/dev/null
systemctl restart social-app.service

for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$PORT/api/me" || true)
  if [[ "$code" == "401" ]]; then
    echo "social-app is up on 127.0.0.1:$PORT (unauthenticated requests are refused)"
    break
  fi
  sleep 1
done
if [[ "$code" != "401" ]]; then
  echo "social-app did not answer as expected (last code: $code); see: journalctl -u social-app" >&2
  exit 4
fi

echo
echo "Add this block to the Caddy configuration on this VM, then reload Caddy:"
sed -n '/^social/,$p' "$APP/deploy/Caddyfile.example"
