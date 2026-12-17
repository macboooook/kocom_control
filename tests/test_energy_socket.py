"""상시 소켓 위에서 에너지 조회가 기존 상태 폴링을 깨지 않는지 검증한다.

실제 단지 서버 대신 로컬 asyncio 서버가 BIND / ALIVE / DEVICE_LIST(INFO) /
VISIT / MENU / ADDR / ENERGY에 응답한다. 핵심 확인 사항:

* 에너지 조회가 같은 연결(재접속 없음)에서 이뤄진다.
* 에너지 조회 뒤에도 조명/난방 상태 조회가 그대로 동작한다.
* 에너지 응답이 없거나 거부/미지원/중간 끊김이어도 예외가 새지 않고 기존 조회는 산다.
"""
from __future__ import annotations

import asyncio
import contextlib
import struct
import unittest

import _support
from test_energy import MONTHS_0100, REF_0100, REF_0300, build_response

energy = _support.load_energy()
api = _support.load_api()

MSG_BIND = 0x01100000
MSG_CONTROL = 0x01100002
MSG_VISIT = 0x01100041
MSG_VISIT_ACK = 0x01100042
MSG_MENU = energy.MSG_MENU
MSG_ENERGY_0100 = energy.MSG_ENERGY_0100
MSG_ERROR = energy.MSG_ERROR

