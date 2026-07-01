#!/usr/bin/env python3
"""
PSoC スマートシャント CAN 対向テスト (Raspberry Pi / SocketCAN)

PSoC 側の周期通知 (0x0B0) 受信とオンデマンド要求 (0x084) / 応答 (0x0B1) を検証する。

Raspberry Pi 準備例 (250 kbps):
  sudo ip link set can0 down
  sudo ip link set can0 type can bitrate 250000
  sudo ip link set can0 up

  pip install -r requirements.txt
  python3 psoc_shunt_tester.py listen
  python3 psoc_shunt_tester.py request --req-id voltage
  python3 psoc_shunt_tester.py auto
"""

from __future__ import annotations

import argparse
import sys
import time
from typing import Iterable, Optional

try:
    import can
except ImportError:
    print("python-can が必要です: pip install -r requirements.txt", file=sys.stderr)
    sys.exit(1)

from shunt_protocol import (
    CAN_BITRATE_DEFAULT,
    CAN_ID_BATTERY_STATUS,
    CAN_ID_MOTOR_CMD,
    CAN_ID_MOTOR_CMD_ALT,
    CAN_ID_SHUNT_REQUEST,
    CAN_ID_SHUNT_RESPONSE,
    REQ_ID_NAMES,
    ReqId,
    RspResult,
    build_motor_cmd,
    build_request,
    format_battery_status,
    format_shunt_response,
    parse_battery_status,
    parse_shunt_response,
)


def open_bus(channel: str, interface: str, bitrate: int) -> can.BusABC:
    kwargs: dict = {"interface": interface, "channel": channel}
    if interface == "socketcan":
        kwargs["bitrate"] = bitrate
    return can.Bus(**kwargs)


def recv_filtered(
    bus: can.BusABC,
    arbitration_ids: Iterable[int],
    timeout: float,
) -> Optional[can.Message]:
    deadline = time.monotonic() + timeout
    want = set(arbitration_ids)
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        msg = bus.recv(timeout=min(remaining, 0.05))
        if msg is None:
            continue
        if msg.arbitration_id in want:
            return msg
    return None


def drain_bus(bus: can.BusABC, duration: float = 0.05) -> int:
    """送信前に溜まった古いフレームを捨てる。"""
    count = 0
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        if bus.recv(timeout=0.01) is None:
            break
        count += 1
    return count


def format_can_frame(msg: can.Message) -> str:
    data_hex = " ".join(f"{b:02X}" for b in bytes(msg.data))
    return f"0x{msg.arbitration_id:03X}  [{msg.dlc}]  {data_hex}"


def cmd_listen(args: argparse.Namespace) -> int:
    bus = open_bus(args.channel, args.interface, args.bitrate)
    print(f"Listening on {args.interface}:{args.channel} (Ctrl+C to stop)")
    print("Waiting for 0x0B0 battery status from PSoC...")
    last_seq: Optional[int] = None

    try:
        while True:
            msg = recv_filtered(bus, [CAN_ID_BATTERY_STATUS], timeout=1.0)
            if msg is None:
                continue
            status = parse_battery_status(bytes(msg.data))
            gap = ""
            if last_seq is not None:
                expected = (last_seq + 1) & 0xFFFF
                if status.seq != expected:
                    gap = f"  ** SEQ GAP (expected {expected}) **"
            last_seq = status.seq
            ts = time.strftime("%H:%M:%S")
            print(f"[{ts}] 0x0B0  {format_battery_status(status)}{gap}")
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    finally:
        bus.shutdown()


def resolve_req_id(name: str) -> int:
    key = name.strip().lower().replace("-", "_")
    for req in ReqId:
        if req.name.lower() == key or REQ_ID_NAMES.get(req, "") == key:
            return int(req)
    if key.startswith("0x"):
        return int(key, 16)
    return int(key, 16) if all(c in "0123456789abcdef" for c in key) else int(key)


