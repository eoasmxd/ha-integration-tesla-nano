"""Tesla Nano 二元传感器平台 / Binary sensor platform for Tesla Nano."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MILES_TO_KM
from .coordinator import TeslaNanoCoordinator, TeslaNanoData, TeslaNanoRuntimeData
from .entity import TeslaNanoEntity


def _section(data: TeslaNanoData, key: str) -> dict[str, Any]:
    raw = data.vehicle_data.get(key)
    return raw if isinstance(raw, dict) else {}


def _is_nonzero(data: TeslaNanoData, section: str, field: str) -> bool | None:
    value = _section(data, section).get(field)
    if value is None:
        return None
    return bool(value != 0)


def _is_bool(data: TeslaNanoData, section: str, field: str) -> bool | None:
    value = _section(data, section).get(field)
    if value is None:
        return None
    return bool(value)


def _is_unlocked(data: TeslaNanoData) -> bool | None:
    locked = _section(data, "vehicle_state").get("locked")
    if locked is None:
        return None
    return not bool(locked)


def _is_charge_cable_connected(data: TeslaNanoData) -> bool | None:
    state = _section(data, "charge_state").get("charging_state")
    if state is None:
        return None
    return state != "Disconnected"


def _is_charging(data: TeslaNanoData) -> bool | None:
    state = _section(data, "charge_state").get("charging_state")
    if state is None:
        return None
    return state == "Charging"


def _miles_to_km(value: Any, digits: int = 1) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return round(float(value) * MILES_TO_KM, digits)


def _tpms_warning(data: TeslaNanoData) -> bool | None:
    vehicle_state = _section(data, "vehicle_state")
    flags = [
        vehicle_state.get("tpms_soft_warning_fl"),
        vehicle_state.get("tpms_soft_warning_fr"),
        vehicle_state.get("tpms_soft_warning_rl"),
        vehicle_state.get("tpms_soft_warning_rr"),
        vehicle_state.get("tpms_hard_warning_fl"),
        vehicle_state.get("tpms_hard_warning_fr"),
        vehicle_state.get("tpms_hard_warning_rl"),
        vehicle_state.get("tpms_hard_warning_rr"),
    ]
    if all(item is None for item in flags):
        return None
    return any(bool(item) for item in flags)


def _tpms_warning_attrs(data: TeslaNanoData) -> dict[str, Any]:
    vehicle_state = _section(data, "vehicle_state")
    return {
        "soft_fl": vehicle_state.get("tpms_soft_warning_fl"),
        "soft_fr": vehicle_state.get("tpms_soft_warning_fr"),
        "soft_rl": vehicle_state.get("tpms_soft_warning_rl"),
        "soft_rr": vehicle_state.get("tpms_soft_warning_rr"),
        "hard_fl": vehicle_state.get("tpms_hard_warning_fl"),
        "hard_fr": vehicle_state.get("tpms_hard_warning_fr"),
        "hard_rl": vehicle_state.get("tpms_hard_warning_rl"),
        "hard_rr": vehicle_state.get("tpms_hard_warning_rr"),
        "rcp_front_bar": vehicle_state.get("tpms_rcp_front_value"),
        "rcp_rear_bar": vehicle_state.get("tpms_rcp_rear_value"),
    }


def _is_service_mode(data: TeslaNanoData) -> bool | None:
    vehicle_state = _section(data, "vehicle_state")
    mode = vehicle_state.get("service_mode")
    mode_plus = vehicle_state.get("service_mode_plus")
    if mode is None and mode_plus is None:
        return None
    return bool(mode) or bool(mode_plus)


def _service_mode_attrs(data: TeslaNanoData) -> dict[str, Any]:
    vehicle_state = _section(data, "vehicle_state")
    return {
        "service_mode": vehicle_state.get("service_mode"),
        "service_mode_plus": vehicle_state.get("service_mode_plus"),
    }


def _is_speed_limit_active(data: TeslaNanoData) -> bool | None:
    speed_limit = _section(data, "vehicle_state").get("speed_limit_mode")
    if not isinstance(speed_limit, dict) or speed_limit.get("active") is None:
        return None
    return bool(speed_limit["active"])


def _speed_limit_attrs(data: TeslaNanoData) -> dict[str, Any]:
    speed_limit = _section(data, "vehicle_state").get("speed_limit_mode")
    if not isinstance(speed_limit, dict):
        return {}
    return {
        "current_limit_kmh": _miles_to_km(speed_limit.get("current_limit_mph")),
        "min_limit_kmh": _miles_to_km(speed_limit.get("min_limit_mph")),
        "max_limit_kmh": _miles_to_km(speed_limit.get("max_limit_mph")),
        "pin_code_set": speed_limit.get("pin_code_set"),
    }


@dataclass(frozen=True, kw_only=True)
class TeslaNanoBinarySensorEntityDescription(BinarySensorEntityDescription):
    value_fn: Callable[[TeslaNanoData], bool | None]
    attrs_fn: Callable[[TeslaNanoData], dict[str, Any]] | None = None


BINARY_SENSOR_DESCRIPTIONS: tuple[TeslaNanoBinarySensorEntityDescription, ...] = (
    TeslaNanoBinarySensorEntityDescription(
        key="active_window",
        translation_key="active_window",
        icon="mdi:radar",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.active_window,
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="in_service",
        translation_key="in_service",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: (
            bool(data.vehicle_data["in_service"])
            if data.vehicle_data.get("in_service") is not None
            else None
        ),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="is_charging",
        translation_key="is_charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        value_fn=_is_charging,
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="charge_cable_connected",
        translation_key="charge_cable_connected",
        device_class=BinarySensorDeviceClass.PLUG,
        value_fn=_is_charge_cable_connected,
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="charge_port_door_open",
        translation_key="charge_port_door_open",
        device_class=BinarySensorDeviceClass.OPENING,
        value_fn=lambda data: _is_bool(data, "charge_state", "charge_port_door_open"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="fast_charger_present",
        translation_key="fast_charger_present",
        device_class=BinarySensorDeviceClass.PLUG,
        value_fn=lambda data: _is_bool(data, "charge_state", "fast_charger_present"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="battery_heater_on",
        translation_key="battery_heater_on",
        device_class=BinarySensorDeviceClass.HEAT,
        value_fn=lambda data: _is_bool(data, "charge_state", "battery_heater_on"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="preconditioning_enabled",
        translation_key="preconditioning_enabled",
        icon="mdi:calendar-clock",
        value_fn=lambda data: _is_bool(data, "charge_state", "preconditioning_enabled"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="charge_port_cold_weather_mode",
        translation_key="charge_port_cold_weather_mode",
        device_class=BinarySensorDeviceClass.HEAT,
        value_fn=lambda data: _is_bool(
            data, "charge_state", "charge_port_cold_weather_mode"
        ),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="off_peak_charging_enabled",
        translation_key="off_peak_charging_enabled",
        icon="mdi:clock-check-outline",
        value_fn=lambda data: _is_bool(
            data, "charge_state", "off_peak_charging_enabled"
        ),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="is_climate_on",
        translation_key="is_climate_on",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda data: _is_bool(data, "climate_state", "is_climate_on"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="is_preconditioning",
        translation_key="is_preconditioning",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda data: _is_bool(data, "climate_state", "is_preconditioning"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="cabin_overheat_protection_actively_cooling",
        translation_key="cabin_overheat_protection_actively_cooling",
        device_class=BinarySensorDeviceClass.COLD,
        value_fn=lambda data: _is_bool(
            data, "climate_state", "cabin_overheat_protection_actively_cooling"
        ),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="is_front_defroster_on",
        translation_key="is_front_defroster_on",
        device_class=BinarySensorDeviceClass.HEAT,
        value_fn=lambda data: _is_bool(data, "climate_state", "is_front_defroster_on"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="is_rear_defroster_on",
        translation_key="is_rear_defroster_on",
        device_class=BinarySensorDeviceClass.HEAT,
        value_fn=lambda data: _is_bool(data, "climate_state", "is_rear_defroster_on"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="steering_wheel_heater",
        translation_key="steering_wheel_heater",
        device_class=BinarySensorDeviceClass.HEAT,
        value_fn=lambda data: _is_bool(data, "climate_state", "steering_wheel_heater"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="side_mirror_heaters",
        translation_key="side_mirror_heaters",
        device_class=BinarySensorDeviceClass.HEAT,
        value_fn=lambda data: _is_bool(data, "climate_state", "side_mirror_heaters"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="wiper_blade_heater",
        translation_key="wiper_blade_heater",
        device_class=BinarySensorDeviceClass.HEAT,
        value_fn=lambda data: _is_bool(data, "climate_state", "wiper_blade_heater"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="is_auto_conditioning_on",
        translation_key="is_auto_conditioning_on",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda data: _is_bool(
            data, "climate_state", "is_auto_conditioning_on"
        ),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="bioweapon_mode",
        translation_key="bioweapon_mode",
        icon="mdi:biohazard",
        value_fn=lambda data: _is_bool(data, "climate_state", "bioweapon_mode"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="unlocked",
        translation_key="unlocked",
        device_class=BinarySensorDeviceClass.LOCK,
        value_fn=_is_unlocked,
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="is_user_present",
        translation_key="is_user_present",
        device_class=BinarySensorDeviceClass.OCCUPANCY,
        value_fn=lambda data: _is_bool(data, "vehicle_state", "is_user_present"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="sentry_mode",
        translation_key="sentry_mode",
        device_class=BinarySensorDeviceClass.SAFETY,
        value_fn=lambda data: _is_bool(data, "vehicle_state", "sentry_mode"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="valet_mode",
        translation_key="valet_mode",
        icon="mdi:card-account-details",
        value_fn=lambda data: _is_bool(data, "vehicle_state", "valet_mode"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="door_front_left",
        translation_key="door_front_left",
        device_class=BinarySensorDeviceClass.DOOR,
        value_fn=lambda data: _is_nonzero(data, "vehicle_state", "df"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="door_front_right",
        translation_key="door_front_right",
        device_class=BinarySensorDeviceClass.DOOR,
        value_fn=lambda data: _is_nonzero(data, "vehicle_state", "pf"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="door_rear_left",
        translation_key="door_rear_left",
        device_class=BinarySensorDeviceClass.DOOR,
        value_fn=lambda data: _is_nonzero(data, "vehicle_state", "dr"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="door_rear_right",
        translation_key="door_rear_right",
        device_class=BinarySensorDeviceClass.DOOR,
        value_fn=lambda data: _is_nonzero(data, "vehicle_state", "pr"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="front_trunk",
        translation_key="front_trunk",
        device_class=BinarySensorDeviceClass.OPENING,
        value_fn=lambda data: _is_nonzero(data, "vehicle_state", "ft"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="rear_trunk",
        translation_key="rear_trunk",
        device_class=BinarySensorDeviceClass.OPENING,
        value_fn=lambda data: _is_nonzero(data, "vehicle_state", "rt"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="window_front_left",
        translation_key="window_front_left",
        device_class=BinarySensorDeviceClass.WINDOW,
        value_fn=lambda data: _is_nonzero(data, "vehicle_state", "fd_window"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="window_front_right",
        translation_key="window_front_right",
        device_class=BinarySensorDeviceClass.WINDOW,
        value_fn=lambda data: _is_nonzero(data, "vehicle_state", "fp_window"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="window_rear_left",
        translation_key="window_rear_left",
        device_class=BinarySensorDeviceClass.WINDOW,
        value_fn=lambda data: _is_nonzero(data, "vehicle_state", "rd_window"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="window_rear_right",
        translation_key="window_rear_right",
        device_class=BinarySensorDeviceClass.WINDOW,
        value_fn=lambda data: _is_nonzero(data, "vehicle_state", "rp_window"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="tpms_warning",
        translation_key="tpms_warning",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=_tpms_warning,
        attrs_fn=_tpms_warning_attrs,
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="service_mode",
        translation_key="service_mode",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_is_service_mode,
        attrs_fn=_service_mode_attrs,
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="remote_start",
        translation_key="remote_start",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda data: _is_bool(data, "vehicle_state", "remote_start"),
    ),
    TeslaNanoBinarySensorEntityDescription(
        key="speed_limit_mode",
        translation_key="speed_limit_mode",
        device_class=BinarySensorDeviceClass.SAFETY,
        value_fn=_is_speed_limit_active,
        attrs_fn=_speed_limit_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime_data: TeslaNanoRuntimeData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        TeslaNanoBinarySensor(coordinator, description)
        for coordinator in runtime_data.coordinators.values()
        for description in BINARY_SENSOR_DESCRIPTIONS
    )


class TeslaNanoBinarySensor(TeslaNanoEntity, BinarySensorEntity):
    entity_description: TeslaNanoBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: TeslaNanoCoordinator,
        description: TeslaNanoBinarySensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.vehicle_id}_{description.key}"

    @property
    def is_on(self) -> bool | None:
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if (
            self.coordinator.data is None
            or self.entity_description.attrs_fn is None
        ):
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)

