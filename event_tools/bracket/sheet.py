"""Results sheet: generate the .xlsx, read the published sheet, freeze its results.

Sheet layout (the `Results` sheet; the viewer reads the same layout as CSV):

    Race | Shown as | Heat | 1st | 2nd | ... | <Nth> | bracket:<code>
    A    | Race 1, Winners round 1 | 1 | (team) | (team) | ...

One row per heat, every race in running order. `Race` is the race's stable id, `Shown as`
is for people only. N is the largest number of cars in a race; place cells a race does not
use hold a dash and are ignored on reading. The extra header cell carries the structure
code (see structure.py): a sheet whose code differs from the bracket's is ignored.

Reading (here for `freeze`, and in view.js for the live page): the header row is the first
row with a "Race" cell; columns are found by header name ("Race", "Heat", "1st", "2nd",
...), unknown columns and blank rows are ignored. A row whose places are all empty is a
heat not run yet. Any other row counts only when its race exists, its heat is one of the
race's heats, each place the race uses holds a team name of this bracket and the names are
distinct; a second row for the same heat does not count. The viewer also requires the
teams to be cars of that race as the engine resolves them, which Python cannot check.
"""

from __future__ import annotations

import csv
import io
import re
import urllib.error
import urllib.request
from pathlib import Path

from ..event.load import EventError, load_event, save_bracket
from .structure import (Race, bracket_races, race_numbers, running_order, stage,
                        structure_code)

SHEET_NAME = "Results"
TEAMS_SHEET = "Teams"
DEFAULT_FILE = "results_sheet.xlsx"
UNUSED = "—"
FETCH_TIMEOUT = 30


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


