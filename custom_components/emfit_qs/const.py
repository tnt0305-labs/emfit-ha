"""Constants for the Emfit QS (Cloud) integration."""

DOMAIN = "emfit_qs"

API_BASE = "https://qs-api.emfit.com/api/v1"
LOGIN_URL = f"{API_BASE}/login"

CONF_POLL_INTERVAL = "poll_interval"
DEFAULT_POLL_INTERVAL = 30  # seconds — deliberately polite; one poller per household
# Agreed with Emfit (2026-12): never poll the cloud faster than this.
MIN_POLL_INTERVAL = 30

# Refresh the JWT a full day before its exp claim (tokens live ~7 days).
TOKEN_REFRESH_MARGIN_S = 24 * 3600

# Rolling in-memory buffer served to the vitals card, in hours (configurable).
CONF_BUFFER_HOURS = "buffer_hours"
DEFAULT_BUFFER_HOURS = 3
MAX_BUFFER_HOURS = 48

WS_CMD_HISTORY = f"{DOMAIN}/history"
# Entity map for the bundled dashboard strategy: {key: entity_id} from the
# entity registry, so dashboards never need entity IDs typed in.
WS_CMD_ENTITIES = f"{DOMAIN}/entities"
# The card's text in one language (frontend/translations/<code>.json).
WS_CMD_CARD_STRINGS = f"{DOMAIN}/card_strings"
# The sleep report card: every known period (archived or only listed by
# Emfit), and one archived period's values.
WS_CMD_REPORT_PERIODS = f"{DOMAIN}/report_periods"
WS_CMD_REPORT_PERIOD = f"{DOMAIN}/report_period"

# Cloud sleep-report archive (cloud entries): after each successful save,
# delete captures older than this many days. 0 = keep forever (the default).
CONF_REPORT_RETENTION_DAYS = "report_retention_days"
DEFAULT_REPORT_RETENTION_DAYS = 0
MAX_REPORT_RETENTION_DAYS = 3650

# One-time import of past sleep periods (cloud entries). Offered, unticked
# (opt-in), at setup; later imports go through the emfit_qs.import_sleep_history action.
CONF_IMPORT_HISTORY = "import_history"
CONF_HISTORY_DAYS = "history_days"
DEFAULT_HISTORY_DAYS = 30
MAX_HISTORY_DAYS = 3650
# Fetch the latest sleep report on its own after each bed exit (cloud
# entries; on by default). Emfit usually processes a period within a few
# minutes of a bed exit and HRV can complete later, so fetch twice; a
# return to bed cancels both (Emfit merges a return within 20 min into the
# same period and processes it again at the next bed exit).
CONF_AUTO_REPORT = "auto_fetch_report"
DEFAULT_AUTO_REPORT = True
AUTO_REPORT_DELAYS_S = (10 * 60, 45 * 60)

# Etiquette toward Emfit's API: one request at a time, this many seconds
# apart plus up to HISTORY_JITTER_S of random jitter; back off on 429/5xx.
HISTORY_PAUSE_S = 5.0
HISTORY_JITTER_S = 2.0
HISTORY_BACKOFF_S = (60, 120, 240, 480, 960)

# An entry uses the cloud when it holds credentials, and local push when it
# holds a webhook id; either or both. Entries made before local push existed
# are cloud-only and need no migration.

# Local push: the controller's "REST API" setting POSTs every reading to one
# URL (20 s at the fastest interval, plus at once on in_bed / restless /
# fast-movement / intention-to-leave changes). We give it an HA webhook.
CONF_WEBHOOK_ID = "webhook_id"
CONF_SERIAL = "serial_number"
CONF_TOKEN = "token"
# Set once this mat has sent us a reading. Tells "lost its push target" from
# "never had one" when we ask the user about it.
CONF_PUSH_SEEN = "push_seen"


def push_target_issue_id(entry_id: str) -> str:
    """The repair issue that asks before we set a mat's push target."""
    return f"push_target_{entry_id}"


# No local reading for this long = local feed down (entities fall back to the
# cloud, or go unavailable without one). Same 75 s gate as our reference
# logger: one lost 20 s POST does not flap the entities.
CONF_STALE_S = "stale_seconds"
DEFAULT_STALE_S = 75
