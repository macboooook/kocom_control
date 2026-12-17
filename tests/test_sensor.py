"""sensor.py 엔티티 동작 테스트 (Home Assistant 스텁 사용).

실제 HA 없이 엔티티를 만들어 상태/속성 계산만 확인한다.
"""
from __future__ import annotations

import datetime as dt
import unittest

import _support

_support.install_ha_stubs()
energy = _support.load_energy()
sensor = _support.load("sensor")


class FakeCoordinator:
    data = {}


def make_data(payload=None, error=None, last_ok=None, disp=None):
    return {
        "coordinator": FakeCoordinator(),
        "energy": {
            "data": payload,
            "disp_type": disp,
            "error": error,
            "last_ok": last_ok,
            "last_try": None,
        },
    }


PAYLOAD_0100 = {
    "supported": True,
    "energy_disp_type": "0100",
    "months": {
        "two_months_ago": "202610",
        "last_month": "202611",
        "this_month": "202612",
    },
    "values": {
        "electricity": {
            "two_months_ago": 301.51, "last_month": 288.2, "this_month": 154.63,
        },
        "gas": {"two_months_ago": 12.0, "last_month": 18.4, "this_month": 6.2},
        "water": {"two_months_ago": 7.5, "last_month": 9.1, "this_month": 3.3},
        "hot_water": {"two_months_ago": 3.25, "last_month": 4.0, "this_month": 1.5},
        "heating": {"two_months_ago": 0.0, "last_month": 21.7, "this_month": 8.9},
    },
}


def entity(key, **kwargs):
    _k, name, icon, unit, device_class = next(
        item for item in sensor.ENERGY_SENSORS if item[0] == key
    )
    return sensor.KocomEnergySensor(make_data(**kwargs), key, name, icon, unit, device_class)


class EnergySensorTest(unittest.TestCase):
    def test_values_and_attributes(self):
        ent = entity("electricity", payload=PAYLOAD_0100,
                     last_ok=dt.datetime(2026, 12, 17, 12, 0, 0), disp="0100")
        self.assertTrue(ent.available)
        self.assertAlmostEqual(ent.native_value, 154.63, places=6)
        attrs = ent.extra_state_attributes
        self.assertEqual(attrs["기준 월"], "202612")
        self.assertAlmostEqual(attrs["전월 사용량"], 288.2, places=6)
        self.assertAlmostEqual(attrs["전전월 사용량"], 301.51, places=6)
        self.assertAlmostEqual(attrs["전월 대비"], 154.63 - 288.2, places=3)
        self.assertEqual(attrs["에너지 조회 유형"], "0100")
        self.assertEqual(attrs["마지막 갱신"], "2026-12-17 12:00:00")

    def test_units_and_classes(self):
        self.assertEqual(entity("electricity", payload=PAYLOAD_0100)
                         ._attr_native_unit_of_measurement, "kWh")
        self.assertEqual(entity("gas", payload=PAYLOAD_0100)
                         ._attr_native_unit_of_measurement, "m³")
        self.assertEqual(entity("water", payload=PAYLOAD_0100)._attr_device_class, "water")
        self.assertEqual(entity("heating", payload=PAYLOAD_0100)
                         ._attr_native_unit_of_measurement, None)

    def test_no_data_is_unavailable(self):
        ent = entity("electricity")
        self.assertFalse(ent.available)
        self.assertIsNone(ent.native_value)

    def test_unsupported_type_is_unavailable(self):
        payload = {"supported": False, "energy_disp_type": "0200",
                   "months": {}, "values": {}}
        ent = entity("gas", payload=payload, error="unsupported", disp="0200")
        self.assertFalse(ent.available)
        self.assertIsNone(ent.native_value)

    def test_missing_periods_do_not_break_attributes(self):
        payload = {
            "supported": True, "energy_disp_type": "0300",
            "months": {"this_month": "2026-12"},
            "values": {"electricity": {"this_month": 154.63}},
        }
        attrs = entity("electricity", payload=payload, disp="0300").extra_state_attributes
        self.assertEqual(attrs["기준 월"], "2026-12")
        self.assertNotIn("전월 사용량", attrs)
        self.assertNotIn("전월 대비", attrs)

    def test_integer_value_is_displayed_cleanly(self):
        payload = {
            "supported": True, "energy_disp_type": "0100", "months": {},
            "values": {"gas": {"this_month": 12.0}},
        }
        self.assertEqual(entity("gas", payload=payload).native_value, 12)


class StatusSensorTest(unittest.TestCase):
    def test_ok(self):
        ent = sensor.KocomEnergyStatusSensor(
            make_data(payload=PAYLOAD_0100, disp="0100")
        )
        self.assertEqual(ent.native_value, "ok")
        self.assertEqual(ent.extra_state_attributes["에너지 조회 유형"], "0100")
        self.assertEqual(ent.extra_state_attributes["조회 주기(분)"], 30)

    def test_unsupported(self):
        payload = {"supported": False, "energy_disp_type": "0200",
                   "months": {}, "values": {}}
        ent = sensor.KocomEnergyStatusSensor(
            make_data(payload=payload, error="unsupported", disp="0200")
        )
        self.assertEqual(ent.native_value, "unsupported")
        self.assertIn("지원되지 않습니다", ent.extra_state_attributes["설명"])

    def test_error(self):
        ent = sensor.KocomEnergyStatusSensor(make_data(error="no response"))
        self.assertEqual(ent.native_value, "error")
        self.assertEqual(ent.extra_state_attributes["마지막 오류"], "no response")

    def test_pending(self):
        ent = sensor.KocomEnergyStatusSensor(make_data())
        self.assertEqual(ent.native_value, "pending")


class CoverageTest(unittest.TestCase):
    def test_all_parsed_utilities_have_sensors(self):
        keys = {k for k, *_ in sensor.ENERGY_SENSORS}
        for layout in (energy.LAYOUT_0100, energy.LAYOUT_0300):
            for name in layout["utilities"]:
                self.assertIn(name, keys)


if __name__ == "__main__":
    unittest.main(verbosity=2)
