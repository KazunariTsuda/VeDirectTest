#!/usr/bin/env bash
# venv 内の Python で psoc_shunt_tester.py を実行（activate 不要）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PY="$ROOT/.venv/bin/python"
TESTER="$ROOT/psoc_shunt_tester.py"

if [[ ! -x "$VENV_PY" ]]; then
    echo "error: .venv が見つかりません。先に ./setup.sh を実行してください。" >&2
    exit 1
fi

if [[ $# -eq 0 ]]; then
    exec "$VENV_PY" "$TESTER" --help
fi

exec "$VENV_PY" "$TESTER" "$@"
