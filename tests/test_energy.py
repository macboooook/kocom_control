"""에너지 패킷 조립/파싱 단위 테스트 (Home Assistant 불필요).

기준 오프셋은 공개 프로젝트 ``angkk2u/kocom_energy``가 기록한 '응답 16진 문자열'
인덱스이며, 여기서는 그 값을 그대로 신뢰해 합성 패킷을 만들고 파서가 같은 값을
읽어내는지 확인한다. 즉 레이아웃 상수를 테스트가 독립적으로 검증한다.
"""
from __future__ import annotations

import datetime as dt
import struct
import unittest

import _support  # noqa: F401  (same directory; keeps sys.path consistent)

energy = _support.load_energy()

# --- 참조 구현이 쓰는 응답 오프셋(16진 문자열 인덱스) -------------------------
REF_0100 = {
    "two_months_ago": {
        "electricity": 64, "gas": 120, "water": 176,
        "hot_water": 232, "heating": 288,
    },
    "last_month": {
        "electricity": 344, "gas": 400, "water": 456,
        "hot_water": 512, "heating": 568,
    },
    "this_month": {
        "electricity": 624, "gas": 680, "water": 736,
        "hot_water": 792, "heating": 848,
    },
}
REF_0300 = {
    "this_month": {
        "electricity": 184, "water": 272, "hot_water": 360,
        "gas": 448, "heating": 536,
    },
}

MONTHS_0100 = {"two_months_ago": "202610", "last_month": "202611", "this_month": "202612"}


