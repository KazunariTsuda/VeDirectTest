#!/usr/bin/env bash
# BUS-OFF / ERROR-PASSIVE から can0 を復旧する
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CAN_CHANNEL="${CAN_CHANNEL:-can0}"

echo "Recovering ${CAN_CHANNEL} from BUS-OFF / error state..."
sudo ip link set "$CAN_CHANNEL" down 2>/dev/null || true
sleep 0.2
exec "$ROOT/can_up.sh"
