"""Tesla Nano 集成常量定义 / Constants for the Tesla Nano integration."""

from homeassistant.const import Platform

DOMAIN = "tesla_nano"
PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.DEVICE_TRACKER,
    Platform.SWITCH,
]

REGION_CN = "cn"
REGION_GLOBAL = "global"
DEFAULT_REGION = REGION_CN

REGION_ENDPOINTS: dict[str, dict[str, str]] = {
    REGION_CN: {
        "auth_base_url": "https://auth.tesla.cn/oauth2/v3",
        "api_base_url": "https://owner-api.vn.cloud.tesla.cn",
    },
    REGION_GLOBAL: {
        "auth_base_url": "https://auth.tesla.com/oauth2/v3",
        "api_base_url": "https://owner-api.teslamotors.com",
    },
}

AUTH_REDIRECT_URI = "https://auth.tesla.com/void/callback"
AUTH_CLIENT_ID = "ownerapi"
AUTH_SCOPE = "openid email offline_access"

VEHICLE_DATA_ENDPOINTS = (
    "charge_state;climate_state;drive_state;location_data;vehicle_state"
)

CONF_REGION = "region"
CONF_ACCOUNT_ID = "account_id"
CONF_VEHICLES = "vehicles"
CONF_ACCESS_TOKEN = "access_token"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_TOKEN_EXPIRES_AT = "token_expires_at"
CONF_ACTIVE_INTERVAL = "active_interval"
CONF_TRANSITION_INTERVAL = "transition_interval"
CONF_IDLE_INTERVAL = "idle_interval"
CONF_WAKE_INTERVAL = "wake_interval"

DEFAULT_ACTIVE_INTERVAL = 6
MIN_ACTIVE_INTERVAL = 3
MAX_ACTIVE_INTERVAL = 300

DEFAULT_TRANSITION_INTERVAL = 60
MIN_TRANSITION_INTERVAL = 10
MAX_TRANSITION_INTERVAL = 300

DEFAULT_IDLE_INTERVAL = 10
MIN_IDLE_INTERVAL = 1
MAX_IDLE_INTERVAL = 120

DEFAULT_WAKE_INTERVAL = 60
MIN_WAKE_INTERVAL = 0
MAX_WAKE_INTERVAL = 1440

ACTIVE_HOLD_SECONDS = 60
TRANSITION_DURATION_SECONDS = 300
WAKE_POLL_DELAY_SECONDS = 15
WAKE_POLL_MAX_RETRIES = 2

BACKOFF_BASE_SECONDS = 30
BACKOFF_MAX_SECONDS = 600

DEFAULT_TOKEN_TTL_SECONDS = 28800
TOKEN_REFRESH_MARGIN_SECONDS = 1800
TOKEN_KEEPALIVE_INTERVAL_HOURS = 4
TOKEN_KEEPALIVE_THRESHOLD_SECONDS = 16200

MILES_TO_KM = 1.609344

SYNC_STATE_ACTIVE = "Active"
SYNC_STATE_TRANSITION = "Transition"
SYNC_STATE_IDLE = "Idle"
SYNC_STATE_WAKING = "Waking"

STORAGE_VERSION = 1

