"""Dates: the race day and the offsets every other date is computed from."""

from ...event.schema import OFFSET_NAMES

ID = "dates"
TITLE = "Dates"
ORDER = 20
SCRIPT = "dates.js"
HELP = ("Every date of the timeline is the race day plus an offset in days. The table "
        "shows the computed dates as you type; Save writes them.")

FORM = [
    ("Race day", ["dates.race_day"]),
    {"title": "Offsets", "help": "Days relative to the race day; negative numbers are before it.",
     "fields": [{"key": f"dates.offsets.{name}", "help": ""} for name in OFFSET_NAMES]},
]
