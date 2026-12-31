"""账号级令牌管理与单车轮询协调器 / Account-level token manager and per-vehicle update coordinator."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import time
from typing import Any, TypeVar

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    TeslaNanoApiClient,
    TeslaNanoApiError,
    TeslaNanoAuthError,
    TeslaNanoConnectionError,
    TeslaNanoVehicleAsleepError,
)
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_REFRESH_TOKEN,
    CONF_TICK_INTERVAL,
    CONF_TOKEN_EXPIRES_AT,
    COUNTDOWN_ACTIVE_RESET,
    COUNTDOWN_IDLE_RESET,
    DEFAULT_TICK_INTERVAL,
    DOMAIN,
    STORAGE_VERSION,
    SYNC_STATE_ACTIVE,
    SYNC_STATE_CACHE,
    SYNC_STATE_WAKING,
    TOKEN_KEEPALIVE_THRESHOLD_SECONDS,
    TOKEN_REFRESH_MARGIN_SECONDS,
)

_LOGGER = logging.getLogger(__name__)
_ResponseT = TypeVar("_ResponseT")


@dataclass(frozen=True)
class TeslaNanoData:
    vehicle_data: dict[str, Any]
    sync_state: str
    countdown: int
    last_update_time: datetime | None
    token_expires_at: datetime | None
    vehicle_online: bool | None
    active_window: bool


def _timestamp_to_utc(timestamp: float | int | None) -> datetime | None:
    if not isinstance(timestamp, (int, float)) or timestamp <= 0:
        return None
    return datetime.fromtimestamp(float(timestamp), tz=timezone.utc)


def _should_poll_for_countdown(countdown: int) -> bool:
    return (
        countdown % 100 == 0
        or (countdown >= 550 and countdown % 10 == 0)
        or countdown > 600
    )


class TeslaNanoTokenManager:
    """按账号串行刷新并持久化共享 OAuth2 令牌 / Serializes and persists shared OAuth2 tokens per account."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        api_client: TeslaNanoApiClient,
    ) -> None:
        self.hass = hass
        self.config_entry = config_entry
        self.api_client = api_client
        self._access_token: str = str(config_entry.data.get(CONF_ACCESS_TOKEN, ""))
        self._refresh_token: str = str(config_entry.data.get(CONF_REFRESH_TOKEN, ""))
        self._token_expires_at: float = float(
            config_entry.data.get(CONF_TOKEN_EXPIRES_AT, 0.0) or 0.0
        )
        self._token_lock = asyncio.Lock()
        self._auth_failed: bool = False

    @property
    def auth_failed(self) -> bool:
        return self._auth_failed

    @property
    def token_expires_at_utc(self) -> datetime | None:
        return _timestamp_to_utc(self._token_expires_at)

    def _persist_tokens(
        self, access_token: str, refresh_token: str, expires_at: float
    ) -> None:
        self._access_token = access_token
        self._refresh_token = refresh_token
        self._token_expires_at = expires_at

        updated_data = dict(self.config_entry.data)
        updated_data[CONF_ACCESS_TOKEN] = access_token
        updated_data[CONF_REFRESH_TOKEN] = refresh_token
        updated_data[CONF_TOKEN_EXPIRES_AT] = expires_at
        self.hass.config_entries.async_update_entry(
            self.config_entry, data=updated_data
        )

    async def async_ensure_valid_token(
        self,
        force_refresh: bool = False,
        refresh_margin: int = TOKEN_REFRESH_MARGIN_SECONDS,
    ) -> str:
        async with self._token_lock:
            if self._auth_failed:
                raise ConfigEntryAuthFailed(
                    "Authentication failed, waiting for re-authentication"
                )
            now_ts = time.time()
            needs_refresh = (
                force_refresh
                or not self._access_token
                or now_ts >= self._token_expires_at - refresh_margin
            )
            if not needs_refresh:
                return self._access_token

            try:
                bundle = await self.api_client.async_refresh_token(self._refresh_token)
            except TeslaNanoAuthError as err:
                self._auth_failed = True
                raise ConfigEntryAuthFailed(str(err)) from err
            except TeslaNanoConnectionError as err:
                if (
                    not force_refresh
                    and self._access_token
                    and now_ts < self._token_expires_at - 30
                ):
                    return self._access_token
                raise UpdateFailed(str(err)) from err

            self._persist_tokens(
                bundle["access_token"],
                bundle["refresh_token"],
                float(bundle["expires_at"]),
            )
            return self._access_token

    async def async_call_with_auth_retry(
        self, api_call: Callable[[str], Awaitable[_ResponseT]]
    ) -> _ResponseT:
        token = await self.async_ensure_valid_token()
        try:
            return await api_call(token)
        except TeslaNanoAuthError:
            refreshed_token = await self.async_ensure_valid_token(force_refresh=True)
            try:
                return await api_call(refreshed_token)
            except TeslaNanoAuthError as err:
                self._auth_failed = True
                raise ConfigEntryAuthFailed(str(err)) from err

    async def async_keepalive_token(
        self,
        coordinators: list["TeslaNanoCoordinator"],
        _now: datetime | None = None,
    ) -> None:
        if self._auth_failed:
            return
        try:
            await self.async_ensure_valid_token(
                refresh_margin=TOKEN_KEEPALIVE_THRESHOLD_SECONDS
            )
        except ConfigEntryAuthFailed as err:
            _LOGGER.error("Token keepalive failed, re-authentication required: %s", err)
            self.config_entry.async_start_reauth(self.hass)
            return
        except (UpdateFailed, TeslaNanoApiError):
            return

        for coordinator in coordinators:
            coordinator.notify_token_updated()