USAGE_0100 = {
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
USAGE_0300 = {"this_month": {
    "electricity": 154.63, "water": 3.3, "hot_water": 1.5,
    "gas": 6.2, "heating": 8.9,
}}


def _packet(msg_type: int, body: bytes) -> bytes:
    return struct.pack("<3I", energy.HEADER_KEY, msg_type, len(body)) + bytes(16) + body


class FakeKocomServer:
    """단지 서버 흉내. energy_mode로 에너지 응답 방식을 바꾼다."""

    def __init__(self, disp: bytes = b"\x01\x00", energy_mode: str = "ok"):
        self.disp = disp
        self.energy_mode = energy_mode  # ok | silent | close | error
        self.connections = 0
        self.requests = []
        self.server = None
        self.port = None

    async def start(self):
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    def _respond(self, msg_type: int, body: bytes):
        if msg_type == MSG_BIND:
            return _packet(MSG_BIND, b"\x00\x00\x00\x00")
        if msg_type == MSG_CONTROL:
            if len(body) >= 28 and struct.unpack_from("<I", body, 24)[0] == 4 and body[12]:
                out = bytearray(32)          # INFO: 조명/난방 상태
                out[11] = 0
                out[12] = body[12]
                out[13] = body[13]
                out[15] = 1 if body[12] == 2 else 0   # 난방 켜짐
                out[17] = 0x03                        # 조명 2채널 on
                out[18] = 22                          # 현재 온도
                out[19] = 24                          # 설정 온도
                return _packet(MSG_CONTROL, bytes(out))
            if struct.unpack_from("<I", body, 4)[0] == 0x18:
                raw = bytearray(28 + 22)     # ADDR: 동/호수
                struct.pack_into("<3I", raw, 0, energy.HEADER_KEY, MSG_CONTROL, 22)
                raw[12:14] = b"\x00\x07"
                raw[16:18] = b"\x00\x03"
                raw[20:22] = b"\x00\x15"
                return bytes(raw)
            return _packet(MSG_CONTROL, bytes(32))
        if msg_type == MSG_MENU:
            if self.energy_mode == "error":
                return _packet(MSG_ERROR, b"\x00\x00\x00\x00")
            raw = bytearray(28 + 22)
            struct.pack_into("<3I", raw, 0, energy.HEADER_KEY, MSG_MENU, 22)
            raw[48:50] = self.disp
            return bytes(raw)
        if msg_type in (MSG_ENERGY_0100, energy.MSG_ENERGY_0300):
            if self.energy_mode in ("silent", "error"):
                return None
            if self.energy_mode == "close":
                raise ConnectionAbortedError
            if msg_type == MSG_ENERGY_0100:
                return build_response(
                    MSG_ENERGY_0100, REF_0100, MONTHS_0100, USAGE_0100,
                    label_len=8, usage_off=40,
                )
            return build_response(
                energy.MSG_ENERGY_0300, REF_0300, {"this_month": "2026-12"},
                USAGE_0300, label_len=7, usage_off=48,
            )
        if msg_type == MSG_VISIT:
            ack = bytearray(96)
            struct.pack_into("<i", ack, 8, 0)
            ack[16:21] = b"visit"
            return _packet(MSG_VISIT_ACK, bytes(ack))
        return None

    async def _handle(self, reader, writer):
        self.connections += 1
        try:
            while True:
                hdr = await reader.readexactly(28)
                _magic, msg_type, body_len = struct.unpack("<3I", hdr[:12])
                body = await reader.readexactly(body_len) if body_len else b""
                self.requests.append(msg_type)
                try:
                    reply = self._respond(msg_type, body)
                except ConnectionAbortedError:
                    writer.close()
                    return
                if reply:
                    writer.write(reply)
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            writer.close()


@contextlib.asynccontextmanager
async def fake_server(**kwargs):
    server = FakeKocomServer(**kwargs)
    await server.start()
    try:
        yield server
    finally:
        await server.stop()


@contextlib.asynccontextmanager
async def kocom_client(server):
    """포트 고정(15000) 대신 가짜 서버 포트로 붙는 클라이언트."""
    original = asyncio.open_connection

    async def patched(host, port, *args, **kw):
        return await original(host, server.port, *args, **kw)

    asyncio.open_connection = patched
    client = api.KocomClient("127.0.0.1", "user", "pass")
    try:
        yield client
    finally:
        await client.close()
        asyncio.open_connection = original


class EnergySocketTest(unittest.IsolatedAsyncioTestCase):
    async def test_states_and_energy_share_one_connection(self):
        async with fake_server() as server, kocom_client(server) as client:
            states = await client.fetch_states([(1, 0x10), (2, 0x10)])
            self.assertEqual(states[(1, 0x10)][12], 1)
            self.assertEqual(states[(1, 0x10)][17], 0x03)
            self.assertEqual(states[(2, 0x10)][19], 24)

            result = await client.fetch_energy()
            self.assertIsNotNone(result)
            self.assertTrue(result["supported"])
            self.assertEqual(result["energy_disp_type"], "0100")
            self.assertAlmostEqual(
                result["values"]["electricity"]["this_month"], 154.63, places=6
            )
            self.assertAlmostEqual(
                result["values"]["heating"]["last_month"], 21.7, places=6
            )
            self.assertEqual(result["months"]["two_months_ago"], "202610")

            # 에너지 조회 뒤에도 같은 소켓으로 상태 조회가 계속된다.
            states2 = await client.fetch_states([(2, 0x04)])
            self.assertEqual(states2[(2, 0x04)][19], 24)
            self.assertEqual(server.connections, 1)

    async def test_0300_type(self):
        async with fake_server(disp=b"\x03\x00") as server, kocom_client(server) as client:
            result = await client.fetch_energy()
            self.assertEqual(result["energy_disp_type"], "0300")
            self.assertAlmostEqual(result["values"]["gas"]["this_month"], 6.2, places=6)
            self.assertAlmostEqual(
                result["values"]["electricity"]["this_month"], 154.63, places=6
            )
            self.assertEqual(result["months"], {"this_month": "2026-12"})

    async def test_unsupported_type_keeps_other_entities_alive(self):
        async with fake_server(disp=b"\x02\x00") as server, kocom_client(server) as client:
            result = await client.fetch_energy()
            self.assertIsNotNone(result)
            self.assertFalse(result["supported"])
            self.assertEqual(result["energy_disp_type"], "0200")
            states = await client.fetch_states([(1, 0x10)])
            self.assertEqual(states[(1, 0x10)][12], 1)

    async def test_silent_energy_server_returns_none(self):
        async with fake_server(energy_mode="silent") as server, kocom_client(server) as client:
            self.assertIsNone(await client.fetch_energy())
            states = await client.fetch_states([(1, 0x10)])
            self.assertEqual(states[(1, 0x10)][12], 1)

    async def test_rejected_menu_request(self):
        async with fake_server(energy_mode="error") as server, kocom_client(server) as client:
            self.assertIsNone(await client.fetch_energy())
            states = await client.fetch_states([(1, 0x10)])
            self.assertEqual(states[(1, 0x10)][12], 1)

    async def test_connection_dropped_during_energy(self):
        async with fake_server(energy_mode="close") as server, kocom_client(server) as client:
            self.assertIsNone(await client.fetch_energy())
            states = await client.fetch_states([(1, 0x10)])
            self.assertEqual(states[(1, 0x10)][12], 1)

    async def test_energy_keeps_last_value_after_failure(self):
        async with fake_server() as server, kocom_client(server) as client:
            first = await client.fetch_energy()
            self.assertTrue(first["supported"])
            server.energy_mode = "silent"
            second = await client.fetch_energy()
            self.assertEqual(second, first)  # 마지막 성공값 유지


if __name__ == "__main__":
    unittest.main(verbosity=2)