def cmd_request(args: argparse.Namespace) -> int:
    bus = open_bus(args.channel, args.interface, args.bitrate)
    req_id = resolve_req_id(args.req_id)
    req_seq = args.req_seq & 0xFF

    drained = drain_bus(bus)
    if drained:
        print(f"(drained {drained} stale frame(s) from RX buffer)")

    payload = build_request(req_id, req_seq)
    tx = can.Message(
        arbitration_id=CAN_ID_SHUNT_REQUEST,
        data=payload,
        is_extended_id=False,
    )
    bus.send(tx)
    name = REQ_ID_NAMES.get(ReqId(req_id) if req_id in ReqId._value2member_map_ else None, f"0x{req_id:02X}")
    print(f"Sent 0x084  req_id={name} req_seq={req_seq}")
    print(f"  TX raw: {format_can_frame(tx)}")

    msg = recv_filtered(bus, [CAN_ID_SHUNT_RESPONSE], timeout=args.timeout)
    bus.shutdown()

    if msg is None:
        print(f"FAIL: no 0x0B1 response within {args.timeout * 1000:.0f} ms")
        print("Hint: run 'candump can0' in another terminal while requesting.")
        return 1

    print(f"  RX raw: {format_can_frame(msg)}")
    rsp = parse_shunt_response(bytes(msg.data))
    print(f"Recv 0x0B1  {format_shunt_response(rsp)}")

    if rsp.req_id != req_id or rsp.req_seq != req_seq:
        print("FAIL: req_id / req_seq mismatch")
        if rsp.req_id == 0 and rsp.req_seq == 0 and rsp.result == RspResult.UNSUPPORTED:
            print(
                "Hint: PSoC answered with req_id=0 (unsupported). "
                "0x084 may not be received — check candump shows 084 TX and 0B1 RX bytes."
            )
        return 1
    if rsp.result != RspResult.OK:
        print(f"FAIL: result={rsp.result_name}")
        return 1
    print("OK")
    return 0


def resolve_can_id(name: str) -> int:
    key = name.strip().lower()
    if key in ("0x101", "101", "motor", "motor_cmd"):
        return CAN_ID_MOTOR_CMD
    if key in ("0x080", "080", "motor_alt"):
        return CAN_ID_MOTOR_CMD_ALT
    if key.startswith("0x"):
        return int(key, 16)
    return int(key, 16)


def cmd_activate(args: argparse.Namespace) -> int:
    """PSoC を Active 表示へ遷移させるモータ制御フレームを送信する。"""
    bus = open_bus(args.channel, args.interface, args.bitrate)
    can_id = resolve_can_id(args.can_id)
    b_dev = args.dev

    if b_dev not in (1, 2, 3):
        print("FAIL: --dev must be 1, 2, or 3 (bDev field)", file=sys.stderr)
        bus.shutdown()
        return 1

    payload = build_motor_cmd(b_dev, speed=args.speed, acc=args.acc)
    tx = can.Message(
        arbitration_id=can_id,
        data=payload,
        is_extended_id=False,
    )
    data_hex = " ".join(f"{b:02X}" for b in payload)

    for i in range(args.count):
        bus.send(tx)
        print(
            f"Sent [{i + 1}/{args.count}] 0x{can_id:03X}  bDev={b_dev}  data=[{data_hex}]"
        )
        if i + 1 < args.count:
            time.sleep(args.interval)

    bus.shutdown()

    print("")
    print("Note: 'Sent' means TX to can0 only. Verify PSoC is on the bus:")
    print("  ./run.sh ping")
    print("  candump can0")
    print("PSoC LCD -> Active when: CAN received, bRaspInit=1, and iPhase==2.")
    return 0


def cmd_ping(args: argparse.Namespace) -> int:
    """PSoC からの周期フレーム 0x0B0 を短時間待ち、CAN 疎通を確認する。"""
    bus = open_bus(args.channel, args.interface, args.bitrate)
    print(f"Waiting up to {args.timeout}s for 0x0B0 from PSoC...")
    msg = recv_filtered(bus, [CAN_ID_BATTERY_STATUS], timeout=args.timeout)
    bus.shutdown()

    if msg is None:
        print("FAIL: no 0x0B0 from PSoC (check can_up, wiring, GND, 250kbps, PSoC power)")
        return 1

    status = parse_battery_status(bytes(msg.data))
    print(f"OK: PSoC is transmitting on CAN — {format_battery_status(status)}")
    return 0


