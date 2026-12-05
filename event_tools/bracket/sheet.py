"""Results sheet: generate the .xlsx, read the published sheet, freeze its results.

Sheet layout (the `Results` sheet; the viewer reads the same layout as CSV):

    Race | Shown as | Heat | 1st | 2nd | ... | <Nth> | bracket:<code>
    A    | Race 1, Winners round 1 | 1 | (team) | (team) | ...

One row per heat, every race in running order. `Race` is the race's stable id, `Shown as`
is for people only. N is the largest number of cars in a race; place cells a race does not
use hold a dash and are ignored on reading. The extra header cell carries the structure
code (see structure.py): a sheet whose code differs from the bracket's is ignored. Every
text cell is written as text, whatever it starts with.

The names are bound when the sheet is written: `write_sheet` records the name-to-id mapping
of its dropdown in bracket.json as `results_source.sheet_names`, with the structure code it
belongs to as `results_source.sheet_code`, and reading maps a cell through that mapping
first and through the current team names second, so renaming a team afterwards keeps its
rows counting. A new sheet for the same code keeps the stored names and adds the current
ones (an uploaded sheet may still offer an old name); a new code starts afresh.

Reading (here for `freeze`, and in view.js for the live page): the header row is the first
row with "Race", "Heat" and "1st" cells; columns are found by header name, unknown columns
and blank rows are ignored. A missing place column the bracket needs, or filled-in rows of
which none counts, make the whole read fail. A row whose places are all empty is a heat not
run yet. Any other row counts only when its race exists, its heat is one of the race's
heats, each place the race uses holds a team name of this bracket and the names are
distinct; of several such rows for one heat, the last counts. The viewer also requires the
teams to be cars of that race as the engine resolves them, which Python cannot check: the
page leaves out a heat that fails and lists it in its `?check` view.
"""

from __future__ import annotations

import csv
import io
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ..event.load import EventError, load_event, refuse_inside_toolkit, save_bracket
from .structure import (Race, bracket_races, race_numbers, running_order, stage,
                        structure_code)

SHEET_NAME = "Results"
TEAMS_SHEET = "Teams"
DEFAULT_FILE = "results_sheet.xlsx"
UNUSED = "—"
FETCH_TIMEOUT = 30
MAX_SHEET_BYTES = 2 * 1024 * 1024          # a results sheet is a few kilobytes
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")

FREEZE_NOTE = (
    "freeze cannot check that the teams of a row are the cars of that race (that depends on "
    "the results before it). The bracket page does: it leaves out any heat that fails, on its "
    "own, and lists it in its check view. Open the Results page or bracket.html with ?check at "
    "the end of the address to see it.")


def ordinal(n: int) -> str:
    """1 -> "1st", 2 -> "2nd", 11 -> "11th", 22 -> "22nd"."""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _loose(name) -> str:
    return re.sub(r"\s+", " ", str(name or "").strip()).lower()


def bracket_teams(event) -> list[dict]:
    """The bracket's teams in seed order: id and name (the id when teams.json lacks it)."""
    names = event.team_names()
    seeds = event.bracket.get("seeds") if isinstance(event.bracket.get("seeds"), list) else []
    out, seen = [], set()
    for tid in seeds:
        tid = str(tid)
        if tid in seen:
            continue
        seen.add(tid)
        out.append({"id": tid, "name": names.get(tid) or tid})
    return out


def sheet_names_for(teams: list[dict]) -> dict[str, str]:
    """{name as written in the sheet: team id}. Refuses two teams whose names would be read
    as the same (equal apart from case and spaces)."""
    out: dict[str, str] = {}
    seen: dict[str, dict] = {}
    for t in teams:
        key = _loose(t["name"])
        if key in seen:
            raise ValueError(f"teams {seen[key]['id']!r} and {t['id']!r} are both named "
                             f"{t['name']!r}; give them different names before making the sheet")
        seen[key] = t
        out[t["name"]] = t["id"]
    return out


