"""Race day + offsets -> dates and their display strings.

`calculate_dates` and `format_date_display` behave exactly as in the old
`tools/event_manager.py`. `computed_dates` is the convenience the site builder and the
Event Manager use: it never raises, and gives each date both ways.
"""

from __future__ import annotations

from datetime import date as _date
from datetime import datetime, timedelta


def calculate_dates(race_day: str, offsets: dict) -> dict:
    """Calculate all event dates based on race day and offsets.

    Returns name -> datetime, with "race" for the race day itself. Raises ValueError
    when race_day is not a YYYY-MM-DD date.
    """
    race_date = datetime.strptime(race_day, "%Y-%m-%d")
    dates = {"race": race_date}

    for event_name, offset in offsets.items():
        dates[event_name] = race_date + timedelta(days=offset)

    return dates


def format_date_display(date, include_ordinal: bool = True) -> str:
    """Format date for display (e.g., 'May 22nd')."""
    day = date.day
    if include_ordinal:
        if 10 <= day % 100 <= 20:
            suffix = "th"
        else:
            suffix = {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
        return f"{date.strftime('%B')} {day}{suffix}"
    return f"{date.strftime('%B')} {day}"


def computed_dates(settings: dict) -> dict[str, dict[str, str]]:
    """Every computed date of an event: name -> {"date": "YYYY-MM-DD", "display": "May 22nd"}.

    Uses settings["dates"]. Returns {} when the race day is missing or not a date,
    and skips offsets that are not whole numbers.
    """
    cfg = settings.get("dates", {}) if isinstance(settings, dict) else {}
    race_day = cfg.get("race_day", "") if isinstance(cfg, dict) else ""
    offsets = cfg.get("offsets", {}) if isinstance(cfg, dict) else {}
    if not isinstance(offsets, dict):
        offsets = {}
    offsets = {k: v for k, v in offsets.items() if isinstance(v, int) and not isinstance(v, bool)}
    try:
        dates = calculate_dates(race_day, offsets)
    except (TypeError, ValueError):
        return {}
    return {
        name: {"date": d.strftime("%Y-%m-%d"), "display": format_date_display(d)}
        for name, d in dates.items()
    }


def parse_date(value: str) -> _date | None:
    """A YYYY-MM-DD string as a date, or None."""
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None
