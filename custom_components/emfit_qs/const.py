"""Constants for the Emfit QS (Cloud) integration."""

DOMAIN = "emfit_qs"

API_BASE = "https://qs-api.emfit.com/api/v1"
LOGIN_URL = f"{API_BASE}/login"

CONF_POLL_INTERVAL = "poll_interval"
DEFAULT_POLL_INTERVAL = 30  # seconds — deliberately polite; one poller per household
MIN_POLL_INTERVAL = 10

# Refresh the JWT a full day before its exp claim (tokens live ~7 days).
TOKEN_REFRESH_MARGIN_S = 24 * 3600

# Rolling in-memory buffer served to the vitals card, in hours (configurable).
CONF_BUFFER_HOURS = "buffer_hours"
DEFAULT_BUFFER_HOURS = 3
MAX_BUFFER_HOURS = 48

WS_CMD_HISTORY = f"{DOMAIN}/history"
