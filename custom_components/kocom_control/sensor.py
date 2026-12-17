"""Kocom energy sensors (전기·가스·수도·온수·난방).

에너지 데이터는 같은 상시 소켓으로 ``KocomClient.fetch_energy()``가 주기적으로
가져와 ``hass.data[DOMAIN][entry_id]["energy"]``에 담는다. 이 플랫폼은 그 값을
읽어 센서로 노출만 한다. 조회가 실패하거나 서버가 미지원 유형(0200 등)을 주면
센서는 unknown/미지원으로 남고 조명·난방·스위치·카메라는 그대로 동작한다.
"""
from __future__ import annotations

import logging

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, ENERGY_SCAN_INTERVAL_SECONDS

_LOGGER = logging.getLogger(__name__)

# key, 이름, 아이콘, 단위, device_class
ENERGY_SENSORS = (
    (
        "electricity",
        "코콤 전기 사용량",
        "mdi:flash",
        UnitOfEnergy.KILO_WATT_HOUR,
        SensorDeviceClass.ENERGY,
    ),
    (
        "gas",
        "코콤 가스 사용량",
        "mdi:fire",
        UnitOfVolume.CUBIC_METERS,
        SensorDeviceClass.GAS,
    ),
    (
        "water",
        "코콤 수도 사용량",
        "mdi:water",
        UnitOfVolume.CUBIC_METERS,
        SensorDeviceClass.WATER,
    ),
    ("hot_water", "코콤 온수 사용량", "mdi:water-boiler", None, None),
    ("heating", "코콤 난방 사용량", "mdi:radiator", None, None),
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    entities = [
        KocomEnergySensor(data, key, name, icon, unit, device_class)
        for key, name, icon, unit, device_class in ENERGY_SENSORS
    ]
    entities.append(KocomEnergyStatusSensor(data))
    async_add_entities(entities)


def _payload(data) -> dict:
    return (data or {}).get("data") or {}


def _values(data, key: str) -> dict:
    return (_payload(data).get("values") or {}).get(key) or {}


def _fmt(value):
    """사용량 표시용(불필요한 소수점 제거)."""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return round(value, 3) if isinstance(value, float) else value


class KocomEnergySensor(CoordinatorEntity, SensorEntity):
    """이번 달 사용량 센서. 전월/전전월 값은 속성으로 제공."""

    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, data, key, name, icon, unit, device_class):
        super().__init__(data["coordinator"])
        self._energy = data["energy"]
        self._key = key
        self._attr_name = name
        self._attr_unique_id = f"kocom_energy_{key}"
        self._attr_icon = icon
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class

    @property
    def available(self) -> bool:
        if not self._energy.get("data"):
            return False
        return bool(_values(self._energy, self._key))

    @property
    def native_value(self):
        return _fmt(_values(self._energy, self._key).get("this_month"))

    @property
    def extra_state_attributes(self):
        payload = _payload(self._energy)
        values = _values(self._energy, self._key)
        months = payload.get("months") or {}

        attrs = {}
        if months.get("this_month"):
            attrs["기준 월"] = months["this_month"]
        if values.get("last_month") is not None:
            attrs["전월 사용량"] = _fmt(values["last_month"])
        if values.get("two_months_ago") is not None:
            attrs["전전월 사용량"] = _fmt(values["two_months_ago"])
        if values.get("this_month") is not None and values.get("last_month") is not None:
            attrs["전월 대비"] = _fmt(values["this_month"] - values["last_month"])
        if payload.get("energy_disp_type"):
            attrs["에너지 조회 유형"] = payload["energy_disp_type"]
        if self._energy.get("last_ok"):
            attrs["마지막 갱신"] = self._energy["last_ok"].strftime("%Y-%m-%d %H:%M:%S")
        return attrs


class KocomEnergyStatusSensor(CoordinatorEntity, SensorEntity):
    """에너지 조회 상태(ok / unsupported / error / pending)."""

    _attr_name = "코콤 에너지 조회"
    _attr_unique_id = "kocom_energy_status"
    _attr_icon = "mdi:transmission-tower"

    def __init__(self, data):
        super().__init__(data["coordinator"])
        self._energy = data["energy"]

    @property
    def native_value(self):
        state = self._energy
        if state.get("error") == "unsupported":
            return "unsupported"
        if state.get("error"):
            return "error"
        if state.get("data"):
            return "ok"
        return "pending"

    @property
    def extra_state_attributes(self):
        state = self._energy
        payload = _payload(state)
        attrs = {
            "에너지 조회 유형": state.get("disp_type") or "-",
            "조회 주기(분)": int(ENERGY_SCAN_INTERVAL_SECONDS / 60),
        }
        if state.get("last_ok"):
            attrs["마지막 성공"] = state["last_ok"].strftime("%Y-%m-%d %H:%M:%S")
        months = payload.get("months") or {}
        if months:
            attrs["조회 월"] = ", ".join(
                f"{name}:{label}" for name, label in months.items()
            )
        if state.get("error") and state.get("error") != "unsupported":
            attrs["마지막 오류"] = state["error"]
        if state.get("error") == "unsupported":
            attrs["설명"] = (
                "이 단지 서버의 에너지 조회 유형이 아직 지원되지 않습니다"
                f"({state.get('disp_type') or '-'}). 조명·난방 등 다른 기능은 정상입니다."
            )
        return attrs