def write_sheet(event_dir, out_file=None) -> Path:
    """Write the results sheet (.xlsx) to upload to Google Sheets once; returns its path.

    Refuses (StructureError, a ValueError) when bracket.json stores no structure.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter, quote_sheetname
    from openpyxl.worksheet.datavalidation import DataValidation

    event = _load(event_dir)
    header, rows = sheet_rows(event)
    teams = sorted(bracket_teams(event), key=lambda t: t["name"].casefold())
    cars = len(header) - 4

    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    tw = wb.create_sheet(TEAMS_SHEET)
    tw.append(["Team"])
    tw["A1"].font = Font(bold=True)
    for t in teams:
        tw.append([t["name"]])
    tw.column_dimensions["A"].width = max([12] + [len(t["name"]) + 4 for t in teams])

    ws.append(header)
    bold = Font(bold=True)
    for c in ws[1]:
        c.font = bold
    code_cell = ws.cell(row=1, column=len(header))
    code_cell.font = Font(bold=False, color="808080")

    grey_fill = PatternFill("solid", fgColor="E6E6E6")
    grey_font = Font(color="9A9A9A")
    names_range = f"{quote_sheetname(TEAMS_SHEET)}!$A$2:$A${len(teams) + 1}"
    dv = DataValidation(type="list", formula1=names_range, allow_blank=True, showDropDown=False,
                        showErrorMessage=True, errorTitle="Not a team",
                        error="Pick a team from the list.")
    ws.add_data_validation(dv)
    for i, (race, heat, shown) in enumerate(rows, start=2):
        ws.cell(row=i, column=1, value=race.id)
        ws.cell(row=i, column=2, value=shown)
        ws.cell(row=i, column=3, value=heat)
        for p in range(1, cars + 1):
            c = ws.cell(row=i, column=3 + p)
            if p <= race.cars:
                dv.add(c.coordinate)
            else:
                c.value = UNUSED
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

    out = Path(out_file) if out_file else event.dir / DEFAULT_FILE
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out.resolve()


# ---------------------------------------------------------------------------
# Reading the published sheet
# ---------------------------------------------------------------------------

def csv_url(link: str) -> str:
    """A Google Sheets share link -> its CSV export address; anything else unchanged.

    https://docs.google.com/spreadsheets/d/<id>/edit#gid=5 ->
    https://docs.google.com/spreadsheets/d/<id>/export?format=csv&gid=5 (gid 0 when absent).
    Matches RRBracket.csvUrl in view.js.
    """
    u = str(link or "").strip()
    m = re.match(r"^https?://docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]+)(/[^?#]*)?(\?[^#]*)?(#.*)?$", u)
    if not m:
        return u
    path, query, frag = m.group(2) or "", m.group(3) or "", m.group(4) or ""
    g = re.search(r"[?&#]gid=(\d+)", query + "&" + frag)
    gid = g.group(1) if g else "0"
    if m.group(1) == "e":
        p = re.match(r"^/([A-Za-z0-9_-]+)/pubhtml", path)
        return (f"https://docs.google.com/spreadsheets/d/e/{p.group(1)}/pub?output=csv&gid={gid}&single=true"
                if p else u)
    if re.match(r"^/(export|gviz|pub)", path):
        return u
    return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv&gid={gid}"


def parse_csv(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text.lstrip("﻿"), newline="")))


class SheetMismatch(ValueError):
    """The sheet cannot be matched to this bracket (no header, or another structure code)."""


def read_sheet(text: str, races: list[Race], teams: list[dict], code: str) -> dict:
    """Read a results sheet (CSV text) with the checks Python can make.

    Returns {"heats": {race id: {heat number: [team ids]}}, "skipped": [{row, race, heat,
    reason}], "counted": n}. Raises SheetMismatch when the sheet is not this bracket's.
    """
    rows = parse_csv(text)
    hi = next((i for i, row in enumerate(rows) if any(_loose(c) == "race" for c in row)), None)
    if hi is None:
        raise SheetMismatch('the sheet has no header row with a "Race" column (is it shared as '
                            '"anyone with the link can view"?)')
    col_race = col_heat = -1
    places: dict[int, int] = {}
    found = None
    for j, c in enumerate(rows[hi]):
        low = _loose(c)
        if low == "race" and col_race < 0:
            col_race = j
        elif low == "heat" and col_heat < 0:
            col_heat = j
        elif m := re.match(r"^(\d+)(st|nd|rd|th)$", low):
            places.setdefault(int(m.group(1)), j)
        elif (m := re.match(r"^bracket:\s*(\S+)$", low)) and found is None:
            found = m.group(1)
    if found is None:
        raise SheetMismatch('the sheet has no "bracket:<code>" cell in its header row, so it cannot '
                            "be matched to this bracket")
    if found != code.lower():
        raise SheetMismatch(f"the sheet was made for another bracket: its code is bracket:{found}, this "
                            f"bracket's is bracket:{code}. The seeds or the structure changed after the "
                            "sheet was made; make a new sheet with `event-tools bracket sheet`.")

    exact, loose = {}, {}
    for t in teams:
        exact.setdefault(str(t["name"]).strip(), t["id"])
        loose.setdefault(_loose(t["name"]), t["id"])

    def team_id(name: str):
        return exact.get(name.strip()) or loose.get(_loose(name))

    def cell(row, j) -> str:
        return row[j].strip() if 0 <= j < len(row) else ""

    by_id = {r.id: r for r in races}
    heats: dict[str, dict[int, list[str]]] = {}
    skipped: list[dict] = []
    taken: dict[tuple[str, int], int] = {}
    counted = 0
    for i in range(hi + 1, len(rows)):
        row, row_no = rows[i], i + 1
        if not any(c.strip() for c in row):
            continue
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
        elif re.match(r"^\d+(\.0+)?$", heat_text):
            heat = int(float(heat_text))
        else:
            heat = 0
        if not 1 <= heat <= race.heats:
            span = f"has heats 1 to {race.heats}" if race.heats > 1 else "has one heat"
            skip(f'Race {rid} {span}, not "{heat_text}".')
            continue
        entry["heat"] = heat
        missing_col = next((p for p in range(1, race.cars + 1) if p not in places), None)
        if missing_col is not None:
            skip(f'The sheet has no "{ordinal(missing_col)}" column.')
            continue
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
        if (rid, heat) in taken:
            skip(f"Race {rid} heat {heat} is already on row {taken[(rid, heat)]}.")
            continue
        taken[(rid, heat)] = row_no
        heats.setdefault(rid, {})[heat] = ids
        counted += 1
    return {"heats": heats, "skipped": skipped, "counted": counted}


def download(url: str) -> str:
    """The text at url (the published sheet as CSV)."""
    if not re.match(r"^https?://", url, re.I):
        raise ValueError(f"results_source.csv_url is not a web address: {url!r}")
    req = urllib.request.Request(url, headers={"User-Agent": "event-tools", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as resp:
            data = resp.read()
    except urllib.error.HTTPError as e:
        raise ValueError(f"the results sheet answered with HTTP {e.code} ({url})") from e
    except urllib.error.URLError as e:
        raise ValueError(f"the results sheet could not be fetched: {e.reason} ({url})") from e
    return data.decode("utf-8-sig", errors="replace")


def freeze(event_dir) -> dict:
    """Copy the published sheet's results into bracket.json and set it frozen.

    The heats the sheet holds replace bracket.json's results. Returns a summary:
    {"races": n, "heats": n, "skipped": [{row, race, heat, reason}], "results": the stored
    results, "code": the structure code}.
    """
    event = _load(event_dir)
    bracket = dict(event.bracket)
    races = bracket_races(bracket)
    source = bracket.get("results_source") if isinstance(bracket.get("results_source"), dict) else {}
    link = str(source.get("csv_url") or "").strip()
    if not link:
        raise ValueError("bracket.json has no results_source.csv_url: there is no sheet to freeze")
    code = sheet_code(bracket)
    sheet = read_sheet(download(csv_url(link)), races, bracket_teams(event), code)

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
    }
