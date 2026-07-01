#!/usr/bin/env bash
# SocketCAN インタフェースを 250 kbps で起動
set -euo pipefail

CAN_CHANNEL="${CAN_CHANNEL:-can0}"
CAN_BITRATE="${CAN_BITRATE:-250000}"
# BUS-OFF 時に自動復帰（ms）。ACK なし送信で BUS-OFF になりやすいため推奨。
CAN_RESTART_MS="${CAN_RESTART_MS:-100}"

echo "Bringing up ${CAN_CHANNEL} @ ${CAN_BITRATE} bps (restart-ms ${CAN_RESTART_MS})..."
sudo ip link set "$CAN_CHANNEL" down 2>/dev/null || true
sudo ip link set "$CAN_CHANNEL" type can bitrate "$CAN_BITRATE" restart-ms "$CAN_RESTART_MS"
sudo ip link set "$CAN_CHANNEL" up
ip -details link show "$CAN_CHANNEL"
