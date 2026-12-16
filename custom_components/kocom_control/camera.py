"""Kocom visitor camera entity (snapshot from MMS)."""
import logging
from pathlib import Path

from homeassistant.components.camera import Camera
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .visitor import async_download_and_save, format_visit_time, parse_visit_time

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([KocomVisitorCamera(hass, data)])


class KocomVisitorCamera(CoordinatorEntity, Camera):
    """방문자 사진 스냅샷 카메라. 시간은 초까지 속성으로 제공."""

    _attr_name = "코콤 방문자"
    _attr_unique_id = "kocom_visitor_camera"
    _attr_icon = "mdi:doorbell-video"

    def __init__(self, hass, data):
        CoordinatorEntity.__init__(self, data["coordinator"])
        Camera.__init__(self)
        self._hass = hass
        self._client = data["client"]
        # Shared dict updated by the coordinator poll in __init__.py.
        self._visitor = data.setdefault(
            "visitor",
            {"filename": None, "index": None, "visit_time": None, "image": None},
        )

    @property
    def extra_state_attributes(self):
        attrs = {}
        visit_time = self._visitor.get("visit_time")
        filename = self._visitor.get("filename")
        if visit_time:
            attrs["방문 시간"] = visit_time.strftime("%Y-%m-%d %H:%M:%S")
            attrs["방문 시간 표시"] = format_visit_time(visit_time)
        if filename:
            attrs["파일명"] = filename
            attrs["image_url"] = f"/local/kocom_visit/{filename}"
        return attrs

    async def async_camera_image(self, width=None, height=None):
        if self._visitor.get("image"):
            return self._visitor["image"]
        # Fallback only: normally the coordinator poll has already
        # downloaded and saved the latest image.
        visit = await self._client.fetch_visit()
        if visit:
            index, files = visit
            if files:
                latest = Path(files[0]).name
                try:
                    image, _saved = await async_download_and_save(
                        self._hass, self._client, index, latest
                    )
                except Exception as err:
                    _LOGGER.debug("Kocom visitor image fetch failed: %s", err)
                else:
                    self._visitor.update(
                        filename=latest,
                        index=index,
                        visit_time=parse_visit_time(latest),
                        image=image,
                    )
                    self.async_write_ha_state()
        return self._visitor.get("image")
