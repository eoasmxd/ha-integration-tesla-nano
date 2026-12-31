"""Tesla Nano 传感器平台 / Sensor platform for Tesla Nano."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    DEGREE,
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfLength,
    UnitOfPower,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MILES_TO_KM
from .coordinator import TeslaNanoCoordinator, TeslaNanoData, TeslaNanoRuntimeData
from .entity import TeslaNanoEntity


def _section(data: TeslaNanoData, key: str) -> dict[str, Any]:
    raw = data.vehicle_data.get(key)
    return raw if isinstance(raw, dict) else {}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _miles_to_km(value: Any, digits: int = 2) -> float | None:
    if not _is_number(value):
        return None
    return round(float(value) * MILES_TO_KM, digits)


def _round_num(value: Any, digits: int = 1) -> float | None:
    if not _is_number(value):
        return None
    return round(float(value), digits)


def _unix_to_utc(value: Any) -> datetime | None:
    if not _is_number(value) or float(value) <= 0:
        return None
    return datetime.fromtimestamp(float(value), tz=timezone.utc)


def _clean_tesla_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or cleaned == "<invalid>":
        return None
    return cleaned


def _or_default(data: TeslaNanoData, section: str, value: Any, default: Any) -> Any:
    if value is not None:
        return value
    return default if _section(data, section) else None


def _software_update_attrs(data: TeslaNanoData) -> dict[str, Any]:
    update = _section(data, "vehicle_state").get("software_update")
    if not isinstance(update, dict):
        return {}
    return {
        "version": _clean_tesla_str(update.get("version")),
        "download_perc": update.get("download_perc"),
        "install_perc": update.get("install_perc"),
        "expected_duration_sec": update.get("expected_duration_sec"),
    }


def _software_update_status(data: TeslaNanoData) -> str | None:
    update = _section(data, "vehicle_state").get("software_update")
    if not isinstance(update, dict):
        return None
    status = update.get("status")
    if status is None:
        return None
    cleaned = str(status).strip()
    return cleaned or "idle"


@dataclass(frozen=True, kw_only=True)
class TeslaNanoSensorEntityDescription(SensorEntityDescription):
    value_fn: Callable[[TeslaNanoData], Any]
    attrs_fn: Callable[[TeslaNanoData], dict[str, Any]] | None = None


SENSOR_DESCRIPTIONS: tuple[TeslaNanoSensorEntityDescription, ...] = (
    TeslaNanoSensorEntityDescription(
        key="sync_state",
        translation_key="sync_state",
        icon="mdi:sync",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.sync_state,
    ),
    TeslaNanoSensorEntityDescription(
        key="poll_countdown",
        translation_key="poll_countdown",
        icon="mdi:timer-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.countdown,
    ),
    TeslaNanoSensorEntityDescription(
        key="last_update_time",
        translation_key="last_update_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.last_update_time,
    ),
    TeslaNanoSensorEntityDescription(
        key="token_expires_at",
        translation_key="token_expires_at",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.token_expires_at,
    ),
    TeslaNanoSensorEntityDescription(
        key="battery_level",
        translation_key="battery_level",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda data: _section(data, "charge_state").get("battery_level"),
    ),
    TeslaNanoSensorEntityDescription(
        key="usable_battery_level",
        translation_key="usable_battery_level",
        icon="mdi:battery-check-outline",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda data: _section(data, "charge_state").get("usable_battery_level"),
    ),
    TeslaNanoSensorEntityDescription(
        key="battery_range",
        translation_key="battery_range",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        value_fn=lambda data: _miles_to_km(
            _section(data, "charge_state").get("battery_range")
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="ideal_battery_range",
        translation_key="ideal_battery_range",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        value_fn=lambda data: _miles_to_km(
            _section(data, "charge_state").get("ideal_battery_range")
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="charging_state",
        translation_key="charging_state",
        icon="mdi:ev-station",
        value_fn=lambda data: _section(data, "charge_state").get("charging_state"),
    ),
    TeslaNanoSensorEntityDescription(
        key="charge_limit_soc",
        translation_key="charge_limit_soc",
        icon="mdi:battery-charging-80",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda data: _section(data, "charge_state").get("charge_limit_soc"),
    ),
    TeslaNanoSensorEntityDescription(
        key="charger_power",
        translation_key="charger_power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        value_fn=lambda data: _section(data, "charge_state").get("charger_power"),
    ),
    TeslaNanoSensorEntityDescription(
        key="charger_voltage",
        translation_key="charger_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        value_fn=lambda data: _section(data, "charge_state").get("charger_voltage"),
    ),
    TeslaNanoSensorEntityDescription(
        key="charger_actual_current",
        translation_key="charger_actual_current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: _section(data, "charge_state").get(
            "charger_actual_current"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="charge_current_request",
        translation_key="charge_current_request",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _section(data, "charge_state").get(
            "charge_current_request"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="charge_current_request_max",
        translation_key="charge_current_request_max",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _section(data, "charge_state").get(
            "charge_current_request_max"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="charge_amps",
        translation_key="charge_amps",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: _section(data, "charge_state").get("charge_amps"),
    ),
    TeslaNanoSensorEntityDescription(
        key="charger_pilot_current",
        translation_key="charger_pilot_current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _section(data, "charge_state").get(
            "charger_pilot_current"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="max_range_charge_counter",
        translation_key="max_range_charge_counter",
        icon="mdi:counter",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _section(data, "charge_state").get(
            "max_range_charge_counter"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="charge_port_color",
        translation_key="charge_port_color",
        icon="mdi:led-on",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _clean_tesla_str(
            _section(data, "charge_state").get("charge_port_color")
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="charger_phases",
        translation_key="charger_phases",
        icon="mdi:sine-wave",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _or_default(
            data,
            "charge_state",
            _section(data, "charge_state").get("charger_phases"),
            0,
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="charge_rate",
        translation_key="charge_rate",
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        value_fn=lambda data: _miles_to_km(
            _section(data, "charge_state").get("charge_rate"), digits=1
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="charge_energy_added",
        translation_key="charge_energy_added",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value_fn=lambda data: _section(data, "charge_state").get("charge_energy_added"),
    ),
    TeslaNanoSensorEntityDescription(
        key="charge_range_added_rated",
        translation_key="charge_range_added_rated",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        value_fn=lambda data: _miles_to_km(
            _section(data, "charge_state").get("charge_miles_added_rated")
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="minutes_to_full_charge",
        translation_key="minutes_to_full_charge",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value_fn=lambda data: _section(data, "charge_state").get(
            "minutes_to_full_charge"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="charge_port_latch",
        translation_key="charge_port_latch",
        icon="mdi:lock-outline",
        value_fn=lambda data: _section(data, "charge_state").get("charge_port_latch"),
    ),
    TeslaNanoSensorEntityDescription(
        key="conn_charge_cable",
        translation_key="conn_charge_cable",
        icon="mdi:cable-data",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _or_default(
            data,
            "charge_state",
            _clean_tesla_str(_section(data, "charge_state").get("conn_charge_cable")),
            "-",
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="fast_charger_type",
        translation_key="fast_charger_type",
        icon="mdi:ev-plug-type2",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _or_default(
            data,
            "charge_state",
            _clean_tesla_str(_section(data, "charge_state").get("fast_charger_type")),
            "-",
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="scheduled_charging_mode",
        translation_key="scheduled_charging_mode",
        icon="mdi:clock-outline",
        value_fn=lambda data: _section(data, "charge_state").get(
            "scheduled_charging_mode"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="scheduled_charging_start_time",
        translation_key="scheduled_charging_start_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: _unix_to_utc(
            _section(data, "charge_state").get("scheduled_charging_start_time")
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="scheduled_departure_time",
        translation_key="scheduled_departure_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: _unix_to_utc(
            _section(data, "charge_state").get("scheduled_departure_time")
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="inside_temp",
        translation_key="inside_temp",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda data: _section(data, "climate_state").get("inside_temp"),
    ),
    TeslaNanoSensorEntityDescription(
        key="outside_temp",
        translation_key="outside_temp",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda data: _section(data, "climate_state").get("outside_temp"),
    ),
    TeslaNanoSensorEntityDescription(
        key="driver_temp_setting",
        translation_key="driver_temp_setting",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda data: _section(data, "climate_state").get(
            "driver_temp_setting"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="passenger_temp_setting",
        translation_key="passenger_temp_setting",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda data: _section(data, "climate_state").get(
            "passenger_temp_setting"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="fan_status",
        translation_key="fan_status",
        icon="mdi:fan",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _section(data, "climate_state").get("fan_status"),
    ),
    TeslaNanoSensorEntityDescription(
        key="climate_keeper_mode",
        translation_key="climate_keeper_mode",
        icon="mdi:air-conditioner",
        value_fn=lambda data: _section(data, "climate_state").get(
            "climate_keeper_mode"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="cabin_overheat_protection",
        translation_key="cabin_overheat_protection",
        icon="mdi:sun-thermometer",
        value_fn=lambda data: _section(data, "climate_state").get(
            "cabin_overheat_protection"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="seat_heater_left",
        translation_key="seat_heater_left",
        icon="mdi:car-seat-heater",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _section(data, "climate_state").get("seat_heater_left"),
    ),
    TeslaNanoSensorEntityDescription(
        key="seat_heater_right",
        translation_key="seat_heater_right",
        icon="mdi:car-seat-heater",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _section(data, "climate_state").get("seat_heater_right"),
    ),
    TeslaNanoSensorEntityDescription(
        key="seat_heater_rear_left",
        translation_key="seat_heater_rear_left",
        icon="mdi:car-seat-heater",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _section(data, "climate_state").get(
            "seat_heater_rear_left"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="seat_heater_rear_center",
        translation_key="seat_heater_rear_center",
        icon="mdi:car-seat-heater",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _section(data, "climate_state").get(
            "seat_heater_rear_center"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="seat_heater_rear_right",
        translation_key="seat_heater_rear_right",
        icon="mdi:car-seat-heater",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _section(data, "climate_state").get(
            "seat_heater_rear_right"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="steering_wheel_heat_level",
        translation_key="steering_wheel_heat_level",
        icon="mdi:steering",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _section(data, "climate_state").get(
            "steering_wheel_heat_level"
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="shift_state",
        translation_key="shift_state",
        icon="mdi:car-shift-pattern",
        value_fn=lambda data: _section(data, "drive_state").get("shift_state"),
    ),
    TeslaNanoSensorEntityDescription(
        key="speed",
        translation_key="speed",
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        value_fn=lambda data: _miles_to_km(
            _section(data, "drive_state").get("speed"), digits=1
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="power",
        translation_key="power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        value_fn=lambda data: _section(data, "drive_state").get("power"),
    ),
    TeslaNanoSensorEntityDescription(
        key="heading",
        translation_key="heading",
        icon="mdi:compass-outline",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=DEGREE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _section(data, "drive_state").get("heading"),
    ),
    TeslaNanoSensorEntityDescription(
        key="active_route_destination",
        translation_key="active_route_destination",
        icon="mdi:map-marker-path",
        value_fn=lambda data: _or_default(
            data,
            "drive_state",
            _clean_tesla_str(
                _section(data, "drive_state").get("active_route_destination")
            ),
            "-",
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="active_route_energy_at_arrival",
        translation_key="active_route_energy_at_arrival",
        icon="mdi:battery-clock-outline",
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda data: _or_default(
            data,
            "drive_state",
            _section(data, "drive_state").get("active_route_energy_at_arrival"),
            _section(data, "charge_state").get("battery_level"),
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="active_route_distance_to_arrival",
        translation_key="active_route_distance_to_arrival",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        value_fn=lambda data: _or_default(
            data,
            "drive_state",
            _miles_to_km(
                _section(data, "drive_state").get("active_route_miles_to_arrival")
            ),
            0.0,
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="active_route_minutes_to_arrival",
        translation_key="active_route_minutes_to_arrival",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value_fn=lambda data: _or_default(
            data,
            "drive_state",
            _round_num(
                _section(data, "drive_state").get("active_route_minutes_to_arrival"),
                digits=1,
            ),
            0.0,
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="active_route_traffic_minutes_delay",
        translation_key="active_route_traffic_minutes_delay",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value_fn=lambda data: _or_default(
            data,
            "drive_state",
            _round_num(
                _section(data, "drive_state").get(
                    "active_route_traffic_minutes_delay"
                ),
                digits=1,
            ),
            0.0,
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="odometer",
        translation_key="odometer",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        value_fn=lambda data: _miles_to_km(
            _section(data, "vehicle_state").get("odometer")
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="car_version",
        translation_key="car_version",
        icon="mdi:car-info",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _section(data, "vehicle_state").get("car_version"),
    ),
    TeslaNanoSensorEntityDescription(
        key="dashcam_state",
        translation_key="dashcam_state",
        icon="mdi:camcorder",
        value_fn=lambda data: _section(data, "vehicle_state").get("dashcam_state"),
    ),
    TeslaNanoSensorEntityDescription(
        key="tpms_pressure_fl",
        translation_key="tpms_pressure_fl",
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPressure.BAR,
        value_fn=lambda data: _round_num(
            _section(data, "vehicle_state").get("tpms_pressure_fl"), digits=2
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="tpms_pressure_fr",
        translation_key="tpms_pressure_fr",
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPressure.BAR,
        value_fn=lambda data: _round_num(
            _section(data, "vehicle_state").get("tpms_pressure_fr"), digits=2
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="tpms_pressure_rl",
        translation_key="tpms_pressure_rl",
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPressure.BAR,
        value_fn=lambda data: _round_num(
            _section(data, "vehicle_state").get("tpms_pressure_rl"), digits=2
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="tpms_pressure_rr",
        translation_key="tpms_pressure_rr",
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPressure.BAR,
        value_fn=lambda data: _round_num(
            _section(data, "vehicle_state").get("tpms_pressure_rr"), digits=2
        ),
    ),
    TeslaNanoSensorEntityDescription(
        key="software_update_status",
        translation_key="software_update_status",
        icon="mdi:update",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_software_update_status,
        attrs_fn=_software_update_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime_data: TeslaNanoRuntimeData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        TeslaNanoSensor(coordinator, description)
        for coordinator in runtime_data.coordinators.values()
        for description in SENSOR_DESCRIPTIONS
    )


class TeslaNanoSensor(TeslaNanoEntity, SensorEntity):
    entity_description: TeslaNanoSensorEntityDescription

    def __init__(
        self,
        coordinator: TeslaNanoCoordinator,
        description: TeslaNanoSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.vehicle_id}_{description.key}"

    @property
    def native_value(self) -> Any:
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