def merged_sheet_names(bracket: dict, teams: list[dict], code: str) -> dict[str, str]:
    """The name -> id mapping to store with a new sheet.

    While the structure code is the one the stored mapping was made for
    (`results_source.sheet_code`), every stored entry is kept (a sheet already uploaded may
    still offer an old name) and the current names are added; a name that would then stand
    for two teams is refused, naming both. A new code starts from the current names alone.
    """
    current = sheet_names_for(teams)
    source = bracket.get("results_source") if isinstance(bracket.get("results_source"), dict) else {}
    stored = source.get("sheet_names") if isinstance(source.get("sheet_names"), dict) else {}
    if source.get("sheet_code") != code:
        stored = {}
    ids = {t["id"] for t in teams}
    name_of = {t["id"]: t["name"] for t in teams}
    merged: dict[str, str] = {}
    by_loose: dict[str, tuple[str, str]] = {}
    for name, tid in stored.items():
        if isinstance(name, str) and name.strip() and isinstance(tid, str) and tid in ids:
            by_loose.setdefault(_loose(name), (name, tid))
            merged[name] = tid
    for name, tid in current.items():
        old = by_loose.get(_loose(name))
        if old and old[1] != tid:
            raise ValueError(
                f"the sheet name {old[0]!r} stands for team {old[1]!r} (now named "
                f"{name_of[old[1]]!r}) in the sheet already made for this bracket, and team "
                f"{tid!r} is now named {name!r}; the two would be confused. Give team {tid!r} "
                "another name, or rename them back")
        by_loose.setdefault(_loose(name), (name, tid))
        merged[name] = tid
    return merged


def _load(event_dir):
    event = load_event(event_dir)
    if event.bracket is None:
        raise EventError(f"{event.dir} has no bracket.json")
    return event


def sheet_code(bracket: dict) -> str:
    seeds = bracket.get("seeds") if isinstance(bracket.get("seeds"), list) else []
    return structure_code(bracket.get("structure") or "", [str(s) for s in seeds])


# ---------------------------------------------------------------------------
# Writing the .xlsx
# ---------------------------------------------------------------------------

def sheet_rows(event) -> tuple[list[str], list[tuple[Race, int, str]]]:
    """(header, [(race, heat number, shown as)]) of the results sheet, in running order."""
    races = bracket_races(event.bracket)
    order = running_order(races, event.bracket.get("order"))
    by_id = {r.id: r for r in races}
    numbers = race_numbers(races, order)
    cars = max(r.cars for r in races)
    header = ["Race", "Shown as", "Heat"] + [ordinal(p) for p in range(1, cars + 1)]
    header.append("bracket:" + sheet_code(event.bracket))
    rows = []
    for rid in order:
        r = by_id[rid]
        for h in range(1, r.heats + 1):
            rows.append((r, h, f"Race {numbers[rid] + h - 1}, {stage(r)}"))
    return header, rows


def _text(cell, value: str) -> None:
    """Write value as a text cell, never a formula or a number ("=1+1", "0042", "+44")."""
    cell.value = value
    cell.data_type = "s"


