"""Constants for the Chore Time integration."""

from datetime import timedelta

DOMAIN = "chore_time"

STORAGE_VERSION = 1
STORAGE_KEY = DOMAIN
STORAGE_KEY_HISTORY = f"{DOMAIN}.history"

# How far back and ahead chore-time occurrences are computed or fetched.
LOOKBACK = timedelta(days=28)
HORIZON = timedelta(days=56)
# The look-ahead stretches to cover the furthest chore, up to this limit.
MAX_HORIZON = timedelta(days=730)
# How far past a chore's target date its chore time is looked for.
TARGET_MARGIN = timedelta(days=14)

CALENDAR_REFRESH = timedelta(hours=3)
CALENDAR_RETRY = timedelta(minutes=5)
# A calendar that stays unreadable this long no longer holds chores back:
# they come due on their target date instead.
CALENDAR_GRACE = timedelta(hours=1)

# Completed one-off chores are kept this long so they can be undone.
ONCE_RETENTION = timedelta(days=7)
HISTORY_LIMIT = 100

DEFAULT_EARLY_TOLERANCE_DAYS = 3
DEFAULT_LEAD_DAYS = 0

EVENT_CHORE_DUE = f"{DOMAIN}_chore_due"
EVENT_CHORE_COMPLETED = f"{DOMAIN}_chore_completed"
EVENT_CHORE_OVERDUE = f"{DOMAIN}_chore_overdue"

SIGNAL_LIST_ADDED = f"{DOMAIN}_list_added"
