#!/usr/bin/env bash
# SocketCAN インタフェースを停止
set -euo pipefail

CAN_CHANNEL="${CAN_CHANNEL:-can0}"

echo "Bringing down ${CAN_CHANNEL}..."
sudo ip link set "$CAN_CHANNEL" down 2>/dev/null || true
