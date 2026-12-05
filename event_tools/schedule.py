#!/usr/bin/env python3
"""
Competition schedule logic for the Roboracer Event Manager.

Pure data logic (no GUI) so it can be unit-tested. The organizer authors a
fine-grained, group-based timetable in a simple Google Sheet (exported to CSV)
and this module parses it and renders it to markdown for the Schedule page.

Sheet schema (flat, one row per entry):

    Date,Start,End,Session,Group,Team,Notes

- A row with ``Team`` filled is a *bookable slot* (regulated practice, and
  time-trial heats) and renders inside a per-session booking table.
- A row without ``Team`` is a *shared block* (group/open practice, lunch,
  head-to-head, awards, ...) and renders in the day's timetable.
- ``Group`` labels shared group practice; regulated practice is ungrouped.
- Blank ``Date`` inherits the day above; blank ``Start``/``End`` = "All day";
  ``End`` may be the literal ``Close``. Times are 24h (``9:40`` -> ``09:40``).
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date as _date
from datetime import datetime
from pathlib import Path

COLUMNS = ["Date", "Start", "End", "Session", "Group", "Team", "Notes"]


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------

def parse_minutes(value: str) -> int | None:
    """Parse ``HH:MM`` / ``H:MM`` into minutes since midnight, else None."""
    if not value:
        return None
    v = value.strip()
    if ":" not in v:
        return None
    try:
        h, m = v.split(":", 1)
        return int(h) * 60 + int(m)
    except ValueError:
        return None


def format_minutes(total: int) -> str:
    """Format minutes since midnight as zero-padded ``HH:MM`` (24h)."""
    total %= 24 * 60
    return f"{total // 60:02d}:{total % 60:02d}"


def normalize_time(value: str) -> str:
    """Normalize a time cell: zero-pad 24h times, pass ``Close`` and blanks."""
    if value is None:
        return ""
    v = str(value).strip()
    if not v:
        return ""
    if v.lower() in {"close", "tbd", "tba"}:
        return v.capitalize() if v.lower() != "tba" else "TBA"
    mins = parse_minutes(v)
    return format_minutes(mins) if mins is not None else v


# ---------------------------------------------------------------------------
# Dates: read as written, never guessed
# ---------------------------------------------------------------------------

_ISO_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_SLASH_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def _date_or_none(year: int, month: int, day: int) -> _date | None:
    try:
        return _date(year, month, day)
    except ValueError:
        return None


def _slash_readings(value: str) -> tuple[_date | None, _date | None] | None:
    """(day-first reading, month-first reading) of A/B/YYYY, or None for another form."""
    m = _SLASH_DATE.match(value)
    if not m:
        return None
    a, b, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return _date_or_none(year, b, a), _date_or_none(year, a, b)


def parse_date(value) -> _date | None:
    """A date of the schedule sheet as a date, or None. Day and month are never guessed.

    ``YYYY-MM-DD`` is read as written. ``A/B/YYYY`` (four-digit year) is read only when it
    has one reading: a part above 12 can only be the day (``13/10/2026`` and ``10/13/2026``
    are both 13 October), and ``10/10/2026`` reads the same either way. ``05/10/2026``
    could be 5 October or 10 May, so it is not read; nor is any other form.
    """
    v = str(value or "").strip()
    m = _ISO_DATE.match(v)
    if m:
        return _date_or_none(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    readings = _slash_readings(v)
    if readings is None:
        return None
    day_first, month_first = readings
    if day_first and month_first:
        return day_first if day_first == month_first else None
    return day_first or month_first


def _day_heading(date_str: str) -> str:
    """Turn a date into 'Weekday, Month D'; a date that cannot be read without guessing
    (see parse_date) is returned as written."""
    d = parse_date(date_str)
    return f"{d.strftime('%A, %B')} {d.day}" if d else date_str


_WEEKDAY = re.compile(r"^(mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\.?,?\s+", re.I)
_ORDINAL = re.compile(r"(\d+)(st|nd|rd|th)\b", re.I)


def parse_override(text, year: int | None) -> _date | None:
    """A timeline date override (free text such as "October 1st") as a date, or None.

    Reads what parse_date reads, and a month name with a day ("October 1st", "Oct 1",
    "1 October 2026", "Thursday, October 1st"); a missing year is `year`.
    """
    t = str(text or "").strip()
    d = parse_date(t)
    if d or not t:
        return d
    t = _ORDINAL.sub(r"\1", _WEEKDAY.sub("", t)).replace(",", " ")
    t = re.sub(r"\bsept\b", "sep", re.sub(r"\s+", " ", t).strip(), flags=re.I)
    for fmt in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    if year:
        for fmt in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(f"{t} {year}", fmt).date()
            except ValueError:
                pass
    return None


# Headings the old manager gave the competition days when it imported them.
DAY_LABELS = {
    "track_setup": "Track Setup",
    "team_training": "Team Training",
    "qualification": "Qualification / Time Trials",
    "race": "Race Day",
}


def event_days(settings: dict) -> tuple[list[dict], list[str]]:
    """The enabled competition days of the timeline as schedule days, and notes on them.

    Returns ([{"date": "YYYY-MM-DD" or "", "label"}], [note, ...]). A day's date override
    is used when it reads as a date (parse_override); otherwise the computed date is used
    and a note says so.
    """
    from .event import schema
    from .event.dates import computed_dates
    settings = settings if isinstance(settings, dict) else {}
    dates = computed_dates(settings)
    race = parse_date(dates.get("race", {}).get("date", ""))
    ev = settings.get("event") if isinstance(settings.get("event"), dict) else {}
    year = race.year if race else (int(ev["year"]) if str(ev.get("year", "")).isdigit() else None)
    comp = settings.get("competition_days") if isinstance(settings.get("competition_days"), dict) else {}
    days, notes = [], []
    for key, label, _text in schema.COMPETITION_DAYS:
        day = comp.get(key) if isinstance(comp.get(key), dict) else {}
        if day.get("enabled", True) is False:
            continue
        computed = dates.get(key, {}).get("date", "")
        override = str(day.get("date_override") or "").strip()
        read = parse_override(override, year) if override else None
        date = read.isoformat() if read else computed
        if override and not read:
            notes.append(f"{label}: the timeline shows the override \u201c{override}\u201d, which is not a "
                         "date that can be read without guessing; "
                         + (f"the computed date {computed} was used." if computed else "no date was set.")
                         + " Change it below if needed.")
        elif not date:
            notes.append(f"{label}: no computed date (set a valid race day in Dates).")
        days.append({"date": date, "label": DAY_LABELS.get(key, label)})
    return days, notes


def _long(d: _date) -> str:
    return f"{d.day} {d.strftime('%B')}"


def date_problems(rows: list["ScheduleRow"], settings: dict | None = None) -> list[dict]:
    """Problems with the dates of schedule rows, as load_schedule_csv returns them.

    The one check of schedule dates, for the Event Manager, `event-tools check` and the
    site builder. Each problem is {"index": the first row it concerns, "level": "error" or
    "warning", "kind", "date": the date as written, "message"}; a date is reported once,
    at the first row that has it. Kinds:

    - "missing" (error): the row has no date and no row above gives one; the page leaves
      it out.
    - "ambiguous" (error): A/B/YYYY with two readings (05/10/2026); the page shows it as
      written; write it as YYYY-MM-DD.
    - "unreadable" (error): any other text that is not a date (28 Sept, 2026-02-30).
    - "not_event_day" (warning, only with `settings`, event.json's settings): a readable
      date that is neither an enabled competition day of the timeline (event_days) nor one
      of schedule.days.
    """
    problems: list[dict] = []
    event_dates: set[_date] = set()
    if settings is not None:
        days, _notes = event_days(settings)
        sch = settings.get("schedule") if isinstance(settings.get("schedule"), dict) else {}
        listed = sch.get("days") if isinstance(sch.get("days"), list) else []
        for d in days + [x for x in listed if isinstance(x, dict)]:
            read = parse_date(d.get("date", ""))
            if read:
                event_dates.add(read)
    seen: set[str] = set()
    for i, row in enumerate(rows):
        value = (row.date or "").strip()
        if not value:
            problems.append({"index": i, "level": "error", "kind": "missing", "date": "",
                             "message": "no date, and no row above gives one: the row is not "
                                        "shown on the page"})
            continue
        if value in seen:
            continue
        seen.add(value)
        read = parse_date(value)
        readings = _slash_readings(value)
        if read is None and readings and all(readings):
            day_first, month_first = readings
            problems.append({"index": i, "level": "error", "kind": "ambiguous", "date": value,
                             "message": f"\u201c{value}\u201d could be {_long(day_first)} or "
                                        f"{_long(month_first)}, so it is shown as written; write it as "
                                        f"{day_first.isoformat()} (or {month_first.isoformat()})"})
        elif read is None:
            problems.append({"index": i, "level": "error", "kind": "unreadable", "date": value,
                             "message": f"\u201c{value}\u201d is not a date the page can read, so its "
                                        "heading shows it as written; write dates as YYYY-MM-DD, "
                                        "e.g. 2026-10-05"})
        elif event_dates and read not in event_dates:
            listed_days = ", ".join(d.isoformat() for d in sorted(event_dates))
            problems.append({"index": i, "level": "warning", "kind": "not_event_day", "date": value,
                             "message": f"{read.isoformat()} is not one of the event's days "
                                        f"({listed_days})"})
    return problems


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class ScheduleRow:
    date: str = ""
    start: str = ""
    end: str = ""
    session: str = ""
    group: str = ""
    team: str = ""
    notes: str = ""

    @property
    def is_all_day(self) -> bool:
        return not self.start and not self.end

    @property
    def is_slot(self) -> bool:
        return bool(self.team.strip())

    @property
    def time_range(self) -> str:
        if self.is_all_day:
            return "All day"
        if self.start and self.end:
            return f"{self.start} - {self.end}"
        return self.start or self.end


# ---------------------------------------------------------------------------
# CSV loading / writing
# ---------------------------------------------------------------------------

def _row_get(row: dict, key: str) -> str:
    """Case-insensitive column lookup that tolerates surrounding whitespace."""
    for k, v in row.items():
        if k and k.strip().lower() == key.lower():
            return (v or "").strip()
    return ""


def load_schedule_csv(path: str | Path) -> list[ScheduleRow]:
    """Parse a schedule CSV into rows, forward-filling the date column."""
    rows: list[ScheduleRow] = []
    last_date = ""
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for raw in reader:
            date = _row_get(raw, "Date") or last_date
            start = normalize_time(_row_get(raw, "Start"))
            end = normalize_time(_row_get(raw, "End"))
            session = _row_get(raw, "Session")
            group = _row_get(raw, "Group")
            team = _row_get(raw, "Team")
            notes = _row_get(raw, "Notes")
            # Skip fully-empty spacer rows.
            if not any((session, team, start, end, notes)):
                continue
            if date:
                last_date = date
            rows.append(ScheduleRow(date, start, end, session, group, team, notes))
    return rows


def rows_to_csv(rows: list[ScheduleRow]) -> str:
    """Serialize rows back to CSV text with the canonical header."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(COLUMNS)
    for r in rows:
        writer.writerow([r.date, r.start, r.end, r.session, r.group, r.team, r.notes])
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Group assignment
# ---------------------------------------------------------------------------

def auto_assign_groups(team_keys: list[str], size: int) -> dict[str, str]:
    """Partition team keys into groups of ``size`` (Group '1', '2', ...)."""
    size = max(1, int(size))
    return {key: str(i // size + 1) for i, key in enumerate(team_keys)}


def _group_sort_key(label: str):
    label = (label or "").strip()
    return (0, int(label)) if label.isdigit() else (1, label.lower())


# ---------------------------------------------------------------------------
# Slot grid generation (regulated practice / time-trial heats)
# ---------------------------------------------------------------------------

def generate_slot_grid(
    date: str,
    start: str,
    end: str,
    slot_minutes: int,
    session: str,
    count: int | None = None,
    switch_minutes: int = 0,
    group: str = "",
) -> list[ScheduleRow]:
    """Produce empty-``Team`` slot rows for a bookable session.

    Steps ``slot_minutes + switch_minutes`` from ``start``; stops at ``end``
    (if given) and/or after ``count`` slots (if given). At least one bound is
    required.
    """
    begin = parse_minutes(normalize_time(start))
    if begin is None:
        raise ValueError("A valid start time is required")
    end_min = parse_minutes(normalize_time(end))
    if end_min is None and count is None:
        raise ValueError("Provide an end time and/or a slot count")

    slot_minutes = max(1, int(slot_minutes))
    step = slot_minutes + max(0, int(switch_minutes))
    rows: list[ScheduleRow] = []
    t = begin
    made = 0
    while True:
        if count is not None and made >= count:
            break
        slot_end = t + slot_minutes
        if end_min is not None and slot_end > end_min:
            break
        rows.append(ScheduleRow(
            date=date, start=format_minutes(t), end=format_minutes(slot_end),
            session=session, group=group, team="", notes="",
        ))
        made += 1
        t += step
    return rows


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def render_groups_markdown(groups: dict[str, str], team_display: dict[str, str]) -> str:
    """Render practice-group rosters.

    ``groups`` maps team_key -> group label; ``team_display`` maps team_key ->
    display name. Returns an empty string if no groups are assigned.
    """
    by_group: dict[str, list[str]] = {}
    for key, label in groups.items():
        if not label:
            continue
        name = team_display.get(key, key)
        by_group.setdefault(label, []).append(name)
    if not by_group:
        return ""

    lines = ["## Practice Groups", ""]
    lines.append(
        "*Groups apply to shared open-practice blocks. Regulated practice is open "
        "booking (any team, first-come, first-served).*"
    )
    lines.append("")
    for label in sorted(by_group, key=_group_sort_key):
        members = ", ".join(sorted(by_group[label], key=str.lower))
        lines.append(f"- **Group {label}** — {members}")
    return "\n".join(lines)


def _md_table(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join([":---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(c or "" for c in r) + " |")
    return "\n".join(out)


def _ordered_dates(rows: list[ScheduleRow]) -> list[str]:
    seen: list[str] = []
    for r in rows:
        if r.date not in seen:
            seen.append(r.date)
    return seen


def render_schedule_markdown(
    rows: list[ScheduleRow], tz_label: str = "ET", days: list | None = None
) -> str:
    """Render the full day-by-day schedule (timetable + booking tables).

    ``days`` is an optional ordered day skeleton (list of ``{"date","label"}``
    dicts or ``(date, label)`` tuples) imported from the event timeline. Those
    days set the order and headings (e.g. "Race Day - Tuesday, June 23") and are
    shown even with no session rows yet; any extra dates found in ``rows`` are
    appended after them.
    """
    # Build the ordered day list: timeline days first (merging labels that share a
    # date, e.g. Time Trials + Race on the same day), then any extra CSV dates.
    date_order: list[str] = []
    labels_by_date: dict[str, list[str]] = {}
    for d in days or []:
        date = d.get("date") if isinstance(d, dict) else d[0]
        label = (d.get("label") if isinstance(d, dict) else (d[1] if len(d) > 1 else "")) or ""
        if not date:
            continue
        if date not in labels_by_date:
            labels_by_date[date] = []
            date_order.append(date)
        if label and label not in labels_by_date[date]:
            labels_by_date[date].append(label)
    for date in _ordered_dates(rows):
        if date and date not in labels_by_date:
            labels_by_date[date] = []
            date_order.append(date)

    order = [(date, " & ".join(labels_by_date[date])) for date in date_order]
    if not order:
        return ""
    time_col = f"Time ({tz_label})"
    parts: list[str] = []

    for date, label in order:
        day_rows = [r for r in rows if r.date == date]
        blocks = [r for r in day_rows if not r.is_slot and not r.is_all_day]
        slots = [r for r in day_rows if r.is_slot]
        all_day = [r for r in day_rows if r.is_all_day and not r.is_slot]

        heading = _day_heading(date)
        if label:
            heading = f"{label} - {heading}"
        parts.append(f"### {heading}")

        if blocks:
            show_group = any(r.group for r in blocks)
            headers = [time_col] + (["Group"] if show_group else []) + ["Activity", "Notes"]
            table_rows = []
            for r in blocks:
                cells = [r.time_range]
                if show_group:
                    cells.append(r.group)
                cells += [r.session, r.notes]
                table_rows.append(cells)
            parts.append(_md_table(headers, table_rows))

        # Booking sub-tables, grouped by (session, group) in first-seen order.
        seen_keys: list[tuple[str, str]] = []
        for r in slots:
            k = (r.session, r.group)
            if k not in seen_keys:
                seen_keys.append(k)
        for session, group in seen_keys:
            group_slots = [r for r in slots if r.session == session and r.group == group]
            heading = f"**{session}"
            if group:
                heading += f" — Group {group}"
            heading += " booking**"
            parts.append(heading)
            table_rows = [
                [str(i), r.time_range, r.team] for i, r in enumerate(group_slots, 1)
            ]
            parts.append(_md_table(["Slot", time_col, "Team"], table_rows))

        for r in all_day:
            text = r.notes or r.session
            parts.append(f"*All day:* {text}")

    return "\n\n".join(parts)
