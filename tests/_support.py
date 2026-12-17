"""테스트 도우미: Home Assistant 없이 통합 구성 요소 모듈을 불러온다.

``custom_components/kocom_control/__init__.py``는 Home Assistant를 import하므로
패키지째 import할 수 없다. 그래서 파일 경로로 모듈을 직접 적재하고, ``from . import
energy`` 같은 상대 import가 풀리도록 가짜 패키지를 sys.modules에 등록한다.

sensor.py는 HA 클래스에 의존하므로, 필요한 이름만 담은 최소 스텁을 만들어 쓴다.
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "kocom_control"
PKG_NAME = "_kocom_test_pkg"


def _ensure_pkg() -> types.ModuleType:
    pkg = sys.modules.get(PKG_NAME)
    if pkg is None:
        pkg = types.ModuleType(PKG_NAME)
        pkg.__path__ = [str(PKG_DIR)]
        sys.modules[PKG_NAME] = pkg
    return pkg


def load(name: str):
    """custom_components/kocom_control/<name>.py 를 모듈로 적재."""
    _ensure_pkg()
    full = f"{PKG_NAME}.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, PKG_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


def load_energy():
    return load("energy")


def load_api():
    return load("api")


def load_init():
    """패키지 __init__.py를 가짜 패키지 모듈 안에서 실행해 돌려준다."""
    pkg = _ensure_pkg()
    pkg.__package__ = PKG_NAME
    path = PKG_DIR / "__init__.py"
    code = compile(path.read_text(encoding="utf-8"), str(path), "exec")
    exec(code, pkg.__dict__)  # noqa: S102 - 테스트용 적재
    return pkg


# ---------------------------------------------------------------------------
# 최소 Home Assistant 스텁
# ---------------------------------------------------------------------------
def install_ha_stubs() -> None:
    if "homeassistant" in sys.modules:
        return

    def module(name, **attrs):
        mod = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(mod, key, value)
        sys.modules[name] = mod
        return mod

    class SensorEntity:
        pass

    class CoordinatorEntity:
        def __init__(self, coordinator=None):
            self.coordinator = coordinator

        @property
        def available(self):
            return True

    class DataUpdateCoordinator:
        def __init__(self, hass, logger, *, name=None, update_method=None,
                     update_interval=None):
            self.hass = hass
            self.name = name
            self.update_method = update_method
            self.update_interval = update_interval
            self.data = None
            self.last_update_success = True

        async def _run(self):
            if self.update_method is not None:
                self.data = await self.update_method()
                self.last_update_success = True

        async def async_config_entry_first_refresh(self):
            await self._run()

        async def async_refresh(self):
            await self._run()

        async def async_request_refresh(self):
            await self._run()

        def async_set_updated_data(self, data):
            self.data = data

        def async_update_listeners(self):
            return None

    class UnitOfEnergy:
        KILO_WATT_HOUR = "kWh"

    class UnitOfVolume:
        CUBIC_METERS = "m³"

    class SensorDeviceClass:
        ENERGY = "energy"
        GAS = "gas"
        WATER = "water"

    class SensorStateClass:
        MEASUREMENT = "measurement"
        TOTAL_INCREASING = "total_increasing"

    def utcnow():
        import datetime as _dt

        return _dt.datetime(2026, 12, 17, 12, 0, 0)

    util_dt = module("homeassistant.util.dt", utcnow=utcnow)
    module("homeassistant.util", dt=util_dt)
    module("homeassistant.core", HomeAssistant=object)
    module(
        "homeassistant.const",
        Platform=type("Platform", (), {
            "LIGHT": "light", "CLIMATE": "climate", "SWITCH": "switch",
            "CAMERA": "camera", "SENSOR": "sensor",
        }),
        CONF_PASSWORD="password",
        CONF_USERNAME="username",
        UnitOfEnergy=UnitOfEnergy,
        UnitOfVolume=UnitOfVolume,
    )
    module("homeassistant.config_entries", ConfigEntry=object)
    module("homeassistant.helpers")
    module("homeassistant.helpers.entity_platform", AddEntitiesCallback=object)
    module(
        "homeassistant.helpers.update_coordinator",
        CoordinatorEntity=CoordinatorEntity,
        DataUpdateCoordinator=DataUpdateCoordinator,
        UpdateFailed=type("UpdateFailed", (Exception,), {}),
    )
    module("homeassistant.helpers.aiohttp_client",
           async_get_clientsession=lambda hass: None)
    module("homeassistant.components")
    module(
        "homeassistant.components.sensor",
        SensorEntity=SensorEntity,
        SensorDeviceClass=SensorDeviceClass,
        SensorStateClass=SensorStateClass,
    )