class TeslaNanoCoordinator(DataUpdateCoordinator[TeslaNanoData]):
    """管理单车防休眠轮询状态机与本地缓存 / Manages per-vehicle sleep-aware polling and persistent cache."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        api_client: TeslaNanoApiClient,
        token_manager: TeslaNanoTokenManager,
        vehicle_id: str,
        vehicle_vin: str,
        vehicle_name: str,
    ) -> None:
        self.config_entry = config_entry
        self.api_client = api_client
        self.token_manager = token_manager

        self.vehicle_id = str(vehicle_id)
        self.vehicle_vin = str(vehicle_vin)
        self.vehicle_name = str(vehicle_name or f"Tesla {self.vehicle_id}")

        tick_interval = int(
            config_entry.options.get(CONF_TICK_INTERVAL, DEFAULT_TICK_INTERVAL)
        )

        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{config_entry.entry_id}.{self.vehicle_id}"
        )
        self._cached_vehicle_data: dict[str, Any] = {}
        self._last_update_time: datetime | None = None
        self._vehicle_online: bool | None = None
        self._sync_state: str = SYNC_STATE_CACHE
        self._countdown: int = COUNTDOWN_IDLE_RESET + 1

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.vehicle_id}",
            update_interval=timedelta(seconds=tick_interval),
        )

    def apply_options(self, options: Mapping[str, Any]) -> None:
        tick_interval = int(options.get(CONF_TICK_INTERVAL, DEFAULT_TICK_INTERVAL))
        self.update_interval = timedelta(seconds=tick_interval)

    def notify_token_updated(self) -> None:
        if self.data is not None:
            self.async_set_updated_data(self._build_data())

    async def async_load_cache(self) -> None:
        saved = await self._store.async_load()
        if not isinstance(saved, dict):
            return
        cached_data = saved.get("vehicle_data")
        if isinstance(cached_data, dict):
            self._cached_vehicle_data = cached_data
        raw_time = saved.get("last_update_time")
        if isinstance(raw_time, str):
            parsed = dt_util.parse_datetime(raw_time)
            if parsed is not None:
                self._last_update_time = dt_util.as_utc(parsed)

    async def async_save_cache(self) -> None:
        await self._store.async_save(
            {
                "vehicle_data": self._cached_vehicle_data,
                "last_update_time": (
                    self._last_update_time.isoformat()
                    if self._last_update_time is not None
                    else None
                ),
            }
        )

    def _build_data(self) -> TeslaNanoData:
        return TeslaNanoData(
            vehicle_data=self._cached_vehicle_data,
            sync_state=self._sync_state,
            countdown=self._countdown,
            last_update_time=self._last_update_time,
            token_expires_at=self.token_manager.token_expires_at_utc,
            vehicle_online=self._vehicle_online,
            active_window=(
                self._countdown % 100 == 0 or self._countdown >= 590
            ),
        )

    def _normalize_and_apply_vehicle_data(self, response: dict[str, Any]) -> None:
        next_countdown = COUNTDOWN_IDLE_RESET

        drive_state = response.get("drive_state")
        if isinstance(drive_state, dict):
            shift_state = drive_state.get("shift_state")
            if shift_state in ("D", "R"):
                next_countdown = COUNTDOWN_ACTIVE_RESET
            else:
                drive_state["shift_state"] = "P"
                drive_state["speed"] = 0

        climate_state = response.get("climate_state")
        if isinstance(climate_state, dict) and climate_state.get("is_climate_on"):
            next_countdown = COUNTDOWN_ACTIVE_RESET

        self._countdown = next_countdown
        self._cached_vehicle_data = response
        self._last_update_time = dt_util.utcnow()
        self._vehicle_online = response.get("state") == "online"
        self._sync_state = SYNC_STATE_ACTIVE

    async def _async_update_data(self) -> TeslaNanoData:
        if self.token_manager.auth_failed:
            self._sync_state = SYNC_STATE_CACHE
            return self._build_data()

        self._countdown -= 1
        if self._countdown < 0:
            self._countdown = COUNTDOWN_IDLE_RESET

        if not _should_poll_for_countdown(self._countdown):
            self._sync_state = SYNC_STATE_CACHE
            return self._build_data()

        try:
            response = await self.token_manager.async_call_with_auth_retry(
                lambda token: self.api_client.async_get_vehicle_data(
                    token, self.vehicle_id
                )
            )
        except ConfigEntryAuthFailed:
            raise
        except TeslaNanoVehicleAsleepError:
            self._vehicle_online = False
            if self._countdown == 0:
                try:
                    await self.token_manager.async_call_with_auth_retry(
                        lambda token: self.api_client.async_wake_up(
                            token, self.vehicle_id
                        )
                    )
                    self._sync_state = SYNC_STATE_WAKING
                except ConfigEntryAuthFailed:
                    raise
                except TeslaNanoApiError:
                    self._sync_state = SYNC_STATE_CACHE
            else:
                self._sync_state = SYNC_STATE_CACHE
            return self._build_data()
        except (UpdateFailed, TeslaNanoApiError) as err:
            _LOGGER.warning("Failed to fetch vehicle data for %s: %s", self.vehicle_id, err)
            self._sync_state = SYNC_STATE_CACHE
            return self._build_data()

        self._normalize_and_apply_vehicle_data(response)
        await self.async_save_cache()
        return self._build_data()

    async def async_manual_wake_and_refresh(self) -> None:
        if self.token_manager.auth_failed:
            self.config_entry.async_start_reauth(self.hass)
            return

        try:
            response = await self.token_manager.async_call_with_auth_retry(
                lambda token: self.api_client.async_get_vehicle_data(
                    token, self.vehicle_id
                )
            )
        except ConfigEntryAuthFailed:
            self.config_entry.async_start_reauth(self.hass)
            return
        except TeslaNanoVehicleAsleepError:
            self._vehicle_online = False
            self._countdown = COUNTDOWN_IDLE_RESET + 1
            try:
                await self.token_manager.async_call_with_auth_retry(
                    lambda token: self.api_client.async_wake_up(token, self.vehicle_id)
                )
                self._sync_state = SYNC_STATE_WAKING
            except ConfigEntryAuthFailed:
                self.config_entry.async_start_reauth(self.hass)
                return
            except TeslaNanoApiError as err:
                _LOGGER.warning("Failed to wake vehicle %s: %s", self.vehicle_id, err)
                self._sync_state = SYNC_STATE_CACHE
            self.async_set_updated_data(self._build_data())
            return
        except (UpdateFailed, TeslaNanoApiError) as err:
            _LOGGER.warning("Failed to refresh vehicle %s: %s", self.vehicle_id, err)
            self._sync_state = SYNC_STATE_CACHE
            self.async_set_updated_data(self._build_data())
            return

        self._normalize_and_apply_vehicle_data(response)
        await self.async_save_cache()
        self.async_set_updated_data(self._build_data())


@dataclass
class TeslaNanoRuntimeData:
    token_manager: TeslaNanoTokenManager
    coordinators: dict[str, TeslaNanoCoordinator]
    applied_options: dict[str, Any]
