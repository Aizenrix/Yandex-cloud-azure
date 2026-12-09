#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
runtime="$PWD/.technodom-local"
mkdir -p "$runtime"
export TECHNODOM_STATE="$runtime/state.json"
export TECHNODOM_USERS="$runtime/users.json"
export TECHNODOM_SECRET="$runtime/session-secret"
if [[ ! -x "$runtime/venv/bin/python" ]]; then
    python3 -m venv "$runtime/venv"
    "$runtime/venv/bin/python" -m pip install -r requirements.txt
fi
if [[ ! -e "$TECHNODOM_USERS" ]]; then
    "$runtime/venv/bin/python" accounts.py "$TECHNODOM_USERS" > "$runtime/enrollment.txt"
fi
if [[ ! -e "$TECHNODOM_SECRET" ]]; then
    "$runtime/venv/bin/python" -c 'import secrets; print(secrets.token_urlsafe(48))' > "$TECHNODOM_SECRET"
fi
printf 'ТехноДом http://127.0.0.1:8080\nУчётные данные %s/enrollment.txt\n' "$runtime"
exec "$runtime/venv/bin/python" -m uvicorn app:app --host 127.0.0.1 --port 8080
