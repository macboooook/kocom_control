"""Kocom Control integration."""
import logging
from datetime import timedelta
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import KocomClient
from .const import CONF_IP, CONF_PHONE, DOMAIN, HEATERS, LIGHTS, SCAN_INTERVAL_SECONDS
from .visitor import async_download_and_save, format_visit_time, parse_visit_time

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.LIGHT, Platform.CLIMATE, Platform.SWITCH, Platform.CAMERA]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    client = KocomClient(
        entry.data[CONF_IP],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        entry.data.get(CONF_PHONE, ""),
    )
    devices = [(dt, di) for _, dt, di, _ in LIGHTS] + [(dt, di) for _, dt, di in HEATERS]

    # Shared with the camera entity so its time attribute is current even
    # before anyone opens the dashboard.
    visitor = {"filename": None, "index": None, "visit_time": None, "image": None}

    async def async_update():
        try:
            states = await client.fetch_states(devices)
        except Exception as err:
            raise UpdateFailed(str(err)) from err
        try:
            visit = await client.fetch_visit()
            if visit and visit[1]:
                index, files = visit
                latest = Path(files[0]).name
                if latest != visitor["filename"]:
                    is_new = visitor["filename"] is not None
                    image = None
                    saved = []
                    try:
                        image, saved = await async_download_and_save(
                            hass, client, index, latest
                        )
                    except Exception as err:
                        _LOGGER.warning(
                            "Kocom visitor download failed for %s: %s", latest, err
                        )
                        if not is_new:
                            # Baseline image: retry next poll instead of
                            # marking it seen with nothing saved.
                            return states
                    visit_time = parse_visit_time(latest)
                    visitor.update(
                        filename=latest,
                        index=index,
                        visit_time=visit_time,
                        image=image,
                    )
                    if is_new:
                        # Fire only after the file exists, so a notification
                        # automation can attach image_url immediately.
                        hass.bus.async_fire(
                            "kocom_visitor_new",
                            {
                                "filename": latest,
                                "visit_time": (
                                    visit_time.strftime("%Y-%m-%d %H:%M:%S")
                                    if visit_time
                                    else ""
                                ),
                                "visit_time_label": format_visit_time(visit_time),
                                "image_url": (
                                    f"/local/kocom_visit/{latest}" if saved else ""
                                ),
                            },
                        )
        except Exception:
            _LOGGER.exception("Kocom visitor poll failed")
        return states

    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=DOMAIN,
        update_method=async_update,
        update_interval=timedelta(seconds=SCAN_INTERVAL_SECONDS),
    )
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "client": client,
        "coordinator": coordinator,
        "visitor": visitor,
    }
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        data = hass.data[DOMAIN].pop(entry.entry_id)
        await data["client"].close()
    return unloaded