def write_sheet(event_dir, out_file=None) -> Path:
    """Write the results sheet (.xlsx) to upload to Google Sheets once; returns its path.

    Also records the names it wrote in bracket.json (`results_source.sheet_names`, merged
    into the stored ones while the structure code is unchanged, and `results_source.
    sheet_code`, the code they belong to; saved with save_bracket). Refuses (StructureError,
    a ValueError) when bracket.json stores no structure, and (ValueError) when two teams
    share a name or a name would stand for two teams, and (event.load.InsideToolkit) when
    the event folder or out_file lies inside the toolkit; nothing is written then.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter, quote_sheetname
    from openpyxl.worksheet.datavalidation import DataValidation

    event = _load(event_dir)
    refuse_inside_toolkit(event.dir, "the event folder")
    if out_file is not None:
        refuse_inside_toolkit(out_file, "the output file")
    header, rows = sheet_rows(event)
    team_list = bracket_teams(event)
    code = sheet_code(event.bracket)
    names = merged_sheet_names(event.bracket, team_list, code)
    teams = sorted(team_list, key=lambda t: t["name"].casefold())
    cars = len(header) - 4

    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    tw = wb.create_sheet(TEAMS_SHEET)
    _text(tw["A1"], "Team")
    tw["A1"].font = Font(bold=True)
    for i, t in enumerate(teams, start=2):
        c = tw.cell(row=i, column=1)
        _text(c, t["name"])
        c.number_format = "@"
    tw.column_dimensions["A"].width = max([12] + [len(t["name"]) + 4 for t in teams])

    bold = Font(bold=True)
    for j, value in enumerate(header, start=1):
        c = ws.cell(row=1, column=j)
        _text(c, value)
        c.font = bold
    ws.cell(row=1, column=len(header)).font = Font(bold=False, color="808080")

    grey_fill = PatternFill("solid", fgColor="E6E6E6")
    grey_font = Font(color="9A9A9A")
    names_range = f"{quote_sheetname(TEAMS_SHEET)}!$A$2:$A${len(teams) + 1}"
    dv = DataValidation(type="list", formula1=names_range, allow_blank=True, showDropDown=False,
                        showErrorMessage=True, errorTitle="Not a team",
                        error="Pick a team from the list.")
    ws.add_data_validation(dv)
    for i, (race, heat, shown) in enumerate(rows, start=2):
        _text(ws.cell(row=i, column=1), race.id)
        _text(ws.cell(row=i, column=2), shown)
        ws.cell(row=i, column=3, value=heat)
        for p in range(1, cars + 1):
            c = ws.cell(row=i, column=3 + p)
            if p <= race.cars:
                dv.add(c.coordinate)
                c.number_format = "@"
            else:
                _text(c, UNUSED)
                c.fill = grey_fill
                c.font = grey_font
                c.alignment = Alignment(horizontal="center")
        ws.cell(row=i, column=3).alignment = Alignment(horizontal="center")

    ws.freeze_panes = "A2"
    width = max([16] + [len(t["name"]) + 4 for t in teams])
    ws.column_dimensions["A"].width = 7
    ws.column_dimensions["B"].width = max([12] + [len(r[2]) + 2 for r in rows])
    ws.column_dimensions["C"].width = 6
    for p in range(1, cars + 1):
        ws.column_dimensions[get_column_letter(3 + p)].width = width
    ws.column_dimensions[get_column_letter(len(header))].width = len(header[-1]) + 4

    # Bind the names: the sheet's dropdown offers these names for these teams.
    source = event.bracket.get("results_source")
    source = dict(source) if isinstance(source, dict) else {}
    if source.get("sheet_names") != names or source.get("sheet_code") != code:
        source["sheet_names"] = names
        source["sheet_code"] = code
        bracket = dict(event.bracket, results_source=source)
        save_bracket(event.dir, bracket, event.mtimes.get("bracket.json"))

    out = Path(out_file) if out_file else event.dir / DEFAULT_FILE
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out.resolve()


# ---------------------------------------------------------------------------
# Reading the published sheet
# ---------------------------------------------------------------------------

def csv_url(link: str) -> str:
    """A Google Sheets share link -> its CSV export address; anything else unchanged.

    .../spreadsheets[/u/N]/d/<id>/edit#gid=5 -> .../d/<id>/export?format=csv&gid=5; without a gid,
    no gid either, which gives the first tab (a converted sheet's first tab is not gid 0);
    .../d/<id>/pubhtml and .../d/e/<id>/pubhtml -> .../pub?output=csv[&gid=G&single=true].
    Matches RRBracket.csvUrl in view.js.
    """
    u = str(link or "").strip()
    m = re.match(r"^https?://docs\.google\.com/spreadsheets/(?:u/[0-9]+/)?d/([A-Za-z0-9_-]+)"
                 r"(/[^?#]*)?(\?[^#]*)?(#.*)?$", u)
    if not m:
        return u
    path, query, frag = m.group(2) or "", m.group(3) or "", m.group(4) or ""
    g = re.search(r"[?&#]gid=([0-9]+)", query + "&" + frag)
    gid = g.group(1) if g else ""
    pub_tab = f"&gid={gid}&single=true" if gid else ""
    if m.group(1) == "e":
        p = re.match(r"^/([A-Za-z0-9_-]+)/pubhtml", path)
        return (f"https://docs.google.com/spreadsheets/d/e/{p.group(1)}/pub?output=csv{pub_tab}"
                if p else u)
    if path.startswith("/pubhtml"):
        return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/pub?output=csv{pub_tab}"
    if re.match(r"^/(export|gviz|pub)(/|$)", path):
        return u
    return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv" + (f"&gid={gid}" if gid else "")


def parse_csv(text: str) -> list[list[str]]:
    """Rows of cells, every cell a string (nothing is turned into a number)."""
    return list(csv.reader(io.StringIO(text.lstrip("﻿"), newline="")))


class SheetMismatch(ValueError):
    """The sheet cannot be matched to this bracket (not CSV, no header, another code)."""


class SheetUnusable(ValueError):
    """The sheet lacks a place column the bracket needs, or none of its filled-in rows counts."""


def _looks_like_html(text: str) -> bool:
    head = text[:2000]
    return bool(re.match(r"^\s*<", head)) and bool(re.search(r"<(!doctype|html|head|body|meta|script)\b", head, re.I))


def _team_lookup(teams: list[dict], sheet_names: dict | None):
    """name -> team id through sheet_names first, then the current names (as view.js)."""
    ids = {t["id"] for t in teams}
    exact, loose, s_exact, s_loose = {}, {}, {}, {}
    for t in teams:
        exact.setdefault(str(t["name"]).strip(), t["id"])
        loose.setdefault(_loose(t["name"]), t["id"])
    for name, tid in (sheet_names or {}).items() if isinstance(sheet_names, dict) else ():
        if isinstance(tid, str) and tid in ids:
            s_exact.setdefault(str(name).strip(), tid)
            s_loose.setdefault(_loose(name), tid)

    def lookup(name: str):
        e, low = name.strip(), _loose(name)
        for table, key in ((s_exact, e), (s_loose, low), (exact, e), (loose, low)):
            if key in table:
                return table[key]
        return None

    return lookup


def read_sheet(text: str, races: list[Race], teams: list[dict], code: str,
               sheet_names: dict | None = None) -> dict:
    """Read a results sheet (CSV text) with the checks Python can make.

    Returns {"heats": {race id: {heat number: [team ids]}}, "skipped": [{row, race, heat,
    reason}], "counted": n, "filled": n}. Raises SheetMismatch when the sheet is not this
    bracket's, SheetUnusable when it cannot be used.
    """
    if _looks_like_html(text):
        raise SheetMismatch("the address answered with a web page (HTML), not CSV: it is not the "
                            "sheet's CSV address. Paste the sheet's share link.")
    rows = parse_csv(text)

    def columns(row):
        col_race = col_heat = -1
        places: dict[int, int] = {}
        found = None
        for j, c in enumerate(row):
            low = _loose(c)
            if low == "race" and col_race < 0:
                col_race = j
            elif low == "heat" and col_heat < 0:
                col_heat = j
            elif m := re.match(r"^([0-9]+)(st|nd|rd|th)$", low):
                places.setdefault(int(m.group(1)), j)
            elif (m := re.match(r"^bracket:\s*(\S+)$", low)) and found is None:
                found = m.group(1)
        return col_race, col_heat, places, found

    hi = None
    for i, row in enumerate(rows):
        col_race, col_heat, places, found = columns(row)
        if col_race >= 0 and col_heat >= 0 and 1 in places:
            hi = i
            break
    if hi is None:
        raise SheetMismatch('the sheet has no header row with "Race", "Heat" and "1st" columns')
    if found is None:
        raise SheetMismatch('the sheet has no "bracket:<code>" cell in its header row, so it cannot '
                            "be matched to this bracket")
    if found != code.lower():
        raise SheetMismatch(f"the sheet was made for another bracket: its code is bracket:{found}, this "
                            f"bracket's is bracket:{code}. The seeds or the structure changed after the "
                            "sheet was made; make a new sheet with `event-tools bracket sheet`.")
    needed = max((r.cars for r in races), default=0)
    missing = next((p for p in range(1, needed + 1) if p not in places), None)
    if missing is not None:
        raise SheetUnusable(f'the header row has no "{ordinal(missing)}" column, which this bracket '
                            "needs; was a header cell typed over?")

    team_id = _team_lookup(teams, sheet_names)

    def cell(row, j) -> str:
        return row[j].strip() if 0 <= j < len(row) else ""

    by_id = {r.id: r for r in races}
    place_cols = list(places.values())
    candidates: dict[tuple[str, int], list[tuple[int, list[str]]]] = {}
    skipped: list[dict] = []
    filled = 0
    for i in range(hi + 1, len(rows)):
        row, row_no = rows[i], i + 1
        if not any(c.strip() for c in row):
            continue
        if any(cell(row, j) for j in place_cols):
            filled += 1
        rid, heat_text = cell(row, col_race).upper(), cell(row, col_heat)
        entry = {"row": row_no, "race": rid, "heat": heat_text}

        def skip(reason: str) -> None:
            skipped.append(dict(entry, reason=reason))

        if not rid:
            skip("No race id in the Race column.")
            continue
        race = by_id.get(rid)
        if race is None:
            skip(f"There is no race {rid} in this bracket.")
            continue
        if heat_text == "" and race.heats == 1:
            heat = 1
        elif re.match(r"^[0-9]+(\.0+)?$", heat_text):
            heat = int(float(heat_text))
        else:
            heat = 0
        if not 1 <= heat <= race.heats:
            span = f"has heats 1 to {race.heats}" if race.heats > 1 else "has one heat"
            skip(f'Race {rid} {span}, not "{heat_text}".')
            continue
        entry["heat"] = heat
        names = [cell(row, places[p]) for p in range(1, race.cars + 1)]
        empty = [ordinal(p) for p, v in enumerate(names, start=1) if not v]
        if len(empty) == len(names):
            continue  # a heat not run yet
        if empty:
            skip(f"Not complete: {', '.join(empty)} {'are' if len(empty) > 1 else 'is'} empty.")
            continue
        ids, problem = [], None
        for p, name in enumerate(names, start=1):
            tid = team_id(name)
            if tid is None:
                problem = f'"{name}" ({ordinal(p)}) is not a team of this bracket.'
                break
            if tid in ids:
                problem = f'"{name}" is named twice.'
                break
            ids.append(tid)
        if problem:
            skip(problem)
            continue
        candidates.setdefault((rid, heat), []).append((row_no, ids))

    heats: dict[str, dict[int, list[str]]] = {}
    for (rid, heat), rows_for_heat in candidates.items():
        last_row, ids = rows_for_heat[-1]
        heats.setdefault(rid, {})[heat] = ids
        for row_no, _ in rows_for_heat[:-1]:
            skipped.append({"row": row_no, "race": rid, "heat": heat,
                            "reason": f"Replaced by row {last_row}."})
    skipped.sort(key=lambda s: s["row"])
    counted = sum(len(h) for h in heats.values())
    if filled and not counted:
        first = "; ".join(f"row {s['row']}: {s['reason']}" for s in skipped[:3])
        raise SheetUnusable(f"none of the {filled} filled-in rows counted ({first}); nothing was frozen")
    return {"heats": heats, "skipped": skipped, "counted": counted, "filled": filled}


def _refused(url: str) -> str | None:
    """Why url may not be downloaded, or None: https for any host, plain http only for this
    computer (127.0.0.1, localhost, ::1), nothing else."""
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return f"results_source.csv_url is not a valid https address: {url!r}"
    scheme = parts.scheme.lower()
    if scheme == "https" and host:
        return None
    if scheme == "http" and host in LOOPBACK_HOSTS:
        return None
    if scheme == "http":
        return (f"plain http is accepted only for this computer (127.0.0.1, localhost, ::1); use "
                f"the sheet's https address: {url}")
    return f"results_source.csv_url must be an https address: {url!r}"


class _SafeRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to the same scheme and to an address _refused accepts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urllib.parse.urlsplit(req.full_url).scheme.lower()
        new = urllib.parse.urlsplit(newurl).scheme.lower()
        if new != old:
            raise ValueError(f"the results sheet redirected from {old} to {new} ({newurl}); not followed")
        reason = _refused(newurl)
        if reason:
            raise ValueError(f"the results sheet redirected to {newurl}, which is not followed: {reason}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url: str) -> str:
    """The text at url (the published sheet as CSV).

    Accepts https for any host and plain http only for loopback hosts, follows redirects
    only under the same rule and scheme, gives up after FETCH_TIMEOUT seconds, and refuses
    an answer larger than MAX_SHEET_BYTES without reading more of it.
    """
    reason = _refused(url)
    if reason:
        raise ValueError(reason)
    opener = urllib.request.build_opener(_SafeRedirects)
    req = urllib.request.Request(url, headers={"User-Agent": "event-tools", "Cache-Control": "no-cache"})
    too_big = (f"the results sheet is larger than {MAX_SHEET_BYTES // (1024 * 1024)} MB, which no "
               f"results sheet is; check the address ({url})")
    deadline = time.monotonic() + FETCH_TIMEOUT
    try:
        with opener.open(req, timeout=FETCH_TIMEOUT) as resp:
            length = resp.headers.get("Content-Length", "")
            if length.strip().isdigit() and int(length) > MAX_SHEET_BYTES:
                raise ValueError(too_big)
            chunks, total = [], 0
            while True:
                if time.monotonic() > deadline:
                    raise ValueError(f"the results sheet did not arrive within {FETCH_TIMEOUT} seconds ({url})")
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_SHEET_BYTES:
                    raise ValueError(too_big)
                chunks.append(chunk)
    except urllib.error.HTTPError as e:
        raise ValueError(f"the results sheet answered with HTTP {e.code} ({url})") from e
    except urllib.error.URLError as e:
        raise ValueError(f"the results sheet could not be fetched: {e.reason} ({url})") from e
    except TimeoutError as e:
        raise ValueError(f"the results sheet did not answer within {FETCH_TIMEOUT} seconds ({url})") from e
    return b"".join(chunks).decode("utf-8-sig", errors="replace")


def freeze(event_dir) -> dict:
    """Copy the published sheet's results into bracket.json and set it frozen.

    The heats the sheet holds replace bracket.json's results. Returns a summary:
    {"races": n, "heats": n, "skipped": [{row, race, heat, reason}], "results": the stored
    results, "code": the structure code, "note": what freeze cannot check, and where the
    bracket page shows it}. Refuses (event.load.InsideToolkit) an event folder inside the
    toolkit.
    """
    event = _load(event_dir)
    refuse_inside_toolkit(event.dir, "the event folder")
    bracket = dict(event.bracket)
    races = bracket_races(bracket)
    source = bracket.get("results_source") if isinstance(bracket.get("results_source"), dict) else {}
    link = str(source.get("csv_url") or "").strip()
    if not link:
        raise ValueError("bracket.json has no results_source.csv_url: there is no sheet to freeze")
    code = sheet_code(bracket)
    sheet = read_sheet(download(csv_url(link)), races, bracket_teams(event), code,
                       source.get("sheet_names"))

    results: dict[str, list[list[str]]] = {}
    for rid in running_order(races, bracket.get("order")):
        got = sheet["heats"].get(rid)
        if not got:
            continue
        race = next(r for r in races if r.id == rid)
        results[rid] = [got.get(h, []) for h in range(1, race.heats + 1)]
    bracket["results"] = results
    bracket["results_source"] = dict(source, frozen=True)
    save_bracket(event.dir, bracket, event.mtimes.get("bracket.json"))
    return {
        "races": len(results),
        "heats": sheet["counted"],
        "skipped": sheet["skipped"],
        "results": results,
        "code": code,
        "note": FREEZE_NOTE,
    }
