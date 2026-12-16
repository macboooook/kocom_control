"""Shared visitor-image handling for Kocom Control.

The coordinator polls the visitor list.  When a new file appears it must
download and save the image immediately, before firing the
``kocom_visitor_new`` event.  Otherwise a notification automation can run
before anything has opened the dashboard/camera entity, and the image file
it tries to attach does not exist yet.
"""
import logging
import os
from datetime import datetime
from pathlib import Path

from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)


def parse_visit_time(filename: str):
    """20261203194828_New.jpg -> datetime (seconds included)."""
    try:
        return datetime.strptime(Path(filename).name[:14], "%Y%m%d%H%M%S")
    except (ValueError, IndexError):
        return None


def format_visit_time(value) -> str:
    """HomeKit-style Korean label, seconds included."""
    if value is None:
        return ""
    hour12 = value.hour % 12 or 12
    ampm = "오후" if value.hour >= 12 else "오전"
    return (
        f"{value.month}월 {value.day}일 {ampm} {hour12}시 "
        f"{value.minute}분 {value.second}초"
    )


def _write_file(folder: str, filename: str, image: bytes):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, filename), "wb") as fh:
        fh.write(image)


async def async_download_and_save(hass, client, index: str, filename: str):
    """Download one MMS image and save it to www plus media/share if present.

    Returns (image_bytes, saved_paths).  Raises on download failure so the
    caller can decide whether to retry on the next poll.
    """
    safe_name = Path(filename).name
    url = f"http://{client.ip}/MMS/{index}/{safe_name}"
    session = async_get_clientsession(hass)
    async with session.get(url, timeout=10) as resp:
        if resp.status != 200:
            raise OSError(f"MMS download HTTP {resp.status}")
        image = await resp.read()

    folders = [hass.config.path("www", "kocom_visit")]
    for extra in ("/media/kocom_visit", "/share/kocom_visit"):
        if os.path.isdir(os.path.dirname(extra)):
            folders.append(extra)

    saved = []
    for folder in folders:
        try:
            await hass.async_add_executor_job(_write_file, folder, safe_name, image)
            saved.append(os.path.join(folder, safe_name))
        except Exception as err:  # one bad mount must not lose the others
            _LOGGER.warning("Kocom visitor save to %s failed: %s", folder, err)
    if not saved:
        raise OSError("Kocom visitor image could not be saved anywhere")
    _LOGGER.info("Kocom visitor image saved: %s", ", ".join(saved))
    return image, saved
