"""Tesla Owner API 异步客户端与 PKCE 工具 / Async Tesla Owner API client and PKCE helpers."""

import base64
import hashlib
import json
import secrets
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import aiohttp

from .const import (
    AUTH_CLIENT_ID,
    AUTH_REDIRECT_URI,
    AUTH_SCOPE,
    DEFAULT_REGION,
    DEFAULT_TOKEN_TTL_SECONDS,
    REGION_ENDPOINTS,
    VEHICLE_DATA_ENDPOINTS,
)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)
AUTH_ERROR_CODES = {"invalid_grant", "login_required", "unauthorized_client"}


def get_region_endpoints(region: str) -> dict[str, str]:
    return REGION_ENDPOINTS.get(region, REGION_ENDPOINTS[DEFAULT_REGION])


def _extract_error_detail(status: int, payload: dict[str, Any], raw_text: str) -> str:
    detail = (
        payload.get("error_description")
        or payload.get("error")
        or payload.get("message")
        or raw_text[:200].strip()
    )
    if detail:
        return f"HTTP {status}: {detail}"
    return f"HTTP {status}"


class TeslaNanoApiError(Exception):
    pass


class TeslaNanoAuthError(TeslaNanoApiError):
    pass


class TeslaNanoVehicleAsleepError(TeslaNanoApiError):
    pass


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    try:
        seconds = float(header_value.strip())
    except ValueError:
        return None
    return seconds if seconds > 0 else None


class TeslaNanoConnectionError(TeslaNanoApiError):
    pass


class TeslaNanoRateLimitError(TeslaNanoConnectionError):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def generate_pkce_params() -> tuple[str, str, str]:
    code_verifier = secrets.token_urlsafe(64)[:86]
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    state = secrets.token_urlsafe(16)
    return code_verifier, code_challenge, state


def build_authorize_url(
    code_challenge: str,
    state: str,
    region: str = DEFAULT_REGION,
) -> str:
    auth_base_url = get_region_endpoints(region)["auth_base_url"]
    params: dict[str, str] = {
        "client_id": AUTH_CLIENT_ID,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "redirect_uri": AUTH_REDIRECT_URI,
        "response_type": "code",
        "scope": AUTH_SCOPE,
        "state": state,
    }
    return f"{auth_base_url}/authorize?{urlencode(params)}"


def extract_auth_code(callback_input: str) -> str:
    cleaned = callback_input.strip()
    if not cleaned:
        raise ValueError("Empty callback input")

    if "://" in cleaned or "?" in cleaned:
        parsed = urlparse(cleaned)
        codes = parse_qs(parsed.query).get("code")
        if codes and codes[0].strip():
            return codes[0].strip()
        raise ValueError("Missing code parameter in callback URL")

    return cleaned


