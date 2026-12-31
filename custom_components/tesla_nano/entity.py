"""Tesla Nano 实体基类 / Base entity for Tesla Nano."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TeslaNanoCoordinator


class TeslaNanoEntity(CoordinatorEntity[TeslaNanoCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: TeslaNanoCoordinator) -> None:
        super().__init__(coordinator)

    @property
    def device_info(self) -> DeviceInfo:
        info = DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.vehicle_id)},
            manufacturer="Tesla",
            name=self.coordinator.vehicle_name,
        )
        if self.coordinator.vehicle_vin:
            info["serial_number"] = self.coordinator.vehicle_vin
        if self.coordinator.data is not None:
            vehicle_state = self.coordinator.data.vehicle_data.get("vehicle_state")
            if isinstance(vehicle_state, dict):
                car_version = vehicle_state.get("car_version")
                if isinstance(car_version, str) and car_version:
                    info["sw_version"] = car_version
        return info

