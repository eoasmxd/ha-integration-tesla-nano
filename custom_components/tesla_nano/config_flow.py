"""Tesla Nano 配置流与选项流 / Config flow and options flow for Tesla Nano."""

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import (
    TeslaNanoApiClient,
    TeslaNanoApiError,
    TeslaNanoAuthError,
    TeslaNanoConnectionError,
    build_authorize_url,
    extract_auth_code,
    generate_pkce_params,
)
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_ID,
    CONF_ACTIVE_INTERVAL,
    CONF_IDLE_INTERVAL,
    CONF_REFRESH_TOKEN,
    CONF_REGION,
    CONF_TOKEN_EXPIRES_AT,
    CONF_TRANSITION_INTERVAL,
    CONF_VEHICLES,
    CONF_WAKE_INTERVAL,
    DEFAULT_ACTIVE_INTERVAL,
    DEFAULT_IDLE_INTERVAL,
    DEFAULT_REGION,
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
    REGION_CN,
    REGION_GLOBAL,
)

CONF_CALLBACK_URL = "callback_url"
_LOGGER = logging.getLogger(__name__)


class TeslaNanoConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._region: str = DEFAULT_REGION
        self._code_verifier: str = ""
        self._auth_url: str = ""
        self._token_bundle: dict[str, Any] = {}
        self._vehicles: list[dict[str, Any]] = []
        self._existing_entry: ConfigEntry | None = None
        self._is_reconfigure: bool = False

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return TeslaNanoOptionsFlow(config_entry)

    async def _async_finish_auth(self) -> FlowResult:
        if self._existing_entry is not None:
            existing_account_id = str(
                self._existing_entry.data.get(CONF_ACCOUNT_ID) or ""
            )
            new_account_id = str(self._token_bundle.get("account_id") or "")
            if (
                existing_account_id
                and new_account_id
                and existing_account_id != new_account_id
            ):
                return self.async_abort(reason="wrong_account")

            updated_data = dict(self._existing_entry.data)
            updated_data[CONF_ACCESS_TOKEN] = self._token_bundle["access_token"]
            updated_data[CONF_REFRESH_TOKEN] = self._token_bundle["refresh_token"]
            updated_data[CONF_TOKEN_EXPIRES_AT] = self._token_bundle["expires_at"]
            self.hass.config_entries.async_update_entry(
                self._existing_entry, data=updated_data
            )
            await self.hass.config_entries.async_reload(self._existing_entry.entry_id)
            reason = (
                "reconfigure_successful"
                if self._is_reconfigure
                else "reauth_successful"
            )
            return self.async_abort(reason=reason)

        client = TeslaNanoApiClient(
            async_get_clientsession(self.hass), region=self._region
        )
        try:
            vehicles = await client.async_get_vehicles(
                self._token_bundle["access_token"]
            )
        except TeslaNanoAuthError as err:
            return self.async_abort(
                reason="auth_failed",
                description_placeholders={"error_detail": str(err)},
            )
        except TeslaNanoConnectionError as err:
            return self.async_abort(
                reason="cannot_connect",
                description_placeholders={"error_detail": str(err)},
            )
        except TeslaNanoApiError as err:
            return self.async_abort(
                reason="api_error",
                description_placeholders={"error_detail": str(err)},
            )
        except Exception as err:
            _LOGGER.exception("Unexpected error while fetching vehicles")
            return self.async_abort(
                reason="unknown",
                description_placeholders={"error_detail": str(err)},
            )

        if not vehicles:
            return self.async_abort(reason="no_vehicles")

        self._vehicles = vehicles
        return await self.async_step_select_vehicles()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            self._region = str(user_input[CONF_REGION])
            self._code_verifier = ""
            self._auth_url = ""
            return await self.async_step_pkce_auth()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_REGION, default=DEFAULT_REGION): SelectSelector(
                        SelectSelectorConfig(
                            options=[REGION_CN, REGION_GLOBAL],
                            translation_key="region",
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def _async_start_existing_entry_flow(
        self, is_reconfigure: bool
    ) -> FlowResult:
        self._existing_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        self._is_reconfigure = is_reconfigure
        self._code_verifier = ""
        self._auth_url = ""
        if self._existing_entry is not None:
            self._region = str(
                self._existing_entry.data.get(CONF_REGION, DEFAULT_REGION)
            )
        return await self.async_step_pkce_auth()

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> FlowResult:
        return await self._async_start_existing_entry_flow(is_reconfigure=False)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self._async_start_existing_entry_flow(is_reconfigure=True)

    async def async_step_pkce_auth(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        if not self._code_verifier or not self._auth_url:
            code_verifier, code_challenge, state = generate_pkce_params()
            self._code_verifier = code_verifier
            self._auth_url = build_authorize_url(
                code_challenge, state, region=self._region
            )

        if user_input is not None:
            try:
                code = extract_auth_code(user_input[CONF_CALLBACK_URL])
            except ValueError:
                errors["base"] = "invalid_callback"
            else:
                client = TeslaNanoApiClient(
                    async_get_clientsession(self.hass), region=self._region
                )
                try:
                    self._token_bundle = await client.async_exchange_code(
                        code, self._code_verifier
                    )
                except TeslaNanoAuthError:
                    errors["base"] = "invalid_auth"
                except TeslaNanoConnectionError:
                    errors["base"] = "cannot_connect"
                except TeslaNanoApiError:
                    errors["base"] = "unknown"
                except Exception:
                    _LOGGER.exception("Unexpected error while exchanging authorization code")
                    errors["base"] = "unknown"
                else:
                    return await self._async_finish_auth()

        return self.async_show_form(
            step_id="pkce_auth",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CALLBACK_URL): str,
                }
            ),
            errors=errors,
            description_placeholders={"auth_url": self._auth_url},
        )

    async def async_step_select_vehicles(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        options = [
            SelectOptionDict(
                value=str(item.get("id")),
                label=(
                    f"{item.get('display_name') or item.get('id')} ({item.get('vin')})"
                    if item.get("vin")
                    else str(item.get("display_name") or item.get("id"))
                ),
            )
            for item in self._vehicles
            if item.get("id") is not None
        ]
        default_values = [option["value"] for option in options]

        if user_input is not None:
            raw_selected = user_input.get(CONF_VEHICLES) or []
            selected_ids = [str(vehicle_id) for vehicle_id in raw_selected]
            if not selected_ids:
                errors["base"] = "no_vehicle_selected"
            else:
                selected_vehicles: list[dict[str, str]] = []
                for item in self._vehicles:
                    item_id = item.get("id")
                    if item_id is not None and str(item_id) in selected_ids:
                        selected_vehicles.append(
                            {
                                "id": str(item_id),
                                "vin": str(item.get("vin") or ""),
                                "name": str(
                                    item.get("display_name") or f"Tesla {item_id}"
                                ),
                            }
                        )
                if not selected_vehicles:
                    return self.async_abort(reason="no_vehicles")

                account_id = str(self._token_bundle.get("account_id") or "")
                unique_id = (
                    account_id
                    if account_id
                    else "_".join(sorted(item["id"] for item in selected_vehicles))
                )
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                email = str(self._token_bundle.get("email") or "")
                if email:
                    title = f"Tesla Nano ({email})"
                elif len(selected_vehicles) == 1:
                    single = selected_vehicles[0]
                    title = (
                        f"{single['name']} ({single['vin']})"
                        if single["vin"]
                        else single["name"]
                    )
                else:
                    title = f"Tesla Nano ({len(selected_vehicles)})"

                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_REGION: self._region,
                        CONF_ACCOUNT_ID: account_id,
                        CONF_VEHICLES: selected_vehicles,
                        CONF_ACCESS_TOKEN: self._token_bundle["access_token"],
                        CONF_REFRESH_TOKEN: self._token_bundle["refresh_token"],
                        CONF_TOKEN_EXPIRES_AT: self._token_bundle["expires_at"],
                    },
                    options={
                        CONF_ACTIVE_INTERVAL: DEFAULT_ACTIVE_INTERVAL,
                        CONF_TRANSITION_INTERVAL: DEFAULT_TRANSITION_INTERVAL,
                        CONF_IDLE_INTERVAL: DEFAULT_IDLE_INTERVAL,
                        CONF_WAKE_INTERVAL: DEFAULT_WAKE_INTERVAL,
                    },
                )

        return self.async_show_form(
            step_id="select_vehicles",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_VEHICLES, default=default_values): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
            errors=errors,
        )


