"""Schedule: practice groups, the timetable sheet (schedule.csv), the days of the
Schedule page, booking grids and a preview of the page.

Groups, group size, days and the time zone label are settings of event.json; the UI
saves them through POST /api/settings like every other setting. The timetable is the
file schedule.csv, which this section shows, replaces and offers for download. The
logic is event_tools.schedule (moved unchanged from tools/); the preview is made by the
site builder's own context function and template, so it shows what a build writes.

The toolkit modules are imported inside the handlers: a copy of the manager without
the rest of the toolkit (tests/manager/test_sections.py) must still load this module.

Routes (under /api/sections/schedule/)
------
GET  teams          {"teams": [{id, name, affiliation}]} from teams.json, sorted by name.
POST groups/auto    {"size": n} -> {"group_size", "groups": {team id: label}}: the teams
                    split into groups of n (schedule.auto_assign_groups). Writes nothing.
GET  days/timeline  {"days": [{date, label}], "notes": [...]}: the enabled competition
                    days with their computed dates, from the saved event.json.
POST grid           {session, date, start, end, slot, count, switch, group} ->
                    {"rows": [...], "csv", "count"} (schedule.generate_slot_grid and
                    rows_to_csv). Writes nothing. 400 with the reason when it cannot.
GET  sheet          schedule.csv as load_schedule_csv reads it, with line numbers and
                    problems: {exists, mtime, columns, rows, problems, skipped}.
POST sheet          {"text": csv, "mtime": t} replaces schedule.csv atomically. t is the
                    mtime the UI showed (null when there was no file). 409 when the file
                    changed (or appeared) since; 422 {problems} when the text is not a
                    readable schedule sheet; nothing is written then.
GET  sheet/download schedule.csv as an attachment (the page fetches it with the token
                    header and saves it).
POST preview        {"overrides": {"groups", "days", "timezone_label"}} (optional,
                    unsaved values) -> {"html", "warnings"}: the content of the Schedule
                    page as the site builder renders it.
"""

from __future__ import annotations

import copy
import csv
import dataclasses
import io
import re
import tempfile
from datetime import datetime
from pathlib import Path

from ..api import ApiError, Response

ID = "schedule"
TITLE = "Schedule"
ORDER = 90
SCRIPT = "schedule.js"
HELP = ("Practice groups, the timetable in `schedule.csv` and the days of the Schedule page. "
        "Groups, days and the time zone label are saved in `event.json`; the timetable is "
        "the CSV file, kept in a spreadsheet and uploaded here.")

FORM = [
    ("Time zone", [{"key": "schedule.timezone_label"}]),
    ("Days", [{"key": "schedule.days", "item_label": "day"}]),
]
# Saved by this section's own groups table, not by the shared form.
SETTINGS = ["schedule.group_size", "schedule.groups"]

SHEET = "schedule.csv"
COLUMNS = ("Date", "Start", "End", "Session", "Group", "Team", "Notes")
MAX_SHEET_BYTES = 2 * 1024 * 1024
PREVIEW_TEMPLATE = "race_schedule.html"
PREVIEW_BLOCK = "content"

# Headings the old manager gave the competition days when it imported them.
DAY_LABELS = {
    "track_setup": "Track Setup",
    "team_training": "Team Training",
    "qualification": "Qualification / Time Trials",
    "race": "Race Day",
}

_HHMM = re.compile(r"^\d{2}:\d{2}$")
_WORDS = {"Close", "Tbd", "TBA"}


# ---------------------------------------------------------------------------
# Teams and groups
# ---------------------------------------------------------------------------

def _teams(event) -> list[dict]:
    out = []
    for t in event.teams:
        if isinstance(t, dict) and isinstance(t.get("id"), str) and t["id"].strip():
            out.append({"id": t["id"], "name": str(t.get("name") or t["id"]),
                        "affiliation": str(t.get("affiliation") or "")})
    return sorted(out, key=lambda t: t["name"].casefold())


def teams(req):
    return {"teams": _teams(req.event())}


def auto_groups(req):
    from ... import schedule as sched
    body = req.json()
    size = body.get("size") if isinstance(body, dict) else None
    if isinstance(size, bool) or not isinstance(size, int) or size < 1:
        raise ApiError(400, "teams per group must be a whole number of at least 1")
    ids = [t["id"] for t in _teams(req.event())]
    return {"group_size": size, "groups": sched.auto_assign_groups(ids, size)}


