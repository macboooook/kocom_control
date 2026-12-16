"""Kocom heating (climate)."""
from homeassistant.components.climate import (
    PRESET_AWAY,
    PRESET_NONE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, HEATERS


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        KocomHeater(data, name, dev_type, dev_idx) for name, dev_type, dev_idx in HEATERS
    )


class KocomHeater(CoordinatorEntity, ClimateEntity):
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
        | ClimateEntityFeature.PRESET_MODE
    )
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_preset_modes = [PRESET_NONE, PRESET_AWAY]
    _attr_min_temp = 5
    _attr_max_temp = 35
    _attr_target_temperature_step = 1
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, data, name, dev_type, dev_idx):
        super().__init__(data["coordinator"])
        self._client = data["client"]
        self._dev_type = dev_type
        self._dev_idx = dev_idx
        self._attr_name = name
        self._attr_unique_id = f"kocom_heater_{dev_type}_{dev_idx}"

    @property
    def hvac_mode(self):
        body = (self.coordinator.data or {}).get((self._dev_type, self._dev_idx))
        if not body:
            return None
        return HVACMode.OFF if body[15] == 0 else HVACMode.HEAT

    @property
    def preset_mode(self):
        body = (self.coordinator.data or {}).get((self._dev_type, self._dev_idx))
        if not body:
            return None
        return PRESET_AWAY if body[15] == 3 else PRESET_NONE

    @property
    def target_temperature(self):
        body = (self.coordinator.data or {}).get((self._dev_type, self._dev_idx))
        if not body:
            return None
        return body[19] or None

    @property
    def current_temperature(self):
        body = (self.coordinator.data or {}).get((self._dev_type, self._dev_idx))
        if not body:
            return None
        return body[18] or None

    async def async_set_hvac_mode(self, hvac_mode: HVACMode):
        body = None
        if hvac_mode == HVACMode.OFF:
            body = await self._client.set_power(1, self._dev_type, self._dev_idx, False)
        elif hvac_mode == HVACMode.HEAT:
            body = await self._client.set_power(1, self._dev_type, self._dev_idx, True)
        if body is not None:
            self.coordinator.async_set_updated_data(dict(self._client._last_states))
        else:
            await self.coordinator.async_request_refresh()

    async def async_set_preset_mode(self, preset_mode: str):
        if preset_mode == PRESET_AWAY:
            body = await self._client.set_mode(self._dev_type, self._dev_idx, 3)
        else:
            body = await self._client.set_mode(self._dev_type, self._dev_idx, 1)
        if body is not None:
            self.coordinator.async_set_updated_data(dict(self._client._last_states))
        else:
            await self.coordinator.async_request_refresh()

    async def async_turn_on(self):
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self):
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_temperature(self, **kwargs):
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is not None:
            body = await self._client.set_temp(self._dev_type, self._dev_idx, int(temp))
            if body is not None:
                self.coordinator.async_set_updated_data(dict(self._client._last_states))
            else:
                await self.coordinator.async_request_refresh()
