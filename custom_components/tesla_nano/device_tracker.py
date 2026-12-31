"""Tesla Nano GPS 定位追踪平台 / Device tracker platform for Tesla Nano."""

from typing import Any

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MILES_TO_KM
from .coordinator import TeslaNanoCoordinator, TeslaNanoRuntimeData
from .entity import TeslaNanoEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime_data: TeslaNanoRuntimeData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        TeslaNanoDeviceTracker(coordinator)
        for coordinator in runtime_data.coordinators.values()
    )


class TeslaNanoDeviceTracker(TeslaNanoEntity, TrackerEntity):
    _attr_translation_key = "location"
    _attr_icon = "mdi:car"
    _attr_source_type = SourceType.GPS
    _attr_entity_category = None

    def __init__(self, coordinator: TeslaNanoCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.vehicle_id}_location"

    def _drive_state(self) -> dict[str, Any]:
        if self.coordinator.data is None:
            return {}
        raw = self.coordinator.data.vehicle_data.get("drive_state")
        return raw if isinstance(raw, dict) else {}

    def _coord(self, key: str) -> float | None:
        value = self._drive_state().get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return None
        return round(float(value), 6)

    @property
    def latitude(self) -> float | None:
        return self._coord("latitude")

    @property
    def longitude(self) -> float | None:
        return self._coord("longitude")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        drive_state = self._drive_state()
        speed_mph = drive_state.get("speed")
        speed_kmh = (
            round(float(speed_mph) * MILES_TO_KM, 1)
            if isinstance(speed_mph, (int, float)) and not isinstance(speed_mph, bool)
            else None
        )
        return {
            "heading": drive_state.get("heading"),
            "gps_as_of": drive_state.get("gps_as_of"),
            "shift_state": drive_state.get("shift_state"),
            "speed_kmh": speed_kmh,
            "active_route_destination": drive_state.get("active_route_destination"),
        }

