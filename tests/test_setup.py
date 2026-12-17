"""__init__.py 배선 스모크 테스트 (HA 스텁 + 가짜 단지 서버).

설정 진입 -> 플랫폼 포워딩(sensor 포함) -> 백그라운드 첫 에너지 조회 ->
언로드까지 실제 코드 경로를 그대로 돈다. 조회 실패가 설정을 막지 않는지도 본다.
"""
from __future__ import annotations

import asyncio
import unittest

import _support
from test_energy_socket import fake_server, kocom_client  # noqa: F401 (패치 재사용)

_support.install_ha_stubs()
energy = _support.load_energy()
pkg = _support.load_init()


class FakeConfigEntries:
    def __init__(self):
        self.platforms = None

    async def async_forward_entry_setups(self, entry, platforms):
        self.platforms = platforms
        return True

    async def async_unload_platforms(self, entry, platforms):
        return True


class FakeBus:
    def __init__(self):
        self.events = []

    def async_fire(self, event, data=None):
        self.events.append((event, data))


class FakeConfig:
    def path(self, *parts):
        return "/tmp/" + "/".join(str(p) for p in parts)


class FakeHass:
    def __init__(self):
        self.data = {}
        self.config_entries = FakeConfigEntries()
        self.bus = FakeBus()
        self.config = FakeConfig()
        self.tasks = []

    def async_create_task(self, coro, *args, **kwargs):
        self.tasks.append(coro)

    async def run_background_tasks(self):
        for coro in self.tasks:
            await coro
        self.tasks.clear()


class FakeEntry:
    def __init__(self, ip="127.0.0.1"):
        self.entry_id = "test-entry"
        self.data = {
            "ip": ip,
            "username": "user",
            "password": "pass",
            "phone": "",
        }
        self.options = {}


async def _no_sleep(_seconds=0):
    return None


class SetupTest(unittest.IsolatedAsyncioTestCase):
    async def test_setup_registers_sensor_platform_and_fills_energy(self):
        async with fake_server() as server:
            original = asyncio.open_connection

            async def patched(host, port, *args, **kw):
                return await original(host, server.port, *args, **kw)

            asyncio.open_connection = patched
            sleep_original = asyncio.sleep
            asyncio.sleep = _no_sleep
            try:
                hass = FakeHass()
                entry = FakeEntry()
                self.assertTrue(await pkg.async_setup_entry(hass, entry))

                self.assertIn("sensor", [str(p) for p in hass.config_entries.platforms])
                data = hass.data[pkg.DOMAIN][entry.entry_id]
                self.assertIn("energy", data)
                # 설정 단계에서는 에너지를 조회하지 않는다.
                self.assertIsNone(data["energy"]["data"])

                # 3초 뒤 첫 조회 태스크
                self.assertEqual(len(hass.tasks), 1)
                await hass.run_background_tasks()
                self.assertTrue(data["energy"]["data"]["supported"])
                self.assertEqual(data["energy"]["disp_type"], "0100")
                self.assertIsNone(data["energy"]["error"])

                self.assertTrue(await pkg.async_unload_entry(hass, entry))
            finally:
                asyncio.sleep = sleep_original
                asyncio.open_connection = original

    async def test_setup_survives_unsupported_energy(self):
        async with fake_server(disp=b"\x02\x00") as server:
            original = asyncio.open_connection

            async def patched(host, port, *args, **kw):
                return await original(host, server.port, *args, **kw)

            asyncio.open_connection = patched
            sleep_original = asyncio.sleep
            asyncio.sleep = _no_sleep
            try:
                hass = FakeHass()
                entry = FakeEntry()
                self.assertTrue(await pkg.async_setup_entry(hass, entry))
                await hass.run_background_tasks()
                state = hass.data[pkg.DOMAIN][entry.entry_id]["energy"]
                self.assertEqual(state["error"], "unsupported")
                self.assertEqual(state["disp_type"], "0200")
                # 소켓을 닫아 두어야 테스트 종료 시 이벤트 루프가 깔끔하게 끝난다.
                self.assertTrue(await pkg.async_unload_entry(hass, entry))
            finally:
                asyncio.sleep = sleep_original
                asyncio.open_connection = original

    async def test_setup_survives_unreachable_server(self):
        # 서버 없이 연결 실패해도 설정은 실패하지 않아야 한다.
        original = asyncio.open_connection

        async def failing(host, port, *args, **kw):
            raise ConnectionRefusedError("no server")

        asyncio.open_connection = failing
        try:
            hass = FakeHass()
            entry = FakeEntry()
            # 첫 상태 조회는 UpdateFailed -> ConfigEntryNotReady 계열 예외
            with self.assertRaises(Exception):
                await pkg.async_setup_entry(hass, entry)
        finally:
            asyncio.open_connection = original


if __name__ == "__main__":
    unittest.main(verbosity=2)
