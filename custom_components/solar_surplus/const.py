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
CONF_LOCAL_HOST = "local_host"
CONF_LOCAL_KEY = "local_key"
CONF_LOCAL_VERSION = "local_version"
LOCAL_VERSIONS = ["3.5", "3.4", "3.3"]

DEFAULT_DRIVER = "tuya_cloud"
API_REGIONS = ["eu", "us", "cn", "in"]

EVENT_DECISION = f"{DOMAIN}_event"

STORAGE_VERSION = 1
SAVE_DELAY_S = 5
LOG_SIZE = 50