# ---------------------------------------------------------------------------
# Days from the timeline
# ---------------------------------------------------------------------------

def timeline_days(settings: dict) -> tuple[list[dict], list[str]]:
    """The enabled competition days with their computed dates, and notes about them."""
    from ...event import schema
    from ...event.dates import computed_dates
    dates = computed_dates(settings)
    comp = settings.get("competition_days") if isinstance(settings.get("competition_days"), dict) else {}
    days, notes = [], []
    for key, label, _text in schema.COMPETITION_DAYS:
        day = comp.get(key) if isinstance(comp.get(key), dict) else {}
        if day.get("enabled", True) is False:
            continue
        date = dates.get(key, {}).get("date", "")
        override = str(day.get("date_override") or "").strip()
        if not date:
            notes.append(f"{label}: no computed date (set a valid race day in Dates).")
        elif override:
            notes.append(f"{label}: the timeline shows the override “{override}”; "
                         f"the computed date {date} was used. Change it below if needed.")
        days.append({"date": date, "label": DAY_LABELS.get(key, label)})
    return days, notes


def days_from_timeline(req):
    days, notes = timeline_days(req.event().settings)
    return {"days": days, "notes": notes}


# ---------------------------------------------------------------------------
# Booking grid
# ---------------------------------------------------------------------------

def _int(value, name: str, *, minimum: int, optional: bool = False):
    if optional and (value is None or (isinstance(value, str) and not value.strip())):
        return None
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        raise ApiError(400, f"{name} must be a whole number") from None
    if n < minimum:
        raise ApiError(400, f"{name} must be at least {minimum}")
    return n


def _row_json(r) -> dict:
    return {"date": r.date, "start": r.start, "end": r.end, "session": r.session,
            "group": r.group, "team": r.team, "notes": r.notes}


def grid(req):
    from ... import schedule as sched
    body = req.json()
    if not isinstance(body, dict):
        raise ApiError(400, "send the grid's settings as an object")
    text = lambda k: str(body.get(k) or "").strip()  # noqa: E731
    session = text("session")
    if not session:
        raise ApiError(400, "give the session a name")
    slot = _int(body.get("slot"), "Slot minutes", minimum=1)
    switch = _int(body.get("switch") or 0, "Switch buffer", minimum=0)
    count = _int(body.get("count"), "Slot count", minimum=1, optional=True)
    try:
        rows = sched.generate_slot_grid(text("date"), text("start"), text("end"), slot, session,
                                        count=count, switch_minutes=switch, group=text("group"))
    except ValueError as e:
        raise ApiError(400, str(e)) from None
    if not rows:
        raise ApiError(400, "no slots fit: the first slot already ends after the end time")
    return {"rows": [_row_json(r) for r in rows], "csv": sched.rows_to_csv(rows), "count": len(rows)}


# ---------------------------------------------------------------------------
# The schedule sheet
# ---------------------------------------------------------------------------

def _problem(level: str, message: str, line: int | None = None, column: str = "") -> dict:
    return {"level": level, "line": line, "column": column, "message": message}


def _date_readable(value: str) -> bool:
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"):   # what schedule._day_heading reads
        try:
            datetime.strptime(value, fmt)
            return True
        except ValueError:
            continue
    return False


