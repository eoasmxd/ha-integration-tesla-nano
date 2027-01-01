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
    TeslaNanoRateLimitError,
    TeslaNanoVehicleAsleepError,
)
from .const import (
    ACTIVE_HOLD_SECONDS,
    BACKOFF_BASE_SECONDS,
    BACKOFF_MAX_SECONDS,
    CONF_ACCESS_TOKEN,
    CONF_ACTIVE_INTERVAL,
    CONF_IDLE_INTERVAL,
    CONF_REFRESH_TOKEN,
    CONF_TOKEN_EXPIRES_AT,
    CONF_TRANSITION_INTERVAL,
    CONF_WAKE_INTERVAL,
    DEFAULT_ACTIVE_INTERVAL,
    DEFAULT_IDLE_INTERVAL,
    DEFAULT_TRANSITION_INTERVAL,
    DEFAULT_WAKE_INTERVAL,
    DOMAIN,
    MAX_ACTIVE_INTERVAL,
    MAX_IDLE_INTERVAL,
    MAX_TRANSITION_INTERVAL,
    MAX_WAKE_INTERVAL,
    MIN_ACTIVE_INTERVAL,
    MIN_IDLE_INTERVAL,
    MIN_TRANSITION_INTERVAL,
    MIN_WAKE_INTERVAL,
    STORAGE_VERSION,
    SYNC_STATE_ACTIVE,
    SYNC_STATE_IDLE,
    SYNC_STATE_TRANSITION,
    SYNC_STATE_WAKING,
    TOKEN_KEEPALIVE_THRESHOLD_SECONDS,
    TOKEN_REFRESH_MARGIN_SECONDS,
    TRANSITION_DURATION_SECONDS,
    WAKE_POLL_DELAY_SECONDS,
    WAKE_POLL_MAX_RETRIES,
)

_LOGGER = logging.getLogger(__name__)
_ResponseT = TypeVar("_ResponseT")


@dataclass(frozen=True)
class TeslaNanoData:
    vehicle_data: dict[str, Any]
    sync_state: str
    last_update_time: datetime | None
    token_expires_at: datetime | None
    vehicle_online: bool | None
    active_window: bool


def _timestamp_to_utc(timestamp: float | int | None) -> datetime | None:
    if not isinstance(timestamp, (int, float)) or timestamp <= 0:
        return None
    return datetime.fromtimestamp(float(timestamp), tz=timezone.utc)


