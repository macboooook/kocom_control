"""Kocom Control integration."""
import asyncio
import logging
from datetime import timedelta
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import KocomClient
from .const import (
    CONF_IP,
    CONF_PHONE,
    DOMAIN,
    ENERGY_SCAN_INTERVAL_SECONDS,
    HEATERS,
    LIGHTS,
    SCAN_INTERVAL_SECONDS,
)
from .visitor import async_download_and_save, format_visit_time, parse_visit_time

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [
    Platform.LIGHT,
    Platform.CLIMATE,
    Platform.SWITCH,
    Platform.CAMERA,
    Platform.SENSOR,
]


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

    # Shared with the energy sensors.  Energy is polled on its own, much slower
    # interval; a failure here must never disturb the 30s state polling.
    energy_state = {
        "data": None,
        "disp_type": None,
        "error": None,
        "last_ok": None,
        # 설정 단계에서는 조회하지 않는다(3초 뒤 백그라운드 첫 조회가 채운다).
        "last_try": dt_util.utcnow(),
    }
    energy_period = timedelta(seconds=ENERGY_SCAN_INTERVAL_SECONDS)

    async def async_fetch_energy(force: bool = False) -> None:
        """에너지 사용량 조회. 어떤 경우에도 예외를 밖으로 던지지 않는다."""
        if client.paused:
            return
        now = dt_util.utcnow()
        last_try = energy_state["last_try"]
        if not force and last_try is not None and now - last_try < energy_period:
            return
        energy_state["last_try"] = now
        try:
            result = await client.fetch_energy()
        except Exception as err:  # noqa: BLE001 - never break the main poll
            _LOGGER.debug("Kocom energy poll failed: %s", err)
            energy_state["error"] = str(err)
            return
        if not result:
            energy_state["error"] = energy_state["error"] or "no response"
            _LOGGER.debug("Kocom energy poll returned no data")
            return
        energy_state["data"] = result
        energy_state["disp_type"] = result.get("energy_disp_type")
        energy_state["last_ok"] = now
        if result.get("supported"):
            energy_state["error"] = None
        else:
            energy_state["error"] = "unsupported"
            _LOGGER.info(
                "Kocom energy query type %s is not supported yet; "
                "energy sensors stay unavailable",
                result.get("energy_disp_type"),
            )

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
        # Slow, best-effort energy query on the same socket (interval-gated).
        try:
            await async_fetch_energy()
        except Exception:  # noqa: BLE001 - 에너지 실패는 주 폴링을 실패시키지 않는다
            _LOGGER.exception("Kocom energy poll failed")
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
        "energy": energy_state,
    }
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Populate the energy sensors shortly after startup instead of delaying
    # setup with three extra request/response round trips.
    async def _first_energy_poll():
        await asyncio.sleep(3)
        # 그 사이에 통합 구성 요소가 내려갔다면 소켓을 다시 열지 않는다.
        if hass.data.get(DOMAIN, {}).get(entry.entry_id) is None:
            return
        await async_fetch_energy(force=True)
        coordinator.async_update_listeners()

    hass.async_create_task(_first_energy_poll())
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        data = hass.data[DOMAIN].pop(entry.entry_id)
        await data["client"].close()
    return unloaded
