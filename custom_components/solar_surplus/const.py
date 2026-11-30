"""Costanti dell'integrazione."""

DOMAIN = "solar_surplus"

CONF_API_REGION = "api_region"
CONF_API_KEY = "api_key"
CONF_API_SECRET = "api_secret"
CONF_DEVICE_ID = "device_id"
CONF_CONFIG_PATH = "config_path"
CONF_DRIVER = "driver"
CONF_SOURCES = "sources"
CONF_INITIAL_SETTINGS = "initial_settings"

DEFAULT_DRIVER = "tuya_cloud"
API_REGIONS = ["eu", "us", "cn", "in"]

EVENT_DECISION = f"{DOMAIN}_event"

STORAGE_VERSION = 1
SAVE_DELAY_S = 5
LOG_SIZE = 50
