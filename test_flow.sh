#!/usr/bin/env bash
# よく使う一連の流れ: CAN 起動 → PSoC Active 化 → 自動テスト
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WAIT_PERIODIC="${WAIT_PERIODIC:-15}"
COLLECT_PERIODIC="${COLLECT_PERIODIC:-6}"

"$ROOT/setup.sh"
"$ROOT/can_up.sh"

echo ""
echo "=== PSoC Active 化 ==="
"$ROOT/run.sh" activate

echo ""
echo "Waiting 3s for PSoC to enter iPhase==2..."
sleep 3

echo ""
echo "=== 自動テスト開始 ==="
"$ROOT/run.sh" auto --wait-periodic "$WAIT_PERIODIC" --collect-periodic "$COLLECT_PERIODIC"
