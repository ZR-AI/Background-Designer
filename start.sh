#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if [ -n "${H3_ENV_FILE:-}" ] || [ -f .env ]; then
    config_contents="$(sed 's/\r$//' -- "${H3_ENV_FILE:-./.env}")"
    set -a
    source /dev/stdin <<< "$config_contents"
    set +a
    unset config_contents
fi

export PORT="${1:-${PORT:-3099}}"
python_bin="${H3_PYTHON:-python3}"
if [ -z "${H3_PYTHON:-}" ] && [ -x .venv/bin/python ]; then
    python_bin=.venv/bin/python
fi
exec "$python_bin" app.py
