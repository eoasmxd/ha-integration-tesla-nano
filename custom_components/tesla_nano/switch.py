"""Tesla Nano 开关平台 / Switch platform for Tesla Nano."""

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SYNC_STATE_WAKING
from .coordinator import TeslaNanoCoordinator, TeslaNanoRuntimeData
from .entity import TeslaNanoEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime_data: TeslaNanoRuntimeData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        TeslaNanoWakeSwitch(coordinator)
        for coordinator in runtime_data.coordinators.values()
    )


class TeslaNanoWakeSwitch(TeslaNanoEntity, SwitchEntity):
    _attr_translation_key = "wake_and_refresh"

    def __init__(self, coordinator: TeslaNanoCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.vehicle_id}_wake_and_refresh"

    @property
    def is_on(self) -> bool | None:
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.vehicle_online

    @property
    def icon(self) -> str:
        data = self.coordinator.data
        if data is None or data.vehicle_online:
            return "mdi:car-connected"
        if data.sync_state == SYNC_STATE_WAKING:
            return "mdi:car-clock"
        return "mdi:sleep"

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_manual_wake_and_refresh()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_manual_wake_and_refresh()
        self.async_write_ha_state()

