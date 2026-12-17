"""코콤 에너지(전기·가스·수도·온수·난방) 조회 패킷과 응답 파싱.

Home Assistant에 의존하지 않는 순수 모듈이라 단위 테스트로 그대로 검증할 수 있다.
패킷 형식은 공개 프로젝트 ``angkk2u/kocom_energy``가 기록한 실측값과 바이트 단위로
동일하게 맞췄다(같은 단지 서버 TCP 15000, 같은 헤더 키).

흐름:
    1) MENU 요청  -> 응답의 에너지 조회 유형(energy_disp_type) 확인
    2) ADDR 요청  -> 응답에서 동/호수 주소(town, dong, ho) 추출
    3) ENERGY 요청(0100 또는 0300) -> 사용량 응답 파싱

주의: 이 모듈의 요청 패킷은 town/dong/ho를 28바이트 패킷 머리(offset 12/16/20)에
넣는다. 앱이 실제로 그렇게 보내고, 단지 서버도 같은 자리에 돌려주기 때문이다.
"""
from __future__ import annotations

import datetime as _dt
import math
import struct

HEADER_KEY = 0x12345678
HEADER_SIZE = 28

MSG_MENU = 0x01100BB8
MSG_ADDR = 0x01100002
MSG_ENERGY_0100 = 0x01100078
MSG_ENERGY_0300 = 0x01100190
MSG_ERROR = 0x01100010  # 요청 거부/오류 응답(앱도 이 헤더를 보고 실패 처리한다)

# 에너지 조회 유형
DISP_TYPE_0100 = "0100"  # 전전월 / 지난달 / 이번달 × 5항목
DISP_TYPE_0300 = "0300"  # 이번달 × 5항목(+증감)
SUPPORTED_DISP_TYPES = (DISP_TYPE_0100, DISP_TYPE_0300)

PERIODS_0100 = ("two_months_ago", "last_month", "this_month")

# 0100 응답: 월 블록 140바이트, 그 안에 5항목 × 28바이트 레코드
# 0300 응답: 5항목 × 44바이트 레코드
LAYOUT_0100 = {
    "first": 32,        # 전전월 전기 레코드 시작(원시 패킷 기준 바이트)
    "month_stride": 140,
    "record_stride": 28,
    "ym_offset": 4,     # 레코드 안 'YYYYMM' 아스키 8바이트
    "ym_len": 8,
    "usage_offset": 20,  # 레코드 안 double 8바이트
    "utilities": ("electricity", "gas", "water", "hot_water", "heating"),
}
LAYOUT_0300 = {
    "first": 92,
    "record_stride": 44,
    "ym_offset": 4,     # 'YYYY-MM' 아스키 7바이트
    "ym_len": 7,
    "usage_offset": 24,
    "utilities": ("electricity", "water", "hot_water", "gas", "heating"),
}

# 사용량으로 볼 수 있는 범위(서버가 엉뚱한 값을 줄 때 걸러내는 용도)
_USAGE_MAX = 1e7


# ---------------------------------------------------------------------------
# 요청 패킷 조립
# ---------------------------------------------------------------------------
def _packet(msg_type: int, body: bytes, address=None) -> bytes:
    """28바이트 헤더 + body. address=(town, dong, ho) raw 2바이트씩."""
    head = bytearray(HEADER_SIZE)
    struct.pack_into("<3I", head, 0, HEADER_KEY, msg_type, len(body))
    if address is not None:
        town, dong, ho = address
        head[12:14] = bytes(town)[:2].ljust(2, b"\x00")
        head[16:18] = bytes(dong)[:2].ljust(2, b"\x00")
        head[20:22] = bytes(ho)[:2].ljust(2, b"\x00")
    return bytes(head) + body


def build_menu_request() -> bytes:
    """메뉴 정보 조회(에너지 조회 유형을 알려준다)."""
    return _packet(MSG_MENU, b"\x00\x00\x00\x00")


def build_addr_request() -> bytes:
    """주소 조회(동/호수)."""
    body = bytearray(32)
    struct.pack_into("<I", body, 4, 0x18)
    struct.pack_into("<I", body, 8, 0xF0)
    return _packet(MSG_ADDR, bytes(body))


