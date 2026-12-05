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


# Offsets further than this many days from the race day (about ten years) are refused.
OFFSET_LIMIT = 3650


def _compute(settings) -> tuple[dict[str, dict[str, str]], list[str]]:
    """(computed dates, problems) for any input; never raises."""
    problems: list[str] = []
    cfg = settings.get("dates") if isinstance(settings, dict) else None
    cfg = cfg if isinstance(cfg, dict) else {}
    race_day = cfg.get("race_day", "")
    offsets = cfg.get("offsets", {})
    if not isinstance(offsets, dict):
        problems.append("dates.offsets is not an object of day counts")
        offsets = {}
    race = parse_date(race_day) if isinstance(race_day, str) else None
    if race is None:
        problems.append("dates.race_day is not set" if race_day in ("", None)
                        else f"dates.race_day {race_day!r} is not a date as YYYY-MM-DD")
        return {}, problems
    found = {"race": race}
    for name, offset in offsets.items():
        if isinstance(offset, bool) or not isinstance(offset, int):
            problems.append(f"dates.offsets.{name} is not a whole number of days")
        elif abs(offset) > OFFSET_LIMIT:
            problems.append(f"dates.offsets.{name}: {offset} days is more than {OFFSET_LIMIT} days "
                            "from the race day")
        else:
            try:
                found[name] = race + timedelta(days=offset)
            except OverflowError:
                problems.append(f"dates.offsets.{name}: the date falls outside the calendar")
    out = {}
    for name, d in found.items():
        day = datetime(d.year, d.month, d.day)
        out[name] = {"date": d.isoformat(), "display": format_date_display(day)}
    return out, problems


def computed_dates(settings: dict) -> dict[str, dict[str, str]]:
    """Every computed date of an event: name -> {"date": "YYYY-MM-DD", "display": "May 22nd"}.

    Uses settings["dates"]. Never raises: returns {} when the race day is missing or not
    a date, and skips offsets that are not whole numbers, are more than OFFSET_LIMIT days
    away, or fall outside the calendar. `date_problems` says what was skipped and why.
    """
    return _compute(settings)[0]


def date_problems(settings: dict) -> list[str]:
    """Why `computed_dates` left a date out, one sentence each; [] when nothing was."""
    return _compute(settings)[1]


def parse_date(value: str) -> _date | None:
    """A YYYY-MM-DD string as a date, or None."""
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError, OverflowError):
        return None