def cmd_auto(args: argparse.Namespace) -> int:
    bus = open_bus(args.channel, args.interface, args.bitrate)
    failures = 0

    print("=== Auto test: periodic 0x0B0 ===")
    print(f"Waiting up to {args.wait_periodic}s for first 0x0B0...")
    msg = recv_filtered(bus, [CAN_ID_BATTERY_STATUS], timeout=args.wait_periodic)
    if msg is None:
        print("FAIL: no periodic frame received")
        bus.shutdown()
        return 1

    first = parse_battery_status(bytes(msg.data))
    print(f"OK  first frame: {format_battery_status(first)}")

    last_seq = first.seq
    frames = 1
    deadline = time.monotonic() + args.collect_periodic
    seq_gaps = 0
    while time.monotonic() < deadline:
        msg = recv_filtered(bus, [CAN_ID_BATTERY_STATUS], timeout=0.5)
        if msg is None:
            continue
        status = parse_battery_status(bytes(msg.data))
        frames += 1
        expected = (last_seq + 1) & 0xFFFF
        if status.seq != expected:
            seq_gaps += 1
            print(f"  WARN seq gap: got {status.seq}, expected {expected}")
        last_seq = status.seq

    print(f"Collected {frames} periodic frame(s) in {args.collect_periodic}s (seq_gaps={seq_gaps})")
    if frames < 2 and args.collect_periodic >= 4.0:
        print("WARN: expected more periodic frames (PSoC iShuntTxPeriodMs default is 5s)")

    print("\n=== Auto test: on-demand 0x084 -> 0x0B1 ===")
    test_ids = [
        ReqId.VOLTAGE,
        ReqId.CURRENT,
        ReqId.SOC,
        ReqId.STATUS,
        ReqId.ENERGY,
        ReqId.BASIC_SET,
    ]
    req_seq = 1
    for req_id in test_ids:
        name = REQ_ID_NAMES.get(req_id, f"0x{int(req_id):02X}")
        payload = build_request(int(req_id), req_seq)
        bus.send(
            can.Message(
                arbitration_id=CAN_ID_SHUNT_REQUEST,
                data=payload,
                is_extended_id=False,
            )
        )
        t0 = time.monotonic()
        rsp_msg = recv_filtered(bus, [CAN_ID_SHUNT_RESPONSE], timeout=args.timeout)
        elapsed_ms = (time.monotonic() - t0) * 1000

        if rsp_msg is None:
            print(f"FAIL  {name}: no response ({elapsed_ms:.0f} ms)")
            failures += 1
            req_seq += 1
            continue

        rsp = parse_shunt_response(bytes(rsp_msg.data))
        ok = (
            rsp.req_id == int(req_id)
            and rsp.req_seq == req_seq
            and rsp.result == RspResult.OK
        )
        mark = "OK" if ok else "FAIL"
        if not ok:
            failures += 1
        print(f"{mark}  {name}: {format_shunt_response(rsp)} ({elapsed_ms:.0f} ms)")
        req_seq += 1
        time.sleep(0.05)

    bus.shutdown()
    print(f"\n=== Result: {len(test_ids) - failures}/{len(test_ids)} on-demand tests passed ===")
    return 1 if failures else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="PSoC SmartShunt CAN tester (Raspberry Pi SocketCAN)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--channel",
        default="can0",
        help="CAN channel (default: can0)",
    )
    parser.add_argument(
        "--interface",
        default="socketcan",
        help="python-can interface (default: socketcan)",
    )
    parser.add_argument(
        "--bitrate",
        type=int,
        default=CAN_BITRATE_DEFAULT,
        help=f"CAN bitrate for socketcan setup hint (default: {CAN_BITRATE_DEFAULT})",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_listen = sub.add_parser("listen", help="Monitor periodic 0x0B0 frames")
    p_listen.set_defaults(func=cmd_listen)

    p_req = sub.add_parser("request", help="Send one 0x084 request and wait for 0x0B1")
    p_req.add_argument(
        "--req-id",
        required=True,
        help="Request id: voltage, current, soc, status, energy, basic_set, or 0xNN",
    )
    p_req.add_argument("--req-seq", type=int, default=1, help="Request sequence byte (default: 1)")
    p_req.add_argument("--timeout", type=float, default=1.0, help="Response timeout in seconds (default: 1.0)")
    p_req.set_defaults(func=cmd_request)

    p_activate = sub.add_parser(
        "activate",
        help="Send one motor command (0x101) to set PSoC bRaspInit (LCD Active)",
    )
    p_activate.add_argument(
        "--can-id",
        default="0x101",
        help="Motor command CAN ID: 0x101 (default) or 0x080",
    )
    p_activate.add_argument(
        "--dev",
        type=int,
        default=1,
        help="bDev byte[3]: 1=motor1, 2=motor2, 3=both (default: 1)",
    )
    p_activate.add_argument("--speed", type=int, default=0, help="speed field int16 (default: 0)")
    p_activate.add_argument("--acc", type=int, default=0, help="acc field int16 (default: 0)")
    p_activate.add_argument("--count", type=int, default=5, help="Number of frames to send (default: 5)")
    p_activate.add_argument(
        "--interval",
        type=float,
        default=0.5,
        help="Seconds between frames when --count > 1 (default: 0.5)",
    )
    p_activate.set_defaults(func=cmd_activate)

    p_ping = sub.add_parser("ping", help="Wait for 0x0B0 from PSoC to verify CAN link")
    p_ping.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Max wait for first 0x0B0 in seconds (default: 10)",
    )
    p_ping.set_defaults(func=cmd_ping)

    p_auto = sub.add_parser("auto", help="Run periodic + on-demand automated tests")
    p_auto.add_argument(
        "--wait-periodic",
        type=float,
        default=10.0,
        help="Max wait for first 0x0B0 in seconds (default: 10)",
    )
    p_auto.add_argument(
        "--collect-periodic",
        type=float,
        default=6.0,
        help="Duration to collect periodic frames after first (default: 6)",
    )
    p_auto.add_argument("--timeout", type=float, default=0.2, help="Per-request response timeout (default: 0.2)")
    p_auto.set_defaults(func=cmd_auto)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