class TeslaNanoOptionsFlow(OptionsFlow):
    def __init__(self, config_entry: ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_ACTIVE_INTERVAL: int(user_input[CONF_ACTIVE_INTERVAL]),
                    CONF_TRANSITION_INTERVAL: int(user_input[CONF_TRANSITION_INTERVAL]),
                    CONF_IDLE_INTERVAL: int(user_input[CONF_IDLE_INTERVAL]),
                    CONF_WAKE_INTERVAL: int(user_input[CONF_WAKE_INTERVAL]),
                },
            )

        options = self._config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_ACTIVE_INTERVAL,
                        default=int(
                            options.get(CONF_ACTIVE_INTERVAL, DEFAULT_ACTIVE_INTERVAL)
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_ACTIVE_INTERVAL,
                            max=MAX_ACTIVE_INTERVAL,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Required(
                        CONF_TRANSITION_INTERVAL,
                        default=int(
                            options.get(
                                CONF_TRANSITION_INTERVAL, DEFAULT_TRANSITION_INTERVAL
                            )
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_TRANSITION_INTERVAL,
                            max=MAX_TRANSITION_INTERVAL,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Required(
                        CONF_IDLE_INTERVAL,
                        default=int(
                            options.get(CONF_IDLE_INTERVAL, DEFAULT_IDLE_INTERVAL)
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_IDLE_INTERVAL,
                            max=MAX_IDLE_INTERVAL,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Required(
                        CONF_WAKE_INTERVAL,
                        default=int(
                            options.get(CONF_WAKE_INTERVAL, DEFAULT_WAKE_INTERVAL)
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_WAKE_INTERVAL,
                            max=MAX_WAKE_INTERVAL,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                }
            ),
        )