def build_response(msg_type, offsets, labels, usage, utc=8, label_len=8, usage_off=40):
    """참조 오프셋(16진 문자)으로 합성 응답 패킷을 만든다."""
    last = max(o for group in offsets.values() for o in group.values())
    raw = bytearray((last + usage_off) // 2 + 16)
    struct.pack_into("<3I", raw, 0, energy.HEADER_KEY, msg_type, len(raw) - 28)
    for period, items in offsets.items():
        for name, start in items.items():
            base = start // 2
            raw[base + 4:base + 4 + label_len] = (
                labels[period].encode("ascii").ljust(label_len, b"\x00")
            )
            struct.pack_into("<d", raw, base + usage_off // 2, usage[period][name])
    return bytes(raw)


class RequestPacketTest(unittest.TestCase):
    """앱과 바이트 단위로 같은 요청을 만드는지."""

    def test_menu_request_matches_reference(self):
        expected = (
            "78563412b80b100104000000"
            "00000000000000000000000000000000"
            "00000000"
        )
        self.assertEqual(energy.build_menu_request().hex(), expected)

    def test_addr_request_matches_reference(self):
        expected = (
            "785634120200100120000000"
            "00000000000000000000000000000000"
            "0000000018000000f0000000"
            + "00" * 20
        )
        self.assertEqual(energy.build_addr_request().hex(), expected)

    def test_energy_request_0100_matches_reference(self):
        now = dt.datetime(2026, 12, 17, 20, 0, 0)
        pkt = energy.build_energy_request(
            "0100", (b"\x12\x34", b"\x56\x78", b"\x90\x12"), now=now
        )
        months = "202610,202611,202612"
        expected = (
            "785634127800100120000000"
            "12340000567800009012" "000000000000"
            + months.encode().hex()
            + "00" * 12
        )
        self.assertEqual(pkt.hex(), expected)
        self.assertEqual(len(pkt), 60)  # 헤더 28 + 본문 32
        self.assertEqual(struct.unpack_from("<I", pkt, 8)[0], 32)

    def test_energy_request_0300_matches_reference(self):
        now = dt.datetime(2026, 12, 17, 20, 0, 0)
        pkt = energy.build_energy_request(
            "0300", (b"\x12\x34", b"\x56\x78", b"\x90\x12"), now=now
        )
        months = "2026-12-00 00:00:00"
        expected = (
            "785634129001100148000000"
            "12340000567800009012" "000000000000"
            "02000000" "02000000" "01000000"
            + months.encode().hex() + "00"
            + months.encode().hex() + "00"
            + b"1,2,3,4,5".hex()
            + "00" * 11
        )
        self.assertEqual(pkt.hex(), expected)
        self.assertEqual(len(pkt), 100)  # 헤더 28 + 본문 72

    def test_unsupported_type_raises(self):
        with self.assertRaises(ValueError):
            energy.build_energy_request("0200", (b"\0\0",) * 3)

    def test_month_rollover_across_year(self):
        now = dt.datetime(2026, 1, 5, 9, 0, 0)
        pkt = energy.build_energy_request("0100", (b"\0\0",) * 3, now=now)
        self.assertIn("202511,202512,202601".encode().hex(), pkt.hex())


class DispTypeTest(unittest.TestCase):
    def _menu(self, code: bytes) -> bytes:
        raw = bytearray(28 + 22)
        struct.pack_into("<3I", raw, 0, energy.HEADER_KEY, energy.MSG_MENU, 22)
        raw[48:50] = code
        return bytes(raw)

    def test_reads_0100(self):
        self.assertEqual(energy.read_disp_type(self._menu(b"\x01\x00")), "0100")

    def test_reads_0300(self):
        self.assertEqual(energy.read_disp_type(self._menu(b"\x03\x00")), "0300")

    def test_reads_unknown_0200(self):
        self.assertEqual(energy.read_disp_type(self._menu(b"\x02\x00")), "0200")

    def test_short_packet_is_none(self):
        self.assertIsNone(energy.read_disp_type(b"\x78\x56\x34\x12"))


class AddressTest(unittest.TestCase):
    def test_reads_address_bytes(self):
        raw = bytearray(28 + 22)
        struct.pack_into("<3I", raw, 0, energy.HEADER_KEY, energy.MSG_ADDR, 22)
        raw[12:14] = b"\x00\x07"
        raw[16:18] = b"\x00\x03"
        raw[20:22] = b"\x00\x15"
        self.assertEqual(
            energy.read_address(bytes(raw)),
            (b"\x00\x07", b"\x00\x03", b"\x00\x15"),
        )

    def test_short_packet_is_none(self):
        self.assertIsNone(energy.read_address(b"\x78\x56\x34\x12" + b"\x00" * 10))


class Parse0100Test(unittest.TestCase):
    def setUp(self):
        self.usage = {
            "two_months_ago": {
                "electricity": 301.51, "gas": 12.0, "water": 7.5,
                "hot_water": 3.25, "heating": 0.0,
            },
            "last_month": {
                "electricity": 288.2, "gas": 18.4, "water": 9.1,
                "hot_water": 4.0, "heating": 21.7,
            },
            "this_month": {
                "electricity": 154.63, "gas": 6.2, "water": 3.3,
                "hot_water": 1.5, "heating": 8.9,
            },
        }
        self.raw = build_response(
            energy.MSG_ENERGY_0100, REF_0100, MONTHS_0100, self.usage,
            label_len=8, usage_off=40,
        )

    def test_parses_all_three_months(self):
        result = energy.parse_energy_response(self.raw, "0100")
        self.assertTrue(result["supported"])
        self.assertEqual(result["energy_disp_type"], "0100")
        self.assertEqual(result["months"], MONTHS_0100)
        for name, per_period in self.usage.items():
            for util, value in per_period.items():
                self.assertAlmostEqual(result["values"][util][name], value, places=6)

    def test_summary_delta(self):
        result = energy.parse_energy_response(self.raw, "0100")
        summary = energy.usage_summary(result["values"]["electricity"])
        self.assertAlmostEqual(summary["last_month"], 288.2, places=6)
        self.assertAlmostEqual(summary["two_months_ago"], 301.51, places=6)
        self.assertAlmostEqual(
            summary["delta_from_last_month"], 154.63 - 288.2, places=3
        )

    def test_truncated_packet_does_not_raise(self):
        # 짧은 응답: 예외 없이 읽을 수 있는 레코드만 채운다.
        result = energy.parse_energy_response(self.raw[:120], "0100")
        self.assertTrue(result["supported"])
        values = result["values"]["electricity"]
        self.assertEqual(values.get("two_months_ago"), 301.51)
        self.assertNotIn("this_month", values)

    def test_bad_magic_raises_value_error(self):
        with self.assertRaises(ValueError):
            energy.parse_energy_response(b"\x00" * 400, "0100")

    def test_absurd_double_is_dropped(self):
        raw = bytearray(self.raw)
        base = REF_0100["this_month"]["electricity"] // 2
        struct.pack_into("<d", raw, base + 20, float("nan"))
        result = energy.parse_energy_response(bytes(raw), "0100")
        self.assertIsNone(result["values"]["electricity"]["this_month"])


class Parse0300Test(unittest.TestCase):
    def setUp(self):
        self.usage = {
            "this_month": {
                "electricity": 154.63, "water": 3.3, "hot_water": 1.5,
                "gas": 6.2, "heating": 8.9,
            }
        }
        self.raw = build_response(
            energy.MSG_ENERGY_0300, REF_0300, {"this_month": "2026-12"},
            self.usage, label_len=7, usage_off=48,
        )

    def test_parses_this_month_in_reference_order(self):
        result = energy.parse_energy_response(self.raw, "0300")
        self.assertTrue(result["supported"])
        self.assertEqual(result["months"], {"this_month": "2026-12"})
        for util, value in self.usage["this_month"].items():
            self.assertAlmostEqual(result["values"][util]["this_month"], value, places=6)

    def test_no_last_month_attribute(self):
        result = energy.parse_energy_response(self.raw, "0300")
        self.assertEqual(
            energy.usage_summary(result["values"]["gas"]),
            {},  # 0300은 이번달만 준다
        )


class UnsupportedTypeTest(unittest.TestCase):
    def test_0200_is_flagged_not_raised(self):
        result = energy.parse_energy_response(b"\x78\x56\x34\x12" + b"\0" * 400, "0200")
        self.assertFalse(result["supported"])
        self.assertEqual(result["reason"], "unsupported_disp_type")
        self.assertEqual(result["values"], {})


class HelperTest(unittest.TestCase):
    def test_hex_to_double_matches_struct(self):
        packed = struct.pack("<d", 123.456).hex()
        self.assertAlmostEqual(energy.hex_to_double(packed), 123.456, places=9)

    def test_packet_magic(self):
        self.assertTrue(energy.packet_magic_ok(struct.pack("<I", energy.HEADER_KEY) + b"\0" * 30))
        self.assertFalse(energy.packet_magic_ok(b"\0" * 34))


if __name__ == "__main__":
    unittest.main(verbosity=2)
