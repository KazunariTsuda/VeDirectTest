#!/usr/bin/env bash
# SocketCAN / CAN HAT の状態を確認する
set -euo pipefail

CAN_CHANNEL="${CAN_CHANNEL:-can0}"
CAN_BITRATE="${CAN_BITRATE:-250000}"

echo "=== CAN diagnostic (${CAN_CHANNEL}) ==="
echo ""

need_cmd() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "MISSING: $1"
        echo "  install: sudo apt install $2"
        return 1
    fi
    echo "OK: $1 -> $(command -v "$1")"
    return 0
}

missing=0
need_cmd ip iproute2 || missing=1
need_cmd candump can-utils || missing=1
need_cmd cansend can-utils || missing=1
echo ""

if ! ip link show "$CAN_CHANNEL" >/dev/null 2>&1; then
    echo "FAIL: interface '${CAN_CHANNEL}' does not exist."
    echo ""
    echo "Common causes (Raspberry Pi CAN HAT):"
    echo "  1) Device-tree overlay not enabled in /boot/firmware/config.txt (or /boot/config.txt)"
    echo "     Example (MCP2515):"
    echo "       dtparam=spi=on"
    echo "       dtoverlay=mcp2515-can0,oscillator=16000000,interrupt=25"
    echo "       dtoverlay=mcp2515-can1,oscillator=16000000,interrupt=24"
    echo "  2) Reboot required after config change"
    echo "  3) Wrong interface name — check: ip -br link | grep can"
    echo ""
    echo "Recent kernel messages (can/spi/mcp):"
    dmesg 2>/dev/null | grep -iE 'can|mcp2515|spi' | tail -20 || true
    exit 1
fi

echo "--- ip link ---"
ip -details link show "$CAN_CHANNEL" || true
state="$(ip -br link show "$CAN_CHANNEL" | awk '{print $2}')"
echo "state: ${state}"
echo ""

if [[ "$state" != "UP" ]]; then
    echo "WARN: ${CAN_CHANNEL} is not UP. Trying can_up.sh ..."
    ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    if [[ -x "$ROOT/can_up.sh" ]]; then
        "$ROOT/can_up.sh"
    else
        sudo ip link set "$CAN_CHANNEL" down 2>/dev/null || true
        sudo ip link set "$CAN_CHANNEL" type can bitrate "$CAN_BITRATE"
        sudo ip link set "$CAN_CHANNEL" up
        ip -details link show "$CAN_CHANNEL"
    fi
    echo ""
fi

echo "--- local TX test (cansend) ---"
echo "Sending test frame: ID=0x101 data=00 00 00 01 00 00 00 00"
if command -v candump >/dev/null 2>&1; then
    timeout 2 candump "$CAN_CHANNEL" > /tmp/can_diag_dump.txt 2>&1 &
    dump_pid=$!
    sleep 0.2
fi

if cansend "$CAN_CHANNEL" 101#0000000100000000 2>/dev/null; then
    echo "OK: cansend succeeded"
else
    echo "FAIL: cansend failed (interface down or driver error)"
    missing=1
fi

if [[ -n "${dump_pid:-}" ]]; then
    wait "$dump_pid" 2>/dev/null || true
    if [[ -s /tmp/can_diag_dump.txt ]]; then
        echo "OK: candump captured:"
        cat /tmp/can_diag_dump.txt
    else
        echo "WARN: candump saw nothing in 2s (no loopback / bus silent / wiring)"
        echo "  - If cansend OK but candump empty: HAT may not echo TX; connect PSoC or second node"
        echo "  - If both fail: check HAT, SPI, overlay, reboot"
    fi
    rm -f /tmp/can_diag_dump.txt
fi
echo ""

echo "--- next steps ---"
echo "  Terminal 1: candump ${CAN_CHANNEL}"
echo "  Terminal 2: ./run.sh activate"
echo "  PSoC -> Pi: ./run.sh ping --timeout 15   (expects 0x0B0 every ~5s)"
echo ""
echo "Wiring checklist:"
echo "  Pi CAN_H <-> PSoC CAN_H"
echo "  Pi CAN_L <-> PSoC CAN_L"
echo "  GND common between Pi and PSoC"
echo "  120 ohm termination at bus ends (if only 2 nodes, one resistor may be enough)"

exit "$missing"
