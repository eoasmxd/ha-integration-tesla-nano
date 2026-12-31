"""Tesla Nano 集成入口 / Integration entry point for Tesla Nano."""

from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from .api import TeslaNanoApiClient
from .const import (
    CONF_REGION,
    CONF_VEHICLES,
    DEFAULT_REGION,
    DOMAIN,
    PLATFORMS,
    TOKEN_KEEPALIVE_INTERVAL_HOURS,
)
from .coordinator import (
    TeslaNanoCoordinator,
    TeslaNanoRuntimeData,
    TeslaNanoTokenManager,
)


def _extract_vehicles_from_entry(entry: ConfigEntry) -> list[dict[str, str]]:
    raw_vehicles = entry.data.get(CONF_VEHICLES)
    if not isinstance(raw_vehicles, list):
        return []
    vehicles: list[dict[str, str]] = []
    for item in raw_vehicles:
        if isinstance(item, dict) and item.get("id") is not None:
            vehicle_id = str(item["id"])
            vehicles.append(
                {
                    "id": vehicle_id,
                    "vin": str(item.get("vin") or ""),
                    "name": str(item.get("name") or f"Tesla {vehicle_id}"),
                }
            )
    return vehicles


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    session = async_get_clientsession(hass)
    region = str(entry.data.get(CONF_REGION, DEFAULT_REGION))
    api_client = TeslaNanoApiClient(session, region=region)
    token_manager = TeslaNanoTokenManager(hass, entry, api_client)

    coordinators: dict[str, TeslaNanoCoordinator] = {}
    for vehicle in _extract_vehicles_from_entry(entry):
        coordinator = TeslaNanoCoordinator(
            hass=hass,
            config_entry=entry,
            api_client=api_client,
            token_manager=token_manager,
            vehicle_id=vehicle["id"],
            vehicle_vin=vehicle["vin"],
            vehicle_name=vehicle["name"],
        )
        await coordinator.async_load_cache()
        await coordinator.async_config_entry_first_refresh()
        coordinators[vehicle["id"]] = coordinator

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = TeslaNanoRuntimeData(
        token_manager=token_manager,
        coordinators=coordinators,
        applied_options=dict(entry.options),
    )

    async def _async_keepalive(_now: datetime) -> None:
        await token_manager.async_keepalive_token(list(coordinators.values()), _now)

    entry.async_on_unload(
        async_track_time_interval(
            hass,
            _async_keepalive,
            timedelta(hours=TOKEN_KEEPALIVE_INTERVAL_HOURS),
        )
    )
    entry.async_on_unload(entry.add_update_listener(async_update_options))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_update_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    runtime_data: TeslaNanoRuntimeData | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )
    if runtime_data is None:
        return
    current_options = dict(entry.options)
    if current_options != runtime_data.applied_options:
        runtime_data.applied_options = current_options
        for coordinator in runtime_data.coordinators.values():
            coordinator.apply_options(current_options)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        if not hass.data.get(DOMAIN):
            hass.data.pop(DOMAIN, None)
    return unload_ok
