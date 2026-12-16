"""Kocom lights."""
from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, LIGHTS


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    entities = []
    for name, dev_type, dev_idx, channels in LIGHTS:
        for ch in range(1, channels + 1):
            entities.append(KocomLight(data, name, dev_type, dev_idx, ch, channels))
    async_add_entities(entities)


class KocomLight(CoordinatorEntity, LightEntity):
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}

    def __init__(self, data, name, dev_type, dev_idx, ch, channels):
        super().__init__(data["coordinator"])
        self._client = data["client"]
        self._dev_type = dev_type
        self._dev_idx = dev_idx
        self._ch = ch
        self._attr_name = f"{name} {ch}" if channels > 1 else name
        self._attr_unique_id = f"kocom_light_{dev_type}_{dev_idx}_{ch}"

    @property
    def is_on(self):
        body = (self.coordinator.data or {}).get((self._dev_type, self._dev_idx))
        if not body:
            return None
        mask = 1 << ((self._ch - 1) % 8)
        byte = body[17] if self._ch < 8 else body[19]
        return bool(byte & mask)

    async def async_turn_on(self, **kwargs):
        body = await self._client.set_power(self._ch, self._dev_type, self._dev_idx, True)
        if body is not None:
            self.coordinator.async_set_updated_data(dict(self._client._last_states))
        else:
            await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs):
        body = await self._client.set_power(self._ch, self._dev_type, self._dev_idx, False)
        if body is not None:
            self.coordinator.async_set_updated_data(dict(self._client._last_states))
        else:
            await self.coordinator.async_request_refresh()
