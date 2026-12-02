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

# Cloud sleep-report archive (cloud entries): after each successful save,
# delete captures older than this many days. 0 = keep forever (the default).
CONF_REPORT_RETENTION_DAYS = "report_retention_days"
DEFAULT_REPORT_RETENTION_DAYS = 0
MAX_REPORT_RETENTION_DAYS = 3650

# An entry uses the cloud when it holds credentials, and local push when it
# holds a webhook id; either or both. Entries made before local push existed
# are cloud-only and need no migration.

# Local push: the controller's "REST API" setting POSTs every reading to one
# URL (20 s at the fastest interval, plus at once on in_bed / restless /
# fast-movement / intention-to-leave changes). We give it an HA webhook.
CONF_WEBHOOK_ID = "webhook_id"
CONF_SERIAL = "serial_number"
CONF_TOKEN = "token"
# No local reading for this long = local feed down (entities fall back to the
# cloud, or go unavailable without one). Same 75 s gate as our reference
# logger: one lost 20 s POST does not flap the entities.
CONF_STALE_S = "stale_seconds"
DEFAULT_STALE_S = 75