def _clamp_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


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
            except TeslaNanoRateLimitError:
                if (
                    not force_refresh
                    and self._access_token
                    and now_ts < self._token_expires_at - 30
                ):
                    return self._access_token
                raise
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

        self._active_interval: int = DEFAULT_ACTIVE_INTERVAL
        self._transition_interval: int = DEFAULT_TRANSITION_INTERVAL
        self._idle_interval: int = DEFAULT_IDLE_INTERVAL * 60
        self._wake_interval: int = DEFAULT_WAKE_INTERVAL * 60
        self._read_options(config_entry.options)

        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{config_entry.entry_id}.{self.vehicle_id}"
        )
        self._cached_vehicle_data: dict[str, Any] = {}
        self._last_update_time: datetime | None = None
        self._vehicle_online: bool | None = None
        self._sync_state: str = SYNC_STATE_IDLE
        self._active_hold_until: float = 0.0
        self._transition_until: float = 0.0
        self._last_wake_anchor: float = time.monotonic()
        self._wake_retries: int = 0
        self._consecutive_errors: int = 0

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.vehicle_id}",
            update_interval=timedelta(seconds=self._transition_interval),
        )

    def _read_options(self, options: Mapping[str, Any]) -> None:
        self._active_interval = _clamp_int(
            options.get(CONF_ACTIVE_INTERVAL),
            DEFAULT_ACTIVE_INTERVAL,
            MIN_ACTIVE_INTERVAL,
            MAX_ACTIVE_INTERVAL,
        )
        self._transition_interval = _clamp_int(
            options.get(CONF_TRANSITION_INTERVAL),
            DEFAULT_TRANSITION_INTERVAL,
            MIN_TRANSITION_INTERVAL,
            MAX_TRANSITION_INTERVAL,
        )
        self._idle_interval = (
            _clamp_int(
                options.get(CONF_IDLE_INTERVAL),
                DEFAULT_IDLE_INTERVAL,
                MIN_IDLE_INTERVAL,
                MAX_IDLE_INTERVAL,
            )
            * 60
        )
        self._wake_interval = (
            _clamp_int(
                options.get(CONF_WAKE_INTERVAL),
                DEFAULT_WAKE_INTERVAL,
                MIN_WAKE_INTERVAL,
                MAX_WAKE_INTERVAL,
            )
            * 60
        )

    def _compute_idle_interval(self, now: float) -> float:
        if self._wake_interval > 0:
            remaining = self._wake_interval - (now - self._last_wake_anchor)
            return min(float(self._idle_interval), max(1.0, remaining))
        return float(self._idle_interval)

    def _apply_phase_interval(self, now: float) -> None:
        if self._sync_state == SYNC_STATE_ACTIVE:
            interval = float(self._active_interval)
        elif self._sync_state == SYNC_STATE_TRANSITION:
            interval = float(self._transition_interval)
        elif self._sync_state == SYNC_STATE_WAKING:
            interval = float(WAKE_POLL_DELAY_SECONDS)
        else:
            interval = self._compute_idle_interval(now)
        self.update_interval = timedelta(seconds=interval)

    def _apply_error_backoff(self, err: Exception) -> None:
        self._consecutive_errors += 1
        backoff = float(
            min(
                BACKOFF_BASE_SECONDS * (2 ** (self._consecutive_errors - 1)),
                BACKOFF_MAX_SECONDS,
            )
        )
        if isinstance(err, TeslaNanoRateLimitError) and err.retry_after is not None:
            backoff = max(backoff, min(err.retry_after, float(BACKOFF_MAX_SECONDS)))
        self.update_interval = timedelta(seconds=backoff)

    def apply_options(self, options: Mapping[str, Any]) -> None:
        self._read_options(options)
        if self._consecutive_errors == 0:
            self._apply_phase_interval(time.monotonic())
        if self.data is not None:
            self.async_set_updated_data(self._build_data())

    def enter_slow_poll(self) -> None:
        self._active_hold_until = 0.0
        self._transition_until = 0.0
        self._wake_retries = 0
        self._consecutive_errors = 0
        self._sync_state = SYNC_STATE_IDLE
        self._apply_phase_interval(time.monotonic())
        self.async_set_updated_data(self._build_data())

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
            last_update_time=self._last_update_time,
            token_expires_at=self.token_manager.token_expires_at_utc,
            vehicle_online=self._vehicle_online,
            active_window=(self._sync_state == SYNC_STATE_ACTIVE),
        )

    def _normalize_and_apply_vehicle_data(
        self, response: dict[str, Any], *, from_manual: bool = False
    ) -> None:
        now = time.monotonic()
        was_online = self._vehicle_online
        was_waking = self._sync_state == SYNC_STATE_WAKING
        self._consecutive_errors = 0
        self._wake_retries = 0
        self._last_wake_anchor = now

        drive_state = response.get("drive_state")
        is_driving = False
        if isinstance(drive_state, dict):
            if drive_state.get("shift_state") in ("D", "R"):
                is_driving = True
            else:
                drive_state["shift_state"] = "P"
                drive_state["speed"] = 0

        climate_state = response.get("climate_state")
        is_climate_on = isinstance(climate_state, dict) and bool(
            climate_state.get("is_climate_on")
        )

        charge_state = response.get("charge_state")
        is_charging = isinstance(charge_state, dict) and charge_state.get(
            "charging_state"
        ) in ("Charging", "Starting")

        if is_driving or is_climate_on:
            self._active_hold_until = now + ACTIVE_HOLD_SECONDS
            self._transition_until = self._active_hold_until + TRANSITION_DURATION_SECONDS
            self._sync_state = SYNC_STATE_ACTIVE
        elif now < self._active_hold_until:
            self._sync_state = SYNC_STATE_ACTIVE
        elif is_charging or from_manual or was_waking or was_online is not True:
            self._active_hold_until = 0.0
            self._transition_until = now + TRANSITION_DURATION_SECONDS
            self._sync_state = SYNC_STATE_TRANSITION
        elif now < self._transition_until:
            self._sync_state = SYNC_STATE_TRANSITION
        else:
            self._active_hold_until = 0.0
            self._transition_until = 0.0
            self._sync_state = SYNC_STATE_IDLE

        self._cached_vehicle_data = response
        self._last_update_time = dt_util.utcnow()
        self._vehicle_online = response.get("state") == "online"
        self._apply_phase_interval(now)

    async def _async_update_data(self) -> TeslaNanoData:
        if self.token_manager.auth_failed:
            self._sync_state = SYNC_STATE_IDLE
            self.update_interval = timedelta(seconds=self._idle_interval)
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
            now = time.monotonic()
            self._consecutive_errors = 0
            self._vehicle_online = False
            self._active_hold_until = 0.0
            self._transition_until = 0.0
            if self._sync_state == SYNC_STATE_WAKING and self._wake_retries > 0:
                self._wake_retries -= 1
                self._apply_phase_interval(now)
            elif (
                self._wake_interval > 0
                and now - self._last_wake_anchor >= self._wake_interval
            ):
                self._last_wake_anchor = now
                try:
                    await self.token_manager.async_call_with_auth_retry(
                        lambda token: self.api_client.async_wake_up(
                            token, self.vehicle_id
                        )
                    )
                    self._sync_state = SYNC_STATE_WAKING
                    self._wake_retries = WAKE_POLL_MAX_RETRIES
                    self._apply_phase_interval(now)
                except ConfigEntryAuthFailed:
                    raise
                except TeslaNanoApiError as err:
                    self._sync_state = SYNC_STATE_IDLE
                    self._apply_error_backoff(err)
                    if self._consecutive_errors == 1:
                        _LOGGER.warning(
                            "Failed to wake vehicle %s: %s", self.vehicle_id, err
                        )
            else:
                self._sync_state = SYNC_STATE_IDLE
                self._apply_phase_interval(now)
            return self._build_data()
        except (UpdateFailed, TeslaNanoApiError) as err:
            self._apply_error_backoff(err)
            if self._consecutive_errors == 1:
                _LOGGER.warning(
                    "Failed to fetch vehicle data for %s: %s", self.vehicle_id, err
                )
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
            now = time.monotonic()
            self._consecutive_errors = 0
            self._vehicle_online = False
            self._active_hold_until = 0.0
            self._transition_until = 0.0
            self._last_wake_anchor = now
            try:
                await self.token_manager.async_call_with_auth_retry(
                    lambda token: self.api_client.async_wake_up(token, self.vehicle_id)
                )
                self._sync_state = SYNC_STATE_WAKING
                self._wake_retries = WAKE_POLL_MAX_RETRIES
                self._apply_phase_interval(now)
            except ConfigEntryAuthFailed:
                self.config_entry.async_start_reauth(self.hass)
                return
            except TeslaNanoApiError as err:
                self._sync_state = SYNC_STATE_IDLE
                self._apply_error_backoff(err)
                _LOGGER.warning("Failed to wake vehicle %s: %s", self.vehicle_id, err)
            self.async_set_updated_data(self._build_data())
            return
        except (UpdateFailed, TeslaNanoApiError) as err:
            self._apply_error_backoff(err)
            _LOGGER.warning("Failed to refresh vehicle %s: %s", self.vehicle_id, err)
            self.async_set_updated_data(self._build_data())
            return

        self._normalize_and_apply_vehicle_data(response, from_manual=True)
        await self.async_save_cache()
        self.async_set_updated_data(self._build_data())


@dataclass
class TeslaNanoRuntimeData:
    token_manager: TeslaNanoTokenManager
    coordinators: dict[str, TeslaNanoCoordinator]
    applied_options: dict[str, Any]
