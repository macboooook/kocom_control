"""Kocom server connection switch."""
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([KocomConnectionSwitch(data)])


class KocomConnectionSwitch(CoordinatorEntity, SwitchEntity):
    """코콤 단지 서버 소켓 연결을 잠시 끊고 다시 연결하는 스위치."""

    _attr_name = "코콤 서버 연결"
    _attr_unique_id = "kocom_server_connection"
    _attr_icon = "mdi:lan-connect"

    def __init__(self, data):
        super().__init__(data["coordinator"])
        self._client = data["client"]

    @property
    def is_on(self):
        return not self._client.paused

    async def async_turn_off(self, **kwargs):
        await self._client.set_paused(True)
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs):
        await self._client.set_paused(False)
        await self.coordinator.async_request_refresh()
        self.async_write_ha_state()
