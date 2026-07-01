"""
PSoC スマートシャント CAN プロトコル (docs/CAN_SPECIFICATION.md 準拠)

CAN ID:
  0x0B0  PSoC -> 上位  周期通知 (電圧・電流・SOC)
  0x084  上位 -> PSoC  オンデマンド要求
  0x0B1  PSoC -> 上位  オンデマンド応答
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import Optional


CAN_ID_BATTERY_STATUS = 0x0B0
CAN_ID_SHUNT_REQUEST = 0x084
CAN_ID_SHUNT_RESPONSE = 0x0B1
CAN_ID_MOTOR_CMD = 0x101
CAN_ID_MOTOR_CMD_ALT = 0x080

CAN_BITRATE_DEFAULT = 250_000


class ShuntStatus(IntEnum):
    VALID = 0x01
    COMM_ERR = 0x02
    OVER_VOLT = 0x04
    UNDER_VOLT = 0x08
    OVER_CURRENT = 0x10


class ReqId(IntEnum):
    VOLTAGE = 0x01
    CURRENT = 0x02
    SOC = 0x03
    STATUS = 0x04
    ENERGY = 0x05
    BASIC_SET = 0x10


class RspResult(IntEnum):
    OK = 0x00
    UNSUPPORTED = 0x01
    INVALID = 0x02


REQ_ID_NAMES = {
    ReqId.VOLTAGE: "voltage",
    ReqId.CURRENT: "current",
    ReqId.SOC: "soc",
    ReqId.STATUS: "status",
    ReqId.ENERGY: "energy",
    ReqId.BASIC_SET: "basic_set",
}


@dataclass
class BatteryStatus:
    voltage_mV: int
    current_mA: int
    soc_percent: int
    status: int
    seq: int

    @property
    def voltage_V(self) -> float:
        return self.voltage_mV / 1000.0

    @property
    def current_A(self) -> float:
        return self.current_mA / 1000.0

    def status_flags(self) -> list[str]:
        flags = []
        for bit, name in (
            (ShuntStatus.VALID, "VALID"),
            (ShuntStatus.COMM_ERR, "COMM_ERR"),
            (ShuntStatus.OVER_VOLT, "OVER_VOLT"),
            (ShuntStatus.UNDER_VOLT, "UNDER_VOLT"),
            (ShuntStatus.OVER_CURRENT, "OVER_CURRENT"),
        ):
            if self.status & bit:
                flags.append(name)
        return flags or ["(none)"]


@dataclass
class ShuntResponse:
    req_id: int
    req_seq: int
    result: int
    raw_data: bytes
    data_len: int
    battery: Optional[BatteryStatus] = None
    value: Optional[int] = None

    @property
    def result_name(self) -> str:
        try:
            return RspResult(self.result).name
        except ValueError:
            return f"UNKNOWN(0x{self.result:02X})"


def parse_battery_status(data: bytes) -> BatteryStatus:
    if len(data) < 8:
        raise ValueError(f"0x0B0 requires 8 bytes, got {len(data)}")
    voltage_mV = (data[0] << 8) | data[1]
    current_mA = struct.unpack(">h", data[2:4])[0]
    return BatteryStatus(
        voltage_mV=voltage_mV,
        current_mA=current_mA,
        soc_percent=data[4],
        status=data[5],
        seq=(data[6] << 8) | data[7],
    )


def build_request(req_id: int, req_seq: int) -> bytes:
    return bytes([req_id & 0xFF, req_seq & 0xFF, 0, 0, 0, 0, 0, 0])


def build_motor_cmd(
    b_dev: int,
    *,
    sp: int = 0,
    dst: int = 0,
    b_act: int = 0,
    acc: int = 0,
    speed: int = 0,
) -> bytes:
    """
    モータ制御フレーム (0x101 / 0x080) を組み立てる。

    b_dev=1 または 2 で PSoC 側 bRaspInit=1 となり LCD が Active 表示へ遷移する。
    バイト配置は CAN_1_ReceiveMsgMotor_Cmd() と同じ (acc=LE, speed=BE)。
    """
    header = bytes(
        [
            sp & 0xFF,
            dst & 0xFF,
            b_act & 0xFF,
            b_dev & 0xFF,
        ]
    )
    return header + struct.pack("<h", int(acc)) + struct.pack(">h", int(speed))


def parse_shunt_response(data: bytes) -> ShuntResponse:
    if len(data) < 8:
        raise ValueError(f"0x0B1 requires 8 bytes, got {len(data)}")

    req_id = data[0]
    req_seq = data[1]
    result = data[2]

    if req_id == ReqId.BASIC_SET:
        voltage_mV = (data[3] << 8) | data[4]
        current_mA = struct.unpack(">h", data[5:7])[0]
        battery = BatteryStatus(
            voltage_mV=voltage_mV,
            current_mA=current_mA,
            soc_percent=data[7],
            status=0,
            seq=0,
        )
        return ShuntResponse(
            req_id=req_id,
            req_seq=req_seq,
            result=result,
            raw_data=data[3:8],
            data_len=5,
            battery=battery,
        )

    data_len = data[7]
    payload = data[3:7]
    value = int.from_bytes(payload, byteorder="little", signed=False)
    if data_len == 4 and req_id == ReqId.CURRENT:
        value = struct.unpack("<i", payload)[0]
    elif data_len == 1:
        value = payload[0]

    return ShuntResponse(
        req_id=req_id,
        req_seq=req_seq,
        result=result,
        raw_data=payload,
        data_len=data_len,
        value=value,
    )


def format_battery_status(msg: BatteryStatus) -> str:
    flags = ",".join(msg.status_flags())
    return (
        f"V={msg.voltage_V:.3f}V ({msg.voltage_mV}mV)  "
        f"I={msg.current_A:+.3f}A ({msg.current_mA:+d}mA)  "
        f"SOC={msg.soc_percent}%  status=0x{msg.status:02X}[{flags}]  seq={msg.seq}"
    )


def format_shunt_response(msg: ShuntResponse) -> str:
    name = REQ_ID_NAMES.get(ReqId(msg.req_id) if msg.req_id in ReqId._value2member_map_ else None, f"0x{msg.req_id:02X}")
    base = f"req={name} seq={msg.req_seq} result={msg.result_name}"
    if msg.battery is not None:
        return f"{base}  {format_battery_status(msg.battery)}"
    if msg.value is not None:
        if msg.req_id == ReqId.VOLTAGE:
            return f"{base}  value={msg.value} mV ({msg.value / 1000:.3f} V)"
        if msg.req_id == ReqId.CURRENT:
            return f"{base}  value={msg.value} mA ({msg.value / 1000:.3f} A)"
        if msg.req_id == ReqId.SOC:
            return f"{base}  value={msg.value} %"
        if msg.req_id == ReqId.ENERGY:
            return f"{base}  value={msg.value} Wh"
        if msg.req_id == ReqId.STATUS:
            flags = BatteryStatus(0, 0, 0, msg.value, 0).status_flags()
            return f"{base}  status=0x{msg.value:02X}[{','.join(flags)}]"
        return f"{base}  value={msg.value} (len={msg.data_len})"
    return base