def _month_shift(base: _dt.date, months: int) -> _dt.date:
    total = base.year * 12 + (base.month - 1) + months
    return _dt.date(total // 12, total % 12 + 1, 1)


def _months_0100(now: _dt.datetime) -> str:
    today = now.date().replace(day=1)
    return ",".join(
        _month_shift(today, delta).strftime("%Y%m") for delta in (-2, -1, 0)
    )


def _months_0300(now: _dt.datetime) -> str:
    return now.strftime("%Y-%m-00 00:00:00")


def build_energy_request(disp_type: str, address, now: _dt.datetime | None = None) -> bytes:
    """에너지 사용량 조회 패킷. address=(town, dong, ho) raw bytes."""
    now = now or _dt.datetime.now()
    if disp_type == DISP_TYPE_0100:
        months = _months_0100(now).encode("ascii")
        body = months.ljust(32, b"\x00")[:32]
        return _packet(MSG_ENERGY_0100, body, address)
    if disp_type == DISP_TYPE_0300:
        months = _months_0300(now).encode("ascii")
        body = struct.pack("<III", 2, 2, 1)
        body += months + b"\x00" + months + b"\x00" + b"1,2,3,4,5"
        body = body.ljust(72, b"\x00")[:72]
        return _packet(MSG_ENERGY_0300, body, address)
    raise ValueError(f"지원하지 않는 에너지 조회 유형: {disp_type!r}")


# ---------------------------------------------------------------------------
# 응답 해석
# ---------------------------------------------------------------------------
def packet_magic_ok(raw: bytes) -> bool:
    return len(raw) >= HEADER_SIZE and raw[:4] == struct.pack("<I", HEADER_KEY)


def read_disp_type(raw: bytes) -> str | None:
    """메뉴 응답에서 에너지 조회 유형 4자리('0100' 등)를 읽는다.

    앱은 원시 패킷을 16진수 문자열로 보고 96~100번째 문자를 잘라 '0100'과
    비교한다. 이는 바이트 48:50의 16진 표기이므로, 여기서는 그 두 바이트를
    hex()로 돌려준다.
    """
    if not packet_magic_ok(raw) or len(raw) < 50:
        return None
    value = raw[48:50].hex()
    return value if value.isdigit() else None


def read_address(raw: bytes):
    """주소 응답에서 (town, dong, ho) raw 2바이트를 읽는다(바이트 12/16/20)."""
    if not packet_magic_ok(raw) or len(raw) < 22:
        return None
    return bytes(raw[12:14]), bytes(raw[16:18]), bytes(raw[20:22])


def _read_ascii(raw: bytes, start: int, length: int) -> str:
    chunk = raw[start:start + length]
    return chunk.split(b"\x00")[0].decode("ascii", errors="ignore").strip()


def _read_usage(raw: bytes, start: int):
    chunk = raw[start:start + 8]
    if len(chunk) != 8:
        return None
    value = struct.unpack("<d", chunk)[0]
    if not math.isfinite(value) or value < 0 or value > _USAGE_MAX:
        return None
    return value


def hex_to_double(hex_string: str) -> float:
    """편의 함수: 16진수 문자열(8바이트)을 little-endian double로."""
    return struct.unpack("<d", bytes.fromhex(hex_string))[0]


def _parse_records(raw: bytes, layout, months: int) -> dict:
    first = layout["first"]
    utilities = layout["utilities"]
    values: dict[str, dict] = {name: {} for name in utilities}
    labels: dict[str, str] = {}

    if "month_stride" in layout:
        starts = [first + m * layout["month_stride"] for m in range(months)]
        period_names = PERIODS_0100
    else:
        starts = [first + i * layout["record_stride"] for i in range(len(utilities))]
        period_names = ("this_month",)

    # 0100은 월마다 5항목이 연속, 0300은 항목마다 레코드 하나
    if "month_stride" in layout:
        for period, month_start in zip(period_names, starts):
            for idx, name in enumerate(utilities):
                rec = month_start + idx * layout["record_stride"]
                if rec + 28 > len(raw):
                    continue
                values[name][period] = _read_usage(
                    raw, rec + layout["usage_offset"]
                )
                if name == utilities[0]:
                    label = _read_ascii(
                        raw, rec + layout["ym_offset"], layout["ym_len"]
                    )
                    if label:
                        labels[period] = label
    else:
        for idx, name in enumerate(utilities):
            rec = starts[idx]
            if rec + layout["usage_offset"] + 8 > len(raw):
                continue
            values[name]["this_month"] = _read_usage(
                raw, rec + layout["usage_offset"]
            )
            if name == utilities[0]:
                label = _read_ascii(raw, rec + layout["ym_offset"], layout["ym_len"])
                if label:
                    labels["this_month"] = label

    return {"months": labels, "values": values}


def parse_energy_response(raw: bytes, disp_type: str) -> dict:
    """에너지 응답 원시 패킷 -> 센서용 dict.

    반환 예(0100):
        {
          "supported": True,
          "energy_disp_type": "0100",
          "months": {"two_months_ago": "202610", "last_month": "202611",
                     "this_month": "202612"},
          "values": {"electricity": {"this_month": 123.4, ...}, ...},
        }
    어떤 이유로든 해석이 안 되면 ``supported`` False 또는 예외 없이 빈 값을 준다.
    """
    if disp_type not in SUPPORTED_DISP_TYPES:
        return {
            "supported": False,
            "energy_disp_type": disp_type,
            "months": {},
            "values": {},
            "reason": "unsupported_disp_type",
        }

    if not packet_magic_ok(raw):
        raise ValueError("에너지 응답 헤더가 올바르지 않습니다")

    layout = LAYOUT_0100 if disp_type == DISP_TYPE_0100 else LAYOUT_0300
    months = 3 if disp_type == DISP_TYPE_0100 else 1
    parsed = _parse_records(raw, layout, months)

    result = {
        "supported": True,
        "energy_disp_type": disp_type,
        "months": parsed["months"],
        "values": parsed["values"],
    }
    if not any(v for v in parsed["values"].values()):
        result["supported"] = True
        result["reason"] = "empty"
    return result


def usage_summary(values: dict) -> dict:
    """센서 속성용 요약(전월/전전월/전월 대비)."""
    this_month = values.get("this_month")
    last_month = values.get("last_month")
    attrs = {}
    if last_month is not None:
        attrs["last_month"] = last_month
    if values.get("two_months_ago") is not None:
        attrs["two_months_ago"] = values["two_months_ago"]
    if this_month is not None and last_month is not None:
        attrs["delta_from_last_month"] = round(this_month - last_month, 3)
    return attrs