def analyse_sheet(data: bytes, team_names: dict[str, str]) -> dict:
    """Read schedule.csv's bytes as the site does and point out what is wrong.

    Returns {"columns", "rows", "problems", "skipped", "readable"}. rows are what
    schedule.load_schedule_csv returns, with the line each starts on, its kind ("slot",
    "block" or "all day") and the team's name. readable is False when the site could
    not use the file at all (then rows is empty and a problem says why).
    """
    from ... import schedule as sched
    out = {"columns": [], "rows": [], "problems": [], "skipped": 0, "readable": False}
    problems = out["problems"]
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        problems.append(_problem("error", f"not UTF-8 text (byte {e.start}); export the sheet as CSV (UTF-8)"))
        return out
    if not text.strip():
        problems.append(_problem("error", "the file is empty; it needs at least the header line "
                                 + ",".join(COLUMNS)))
        return out
    if "\x00" in text:
        problems.append(_problem("error", "not a readable CSV file: it holds NUL bytes (is it an .xlsx "
                                 "or another binary file? export the sheet as CSV)"))
        return out
    if "�" in text:
        problems.append(_problem("error", "not UTF-8 text (it holds characters that could not be read); "
                                 "export the sheet as CSV (UTF-8)"))
        return out

    # Line numbers, and the rows load_schedule_csv keeps (same rule: a row with no
    # session, team, start, end or notes is a spacer and is skipped).
    reader = csv.reader(io.StringIO(text, newline=""))
    lines: list[int] = []
    raw_rows: list[dict] = []
    try:
        header = next(reader, [])
        header_line_end = reader.line_num
        names = [h.strip() for h in header]
        out["columns"] = names
        missing = [c for c in COLUMNS if c not in names]
        if missing:
            problems.append(_problem("error", "the header line lacks the column" + ("s " if len(missing) > 1 else " ")
                                     + ", ".join(missing) + " (expected: " + ",".join(COLUMNS) + ")", 1))
        extra = [n for n in names if n and n not in COLUMNS]
        if extra:
            problems.append(_problem("warning", "column" + ("s " if len(extra) > 1 else " ") + ", ".join(extra)
                                     + (" are" if len(extra) > 1 else " is") + " not used", 1))
        lowered = {n.lower(): i for i, n in enumerate(names)}
        prev_end = header_line_end
        for cells in reader:
            start_line = prev_end + 1
            prev_end = reader.line_num

            def get(col: str) -> str:
                i = lowered.get(col.lower())
                return cells[i].strip() if i is not None and i < len(cells) else ""

            start, end = sched.normalize_time(get("Start")), sched.normalize_time(get("End"))
            if not any((get("Session"), get("Team"), start, end, get("Notes"))):
                out["skipped"] += 1
                continue
            lines.append(start_line)
            raw_rows.append({"Date": get("Date"), "Start": get("Start"), "End": get("End")})
    except csv.Error as e:
        problems.append(_problem("error", f"not a readable CSV file ({e})", reader.line_num or None))
        return out
    if missing:
        return out

    with tempfile.TemporaryDirectory(prefix="schedule-") as tmp:
        path = Path(tmp) / SHEET
        path.write_bytes(data)
        try:
            rows = sched.load_schedule_csv(path)
        except (csv.Error, UnicodeDecodeError, ValueError) as e:
            problems.append(_problem("error", f"the sheet cannot be read ({e})"))
            return out
    out["readable"] = True
    if len(rows) != len(lines):        # cannot happen while the rule above matches
        lines = [None] * len(rows)
        raw_rows = [{}] * len(rows)

    bad_times: list[tuple[int | None, str, str]] = []
    for row, line, raw in zip(rows, lines, raw_rows):
        kind = "slot" if row.is_slot else ("all day" if row.is_all_day else "block")
        out["rows"].append(dict(_row_json(row), line=line, kind=kind,
                                team_name=team_names.get(row.team, "") if row.team else ""))
        if not row.date:
            problems.append(_problem("error", "no date, and no row above gives one: the row is not "
                                     "shown on the page", line, "Date"))
        elif raw.get("Date") and not _date_readable(row.date):
            problems.append(_problem("warning", f"the date “{row.date}” is not YYYY-MM-DD; "
                                     "its day heading shows it as written", line, "Date"))
        for col, value in (("Start", row.start), ("End", row.end)):
            if value and not _HHMM.match(value) and value not in _WORDS:
                bad_times.append((line, col, value))
        a, b = sched.parse_minutes(row.start), sched.parse_minutes(row.end)
        if _HHMM.match(row.start) and _HHMM.match(row.end) and a is not None and b is not None and b < a:
            problems.append(_problem("warning", f"ends ({row.end}) before it starts ({row.start})", line, "End"))
    if bad_times:
        first = bad_times[0]
        problems.append(_problem(
            "warning",
            f"{len(bad_times)} time{'s are' if len(bad_times) > 1 else ' is'} not a 24-hour time "
            f"(HH:MM, e.g. 09:40) and {'are' if len(bad_times) > 1 else 'is'} shown as written; "
            f"the first: “{first[2]}” ({first[1]})", first[0], first[1]))
        for line, col, value in bad_times:
            problems.append(_problem("note", f"“{value}” is not HH:MM", line, col))
    return out