def decode_jwt_payload(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    payload_segment = parts[1]
    padding = "=" * (-len(payload_segment) % 4)
    try:
        decoded = base64.urlsafe_b64decode(payload_segment + padding)
        payload = json.loads(decoded.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def decode_jwt_exp(access_token: str) -> float | None:
    exp_value = decode_jwt_payload(access_token).get("exp")
    if isinstance(exp_value, (int, float)):
        return float(exp_value)
    return None


def _build_token_bundle(
    payload: dict[str, Any], fallback_refresh_token: str = ""
) -> dict[str, Any]:
    access_token = payload.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise TeslaNanoConnectionError("Missing access_token in token response")

    refresh_token = payload.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        refresh_token = fallback_refresh_token

    expires_in_raw = payload.get("expires_in", DEFAULT_TOKEN_TTL_SECONDS)
    try:
        expires_in = int(expires_in_raw)
    except (TypeError, ValueError):
        expires_in = DEFAULT_TOKEN_TTL_SECONDS

    access_payload = decode_jwt_payload(access_token)
    account_id = access_payload.get("sub")
    id_token = payload.get("id_token")
    email = decode_jwt_payload(id_token).get("email") if isinstance(id_token, str) else ""

    expires_at = decode_jwt_exp(access_token) or (time.time() + expires_in)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_at": expires_at,
        "account_id": account_id if isinstance(account_id, str) else "",
        "email": email if isinstance(email, str) else "",
    }


class TeslaNanoApiClient:
    """Tesla OAuth2 与 Owner API 异步客户端 / Async client for Tesla OAuth2 and Owner API."""

    def __init__(
        self, session: aiohttp.ClientSession, region: str = DEFAULT_REGION
    ) -> None:
        self._session = session
        endpoints = get_region_endpoints(region)
        self._auth_token_url = f"{endpoints['auth_base_url']}/token"
        self._api_base_url = endpoints["api_base_url"]

    async def _post_token(self, body: dict[str, str]) -> tuple[int, dict[str, Any]]:
        try:
            async with self._session.post(
                self._auth_token_url,
                json=body,
                timeout=REQUEST_TIMEOUT,
            ) as response:
                status = response.status
                retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                text = await response.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise TeslaNanoConnectionError(f"Token request failed: {err}") from err

        if status == 429:
            raise TeslaNanoRateLimitError(
                "Token service rate limited (HTTP 429)", retry_after=retry_after
            )
        if status >= 500:
            raise TeslaNanoConnectionError(f"Token service error (HTTP {status})")

        try:
            payload = json.loads(text) if text else {}
        except ValueError as err:
            raise TeslaNanoConnectionError(
                f"Invalid JSON from token endpoint (HTTP {status})"
            ) from err

        if not isinstance(payload, dict):
            raise TeslaNanoConnectionError(
                f"Unexpected token response format (HTTP {status})"
            )

        return status, payload

    async def async_exchange_code(
        self, code: str, code_verifier: str
    ) -> dict[str, Any]:
        status, payload = await self._post_token(
            {
                "grant_type": "authorization_code",
                "client_id": AUTH_CLIENT_ID,
                "code": code,
                "code_verifier": code_verifier,
                "redirect_uri": AUTH_REDIRECT_URI,
            }
        )
        if status in (400, 401, 403) or payload.get("error") in AUTH_ERROR_CODES:
            detail = payload.get("error_description") or payload.get("error") or status
            raise TeslaNanoAuthError(f"Token exchange failed: {detail}")
        if status >= 400:
            raise TeslaNanoApiError(f"Token exchange error (HTTP {status})")
        return _build_token_bundle(payload)

    async def async_refresh_token(self, refresh_token: str) -> dict[str, Any]:
        if not refresh_token:
            raise TeslaNanoAuthError("Missing refresh_token")

        status, payload = await self._post_token(
            {
                "grant_type": "refresh_token",
                "client_id": AUTH_CLIENT_ID,
                "refresh_token": refresh_token,
                "scope": AUTH_SCOPE,
            }
        )
        if status in (400, 401, 403) or payload.get("error") in AUTH_ERROR_CODES:
            detail = payload.get("error_description") or payload.get("error") or status
            raise TeslaNanoAuthError(f"Refresh token invalid: {detail}")
        if status >= 400:
            raise TeslaNanoApiError(f"Token refresh error (HTTP {status})")
        return _build_token_bundle(payload, fallback_refresh_token=refresh_token)

    async def _request_owner_api(
        self,
        method: str,
        path: str,
        access_token: str,
        params: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any], str]:
        url = f"{self._api_base_url}{path}"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        }
        try:
            async with self._session.request(
                method,
                url,
                headers=headers,
                params=params,
                timeout=REQUEST_TIMEOUT,
            ) as response:
                status = response.status
                retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                text = await response.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise TeslaNanoConnectionError(f"Tesla API request failed: {err}") from err

        if status == 401:
            raise TeslaNanoAuthError("Access token invalid or expired (HTTP 401)")
        if status == 408:
            raise TeslaNanoVehicleAsleepError("Vehicle asleep (HTTP 408)")
        if status == 429:
            raise TeslaNanoRateLimitError(
                "Tesla API rate limited (HTTP 429)", retry_after=retry_after
            )
        if status >= 500:
            raise TeslaNanoConnectionError(
                f"Tesla API server error (HTTP {status}: {text[:200].strip()})"
            )

        try:
            payload = json.loads(text) if text else {}
        except ValueError as err:
            raise TeslaNanoConnectionError(
                f"Invalid JSON from Tesla API (HTTP {status})"
            ) from err

        if not isinstance(payload, dict):
            raise TeslaNanoConnectionError(
                f"Unexpected Tesla API response format (HTTP {status})"
            )

        return status, payload, text

    async def async_get_vehicles(self, access_token: str) -> list[dict[str, Any]]:
        status, payload, text = await self._request_owner_api(
            "GET", "/api/1/products", access_token
        )
        if status >= 400:
            detail = _extract_error_detail(status, payload, text)
            raise TeslaNanoApiError(f"Failed to fetch vehicles ({detail})")
        products = payload.get("response")
        if not isinstance(products, list) or not products:
            return []
        return [
            item
            for item in products
            if isinstance(item, dict)
            and item.get("id") is not None
            and (item.get("vin") is not None or item.get("vehicle_id") is not None)
        ]

    async def async_get_vehicle_data(
        self, access_token: str, vehicle_id: str | int
    ) -> dict[str, Any]:
        status, payload, text = await self._request_owner_api(
            "GET",
            f"/api/1/vehicles/{vehicle_id}/vehicle_data",
            access_token,
            params={"endpoints": VEHICLE_DATA_ENDPOINTS},
        )
        response_data = payload.get("response")
        if isinstance(response_data, dict) and response_data:
            return response_data

        error_text = str(payload.get("error") or "")
        if error_text.startswith("vehicle unavailable:"):
            raise TeslaNanoVehicleAsleepError(error_text)
        detail = _extract_error_detail(status, payload, text)
        if status >= 400:
            raise TeslaNanoApiError(f"Failed to fetch vehicle data ({detail})")
        raise TeslaNanoApiError(error_text or f"Empty vehicle data response ({detail})")

    async def async_wake_up(
        self, access_token: str, vehicle_id: str | int
    ) -> dict[str, Any]:
        status, payload, text = await self._request_owner_api(
            "POST", f"/api/1/vehicles/{vehicle_id}/wake_up", access_token
        )
        if status >= 400:
            detail = _extract_error_detail(status, payload, text)
            raise TeslaNanoApiError(f"Failed to wake vehicle ({detail})")
        response_data = payload.get("response")
        return response_data if isinstance(response_data, dict) else {}