def _sheet_state(req) -> dict:
    names = req.event().team_names()
    if not req.files.exists(SHEET):
        return {"exists": False, "mtime": None, "size": 0, "columns": [], "rows": [],
                "problems": [], "skipped": 0, "readable": False}
    mtime = req.files.mtime(SHEET)
    data = req.files.read_bytes(SHEET)
    info = analyse_sheet(data, names)
    return dict(info, exists=True, mtime=mtime, size=len(data))


def sheet(req):
    return _sheet_state(req)


def replace_sheet(req):
    body = req.json()
    if not isinstance(body, dict) or not isinstance(body.get("text"), str):
        raise ApiError(400, 'send {"text": "<the CSV>", "mtime": <the time shown, or null>}')
    shown = body.get("mtime")
    if shown is not None and (isinstance(shown, bool) or not isinstance(shown, (int, float))):
        raise ApiError(400, "mtime must be a number or null")
    data = body["text"].encode("utf-8")
    if len(data) > MAX_SHEET_BYTES:
        raise ApiError(413, f"the file is larger than {MAX_SHEET_BYTES // 1048576} MB; is it the schedule sheet?")
    info = analyse_sheet(data, req.event().team_names())
    if not info["readable"]:
        raise ApiError(422, "not saved: the file is not a schedule sheet the site can read",
                       problems=info["problems"])
    current = req.files.mtime(SHEET)
    if shown is None and current is not None:
        raise ApiError(409, f"{SHEET} appeared on disk since it was shown; it was not overwritten",
                       file=SHEET)
    req.files.write_bytes(SHEET, data, expected_mtime=shown)
    return _sheet_state(req)


def download_sheet(req):
    if not req.files.exists(SHEET):
        raise ApiError(404, f"there is no {SHEET} yet")
    return Response(200, req.files.read_bytes(SHEET), "text/csv; charset=utf-8",
                    {"Content-Disposition": f'attachment; filename="{SHEET}"'})


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------

def preview_html(event, warnings: list[str]) -> str:
    """The Schedule page's content, rendered by the site builder's context function and
    template exactly as `event-tools build` renders it inside race_schedule.html.

    The whole page is rendered first (as the builder does), which also defines the
    template's own macros in the render context; then the content block is rendered in
    that same context, so it comes out exactly as it sits in the page.
    """
    from ...site import build as site_build
    from ...site import context as site_context
    env = site_build.environment()
    template = env.get_template(PREVIEW_TEMPLATE)
    ctx = site_context.build_context(event, warnings)
    page = next((p for p in ctx["pages"] if p.get("file") == PREVIEW_TEMPLATE), {})
    render_ctx = template.new_context(dict(ctx, page=page))
    full = "".join(template.root_render_func(render_ctx))
    block = template.blocks.get(PREVIEW_BLOCK)
    if block is None:   # the template changed shape: show the whole page's text
        return full
    return "".join(block(render_ctx))


def preview(req):
    body = req.json()
    overrides = body.get("overrides") if isinstance(body, dict) else None
    event = req.event()
    if isinstance(overrides, dict) and overrides:
        settings = copy.deepcopy(event.settings)
        sch = settings.setdefault("schedule", {})
        if isinstance(overrides.get("groups"), dict):
            sch["groups"] = {str(k): str(v) for k, v in overrides["groups"].items() if str(v).strip()}
        if isinstance(overrides.get("days"), list):
            sch["days"] = [d for d in overrides["days"] if isinstance(d, dict)]
        if isinstance(overrides.get("timezone_label"), str):
            sch["timezone_label"] = overrides["timezone_label"]
        event = dataclasses.replace(event, settings=settings)
    warnings: list[str] = []
    html = preview_html(event, warnings)
    schedule_warnings = [w for w in warnings if w.startswith(("schedule", SHEET))]
    return {"html": html, "warnings": schedule_warnings}


ROUTES = [
    ("GET", "teams", teams),
    ("POST", "groups/auto", auto_groups),
    ("GET", "days/timeline", days_from_timeline),
    ("POST", "grid", grid),
    ("GET", "sheet", sheet),
    ("POST", "sheet", replace_sheet),
    ("GET", "sheet/download", download_sheet),
    ("POST", "preview", preview),
]
