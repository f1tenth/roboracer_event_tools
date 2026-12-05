"""Bracket: the setup of bracket.json (seeds, format, structure, order, timing), the
results sheet (the .xlsx, its link, a check of what it holds, freeze) and results
entered by hand.

The page runs the bracket engine and viewer of event_tools/bracket/static/ (served at
/static/bracket/ through STATIC_DIR): the engine proposes a structure and checks the
text as it is typed, the viewer draws the bracket and takes results in edit mode. This
module checks again what the page sends (event_tools.bracket.structure) and writes
bracket.json with event.load.save_bracket, refusing a file that changed on disk since
the page loaded it.

The toolkit modules are imported inside the handlers: a copy of the manager without
the rest of the toolkit (tests/manager/test_sections.py) must still load this module.

Routes (under /api/sections/bracket/)
------
GET  state        {exists, bracket, mtime, teams, title, has_event, code, structure_errors}
POST setup        {"setup": {title, format, seeds, scores, structure, order, timing},
                  "mtime": t, "clear_results": bool, "effective_structure": text} writes
                  those keys and keeps the rest. t is state.mtime (null to create
                  bracket.json). 422 {problems} when a value is wrong (an invalid structure
                  among them). 428 {needs_confirm, results, sheet} when the effective
                  structure or the seeds change the sheet code while results or a sheet
                  exist: send clear_results to apply the change and clear the results. The
                  effective structure is the stored text, or, when bracket.json stores null
                  (or a text that does not fit its seeds), the text the page generated for
                  it, sent as effective_structure.
POST results      {"results": {race id: [[team ids], ...]}, "mtime": t} writes results.
POST source       {"link", "refresh_seconds", "frozen" (optional), "mtime"} stores
                  results_source (other keys of it are kept); a Google Sheets share link
                  becomes its CSV address (bracket.sheet.csv_url).
POST sheet/xlsx   {"mtime": t} -> {"name", "data" (the .xlsx, base64), "state"}: the
                  results sheet made by bracket.sheet.write_sheet, written to a temporary
                  folder. write_sheet records the team names it wrote in bracket.json, so
                  the answer carries the new state and modification time.
GET  sheet/check?url=U   downloads U (or the stored address) on the server and returns
                  {url, text, bytes}: only https, at most CHECK_LIMIT bytes, within
                  CHECK_TIMEOUT seconds. The page reads the text with the viewer's rules.
POST freeze       {"mtime": t} runs bracket.sheet.freeze and returns its summary.
"""

from __future__ import annotations

import base64
import copy
import math
import re
import socket
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from ..api import ApiError

ID = "bracket"
TITLE = "Bracket"
ORDER = 100
SCRIPT = "bracket.js"
HELP = ("The multi-car bracket in `bracket.json`: who races and in what order, the format, "
        "the structure and the timing; then the results sheet, its check, results entered "
        "by hand and the final freeze.")

_STATIC = Path(__file__).resolve().parents[2] / "bracket" / "static"
STATIC_DIR = _STATIC if _STATIC.is_dir() else None   # the engine, the viewer, bracket.css

FILE = "bracket.json"

# Downloading a sheet for the check. Tests may lower the limits and allow http to a local
# server; the manager itself only ever fetches https addresses.
CHECK_TIMEOUT = 15.0
CHECK_LIMIT = 2 * 1024 * 1024
ALLOW_HTTP = False

DEFAULT_FORMAT = {"cars": 4, "uneven": "topup", "lfHeats": 4, "gfHeats": 4, "points": [3, 2, 1, 0]}
DEFAULT_TIMING = {"date": "", "start": "10:00", "raceMin": 10, "heatMin": 10, "clock": "24", "breaks": []}
DEFAULT_SOURCE = {"csv_url": "", "refresh_seconds": 60, "frozen": False}
MIN_REFRESH, MAX_REFRESH = 15, 3600   # as `event-tools check` and the viewer allow

_TIME_RE = re.compile(r"^\s*(\d{1,2})[:.h](\d{2})\s*(am|pm)?\s*$", re.I)   # RRCore.parseTime


# ---------------------------------------------------------------------------
# Reading the folder
# ---------------------------------------------------------------------------

def _teams(event) -> list[dict]:
    out = []
    for t in event.teams:
        if isinstance(t, dict) and isinstance(t.get("id"), str) and t["id"].strip():
            members = t.get("members") if isinstance(t.get("members"), list) else []
            out.append({"id": t["id"], "name": str(t.get("name") or t["id"]),
                        "affiliation": str(t.get("affiliation") or ""),
                        "members": [str(m) for m in members if m]})
    return out


def _code(bracket: dict | None) -> str | None:
    """The sheet code of a bracket.json, or None when it has no structure text."""
    from ...bracket.structure import structure_code
    if not isinstance(bracket, dict):
        return None
    text = bracket.get("structure")
    if not isinstance(text, str) or not text.strip():
        return None
    seeds = bracket.get("seeds") if isinstance(bracket.get("seeds"), list) else []
    return structure_code(text, [str(s) for s in seeds])


def _effective_code(bracket: dict, page_text) -> str | None:
    """The sheet code of the structure the bracket actually runs with, or None.

    That is the stored text when it fits the stored seeds. A stored null (or a text that
    does not fit) makes the viewer generate a structure, which Python cannot do: the page
    sends the text it generated (`page_text`), which counts when it fits the seeds."""
    from ...bracket.structure import parse_text, structure_code, validate
    seeds = [str(s) for s in bracket.get("seeds", [])] if isinstance(bracket.get("seeds"), list) else []
    n = len(dict.fromkeys(seeds))
    for text in (bracket.get("structure"), page_text):
        if isinstance(text, str) and text.strip():
            races, errors = parse_text(text)
            if not errors and not validate(races, n):
                return structure_code(text, seeds)
    return None


def _structure_errors(bracket: dict | None) -> list[str]:
    from ...bracket.structure import StructureError, bracket_races
    if not isinstance(bracket, dict):
        return []
    try:
        bracket_races(bracket)
    except StructureError as e:
        return e.errors
    return []


def _state(event) -> dict:
    from ...bracket.render import bracket_title
    b = event.bracket
    return {
        "exists": b is not None,
        "bracket": b,
        "mtime": event.mtimes.get(FILE),
        "teams": _teams(event),
        "title": bracket_title(event),
        "has_event": "event.json" in event.mtimes,
        "code": _code(b),
        "structure_errors": _structure_errors(b),
    }


def state(req):
    return _state(req.event())


def _check_mtime(req, given, *, creating_ok: bool = True):
    """What the write must find on disk: the mtime the page loaded, or files.ABSENT when the
    page saw no bracket.json (a create, never an overwrite). Raises 409 when the file
    differs from what the page loaded (or appeared since the page saw none)."""
    if given is not None and (isinstance(given, bool) or not isinstance(given, (int, float))):
        raise ApiError(400, "mtime must be a number or null")
    current = req.files.mtime(FILE)
    if given is None:
        if current is not None or not creating_ok:
            raise ApiError(409, f"{FILE} exists on disk but the page did not load it; reload",
                           file=FILE)
        return req.files.ABSENT
    if current != given:
        what = "was removed" if current is None else "changed on disk"
        raise ApiError(409, f"{FILE} {what} since it was loaded; it was not overwritten", file=FILE)
    return given


def _require_bracket(event) -> dict:
    if event.bracket is None:
        raise ApiError(404, f"there is no {FILE} yet: set the bracket up first")
    return copy.deepcopy(event.bracket)


def _save(req, bracket: dict, expected) -> dict:
    """Write bracket.json; `expected` is what _check_mtime returned."""
    from ...event.load import save_bracket
    if expected is req.files.ABSENT:
        # event.load.save_bracket has no "must not exist" check; this write has, and
        # writes the file the same way (load.dump_json)
        req.files.write_json(FILE, bracket, expected_mtime=req.files.ABSENT)
    else:
        save_bracket(req.event_dir, bracket, expected)
    return _state(req.event())


# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

def _number(value):
    """A number from a number or a numeric string, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    if isinstance(value, str) and value.strip():
        try:
            n = float(value.strip())
        except ValueError:
            return None
        if not math.isfinite(n):
            return None
        return int(n) if n.is_integer() else n
    return None


def _whole(value, lo: int, hi: int):
    n = _number(value)
    return int(n) if n is not None and float(n).is_integer() and lo <= n <= hi else None


def clean_setup(setup: dict, team_ids: set[str]) -> tuple[dict, list[dict]]:
    """Check the setup the page sends. Returns (the values to store, problems), each
    problem {key, message}; nothing may be stored while there are problems."""
    from ...bracket.structure import parse_text, valid_order, validate
    problems: list[dict] = []

    def bad(key: str, message: str) -> None:
        problems.append({"key": key, "message": message})

    out: dict = {}
    title = setup.get("title")
    if title is not None and not isinstance(title, str):
        bad("title", "must be text")
    out["title"] = (title or "").strip() if isinstance(title, str) else ""

    # format
    fmt = setup.get("format") if isinstance(setup.get("format"), dict) else {}
    f: dict = {}
    for key, lo, hi, label in (("cars", 2, 8, "Cars per race"), ("lfHeats", 1, 9, "Heats in the losers final"),
                               ("gfHeats", 1, 9, "Heats in the grand final")):
        n = _whole(fmt.get(key, DEFAULT_FORMAT[key]), lo, hi)
        if n is None:
            bad(f"format.{key}", f"{label} must be a whole number from {lo} to {hi}")
        f[key] = n
    uneven = fmt.get("uneven", "topup")
    if uneven not in ("topup", "bye"):
        bad("format.uneven", "must be topup or bye")
    f["uneven"] = uneven
    points = fmt.get("points", DEFAULT_FORMAT["points"])
    nums = [_number(p) for p in points] if isinstance(points, list) else [None]
    if not nums or any(p is None for p in nums):
        bad("format.points", "points per place must be a list of numbers, e.g. 3, 2, 1, 0")
    f["points"] = nums
    out["format"] = f

    # seeds and scores
    seeds = setup.get("seeds")
    if not isinstance(seeds, list) or not all(isinstance(s, str) for s in seeds):
        bad("seeds", "must be a list of team ids")
        seeds = []
    seen: set[str] = set()
    for n, tid in enumerate(seeds):
        if tid not in team_ids:
            bad(f"seeds[{n}]", f"{tid!r} is not a team of teams.json")
        if tid in seen:
            bad(f"seeds[{n}]", f"{tid!r} is seeded twice")
        seen.add(tid)
    if len(seeds) < 2:
        bad("seeds", "a bracket needs at least two teams")
    out["seeds"] = list(seeds)
    scores_in = setup.get("scores") if isinstance(setup.get("scores"), dict) else {}
    scores: dict = {}
    for tid, value in scores_in.items():
        if tid not in seen or value is None or (isinstance(value, str) and not value.strip()):
            continue
        n = _number(value)
        if n is not None:
            scores[tid] = n
        elif isinstance(value, str):
            scores[tid] = value.strip()
        else:
            bad(f"scores.{tid}", "must be a number or text")
    out["scores"] = {tid: scores[tid] for tid in seeds if tid in scores}

    # structure and order
    text = setup.get("structure")
    races = []
    if not isinstance(text, str) or not text.strip():
        bad("structure", "the structure is empty: press Generate, or write it")
        text = ""
    else:
        text = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip()
        races, errors = parse_text(text)
        errors = errors or validate(races, len(seeds))
        for e in errors:
            bad("structure", e)
    out["structure"] = text
    order = setup.get("order")
    if order is not None:
        if not isinstance(order, list) or not all(isinstance(x, str) for x in order):
            bad("order", "must be a list of race ids, or null for the default order")
            order = None
        else:
            order = [x.strip().upper() for x in order]
            if races and not valid_order(order, races):
                bad("order", "the running order must list every race once, each after the races "
                             "that feed it")
    out["order"] = order

    # timing
    tm = setup.get("timing") if isinstance(setup.get("timing"), dict) else {}
    t: dict = {}
    date = tm.get("date", "")
    if not isinstance(date, str):
        bad("timing.date", "must be text")
        date = ""
    t["date"] = date.strip()
    start = tm.get("start", "10:00")
    m = _TIME_RE.match(start) if isinstance(start, str) else None
    if not m or int(m.group(2)) > 59 or (int(m.group(1)) > 23 if not m.group(3) else not 1 <= int(m.group(1)) <= 12):
        bad("timing.start", "the start must be a time such as 10:00 (or 10:00am)")
    t["start"] = start.strip() if isinstance(start, str) else "10:00"
    for key, label in (("raceMin", "Minutes per race"), ("heatMin", "Minutes per heat")):
        n = _number(tm.get(key, DEFAULT_TIMING[key]))
        if n is None or n <= 0 or n > 600:
            bad(f"timing.{key}", f"{label} must be a number above 0")
        t[key] = n
    clock = str(tm.get("clock", "24"))
    if clock not in ("12", "24"):
        bad("timing.clock", "must be 12 or 24")
    t["clock"] = clock
    breaks = tm.get("breaks", [])
    t["breaks"] = []
    if not isinstance(breaks, list):
        bad("timing.breaks", "must be a list")
        breaks = []
    for n, b in enumerate(breaks):
        b = b if isinstance(b, dict) else {}
        after, minutes = _whole(b.get("after"), 1, 9999), _number(b.get("min"))
        if after is None:
            bad(f"timing.breaks[{n}].after", "after which race: a race number from 1")
        if minutes is None or minutes <= 0:
            bad(f"timing.breaks[{n}].min", "the break's length in minutes, above 0")
        label = b.get("label", "Break")
        t["breaks"].append({"after": after, "min": minutes,
                            "label": label.strip() if isinstance(label, str) and label.strip() else "Break"})
    out["timing"] = t
    return out, problems


def save_setup(req):
    from ...bracket.structure import structure_code
    body = req.json()
    if not isinstance(body, dict) or not isinstance(body.get("setup"), dict):
        raise ApiError(400, 'send {"setup": {...}, "mtime": t, "clear_results": false}')
    event = req.event()
    mtime = _check_mtime(req, body.get("mtime"))
    clean, problems = clean_setup(body["setup"], {t["id"] for t in _teams(event)})
    if problems:
        raise ApiError(422, f"not saved: {len(problems)} problem{'s' if len(problems) > 1 else ''}",
                       problems=problems)
    old = copy.deepcopy(event.bracket) if event.bracket is not None else {}
    bracket = dict(old)
    title = clean.pop("title")
    if title:
        bracket["title"] = title
    else:
        bracket.pop("title", None)
    bracket.update(clean)
    bracket.setdefault("results_source", dict(DEFAULT_SOURCE))
    bracket.setdefault("results", {})

    old_code = _effective_code(old, body.get("effective_structure")) if old else None
    new_code = structure_code(clean["structure"], clean["seeds"])
    results = old.get("results") if isinstance(old.get("results"), dict) else {}
    n_results = sum(1 for heats in results.values() if heats)
    source = old.get("results_source") if isinstance(old.get("results_source"), dict) else {}
    has_sheet = bool(str(source.get("csv_url") or "").strip())
    if old and old_code != new_code and (n_results or has_sheet):
        if body.get("clear_results") is not True:
            raise ApiError(428, "the structure or the seeds change the sheet code: confirm first",
                           needs_confirm=True, results=n_results, sheet=has_sheet,
                           old_code=old_code, new_code=new_code)
        bracket["results"] = {}
        if source.get("frozen") is True:
            bracket["results_source"] = dict(source, frozen=False)
    # keep a tidy key order
    order = ("title", "format", "seeds", "scores", "structure", "order", "timing",
             "results_source", "results")
    bracket = {k: bracket[k] for k in order if k in bracket} | {k: v for k, v in bracket.items() if k not in order}
    return _save(req, bracket, mtime)


# ---------------------------------------------------------------------------
# Results entered by hand
# ---------------------------------------------------------------------------

def save_results(req):
    from ...bracket.structure import StructureError, bracket_races
    body = req.json()
    if not isinstance(body, dict) or not isinstance(body.get("results"), dict):
        raise ApiError(400, 'send {"results": {race id: [[team ids], ...]}, "mtime": t}')
    event = req.event()
    bracket = _require_bracket(event)
    mtime = _check_mtime(req, body.get("mtime"), creating_ok=False)
    try:
        races = {r.id: r for r in bracket_races(bracket)}
    except StructureError as e:
        raise ApiError(422, f"the stored structure is not valid: {e.errors[0]}") from None
    seeds = set(str(s) for s in bracket.get("seeds", []))
    results: dict = {}
    for rid, heats in body["results"].items():
        race = races.get(str(rid).upper())
        if race is None:
            raise ApiError(422, f"there is no race {rid} in this bracket")
        if not isinstance(heats, list) or len(heats) > race.heats:
            raise ApiError(422, f"race {race.id} has {race.heats} heat{'s' if race.heats > 1 else ''}")
        clean = []
        for h, heat in enumerate(heats):
            if not isinstance(heat, list) or not all(isinstance(t, str) for t in heat):
                raise ApiError(422, f"race {race.id} heat {h + 1}: a list of team ids")
            if heat and (len(heat) != race.cars or len(set(heat)) != len(heat)
                         or any(t not in seeds for t in heat)):
                raise ApiError(422, f"race {race.id} heat {h + 1}: {race.cars} different seeded teams "
                               "in finishing order, or [] for a heat not run")
            clean.append(list(heat))
        if any(clean):
            results[race.id] = clean
    bracket["results"] = results
    return _save(req, bracket, mtime)


# ---------------------------------------------------------------------------
# Results sheet: link, .xlsx, check, freeze
# ---------------------------------------------------------------------------

def save_source(req):
    from ...bracket.sheet import csv_url
    body = req.json()
    if not isinstance(body, dict):
        raise ApiError(400, 'send {"link": "...", "refresh_seconds": 60, "mtime": t}')
    event = req.event()
    bracket = _require_bracket(event)
    mtime = _check_mtime(req, body.get("mtime"), creating_ok=False)
    link = body.get("link", "")
    if not isinstance(link, str):
        raise ApiError(422, "the link must be text", problems=[{"key": "link", "message": "must be text"}])
    url = csv_url(link.strip())
    if url and not re.match(r"^https?://", url, re.I):
        raise ApiError(422, "the link must be a web address (https://...)",
                       problems=[{"key": "link", "message": "not a web address"}])
    refresh = _whole(body.get("refresh_seconds", 60), MIN_REFRESH, MAX_REFRESH)
    if refresh is None:
        message = f"a whole number of seconds from {MIN_REFRESH} to {MAX_REFRESH}"
        raise ApiError(422, f"refresh: {message}", problems=[{"key": "refresh_seconds", "message": message}])
    old = bracket.get("results_source") if isinstance(bracket.get("results_source"), dict) else {}
    frozen = body.get("frozen", old.get("frozen", False))
    if not isinstance(frozen, bool):
        raise ApiError(422, "frozen must be true or false")
    bracket["results_source"] = dict(old, csv_url=url, refresh_seconds=refresh, frozen=frozen)
    return _save(req, bracket, mtime)


def sheet_xlsx(req):
    from ...bracket.sheet import DEFAULT_FILE, write_sheet
    from ...bracket.structure import StructureError
    body = req.json()
    event = req.event()
    _require_bracket(event)
    _check_mtime(req, body.get("mtime") if isinstance(body, dict) else None, creating_ok=False)
    with tempfile.TemporaryDirectory(prefix="results-sheet-") as tmp:
        try:
            path = write_sheet(event.dir, Path(tmp) / DEFAULT_FILE)
        except StructureError as e:
            raise ApiError(400, f"no results sheet: {e.errors[0]}") from None
        except ValueError as e:  # e.g. a name that would stand for two teams in the sheet
            raise ApiError(409, f"no results sheet: {e}") from None
        data = path.read_bytes()
    return {"name": DEFAULT_FILE, "data": base64.b64encode(data).decode("ascii"),
            "bytes": len(data), "state": _state(req.event())}


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    """Follows redirects only to https (Google answers the export address with one)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not (newurl.lower().startswith("https://") or (ALLOW_HTTP and newurl.lower().startswith("http://"))):
            raise ApiError(400, f"the sheet redirected to {newurl}, which is not an https address",
                           reason="scheme")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_csv(url: str, *, timeout: float, limit: int) -> bytes:
    """The bytes at url, refusing anything but https, a slow answer and a large one."""
    if not url.lower().startswith("https://") and not (ALLOW_HTTP and url.lower().startswith("http://")):
        raise ApiError(400, "only https addresses are checked; paste the sheet's share link",
                       reason="scheme")
    opener = urllib.request.build_opener(_HttpsOnly)
    request = urllib.request.Request(url, headers={"User-Agent": "event-tools",
                                                   "Cache-Control": "no-cache"})
    deadline = time.monotonic() + timeout
    try:
        with opener.open(request, timeout=timeout) as resp:
            chunks, size = [], 0
            while True:
                if time.monotonic() > deadline:
                    raise ApiError(504, f"the sheet did not answer within {timeout:g} seconds",
                                   reason="timeout")
                chunk = resp.read(65536)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise ApiError(502, f"the answer is larger than {limit // 1024} KB; is it the "
                                   "results sheet?", reason="too_large")
                chunks.append(chunk)
    except urllib.error.HTTPError as e:
        raise ApiError(502, f"the sheet answered with HTTP {e.code}; is it shared as “anyone "
                       "with the link can view”?", reason="http", http_status=e.code) from None
    except urllib.error.URLError as e:
        if isinstance(e.reason, (socket.timeout, TimeoutError)):
            raise ApiError(504, f"the sheet did not answer within {timeout:g} seconds",
                           reason="timeout") from None
        raise ApiError(502, f"the sheet could not be fetched: {e.reason}", reason="network") from None
    except (socket.timeout, TimeoutError):
        raise ApiError(504, f"the sheet did not answer within {timeout:g} seconds",
                       reason="timeout") from None
    return b"".join(chunks)


def check_sheet(req):
    from ...bracket.sheet import csv_url
    event = req.event()
    bracket = _require_bracket(event)
    link = (req.query.get("url") or "").strip()
    if not link:
        source = bracket.get("results_source") if isinstance(bracket.get("results_source"), dict) else {}
        link = str(source.get("csv_url") or "").strip()
    if not link:
        raise ApiError(400, "no sheet address: paste the sheet's share link first", reason="missing")
    url = csv_url(link)
    data = fetch_csv(url, timeout=CHECK_TIMEOUT, limit=CHECK_LIMIT)
    return {"url": url, "text": data.decode("utf-8-sig", errors="replace"), "bytes": len(data),
            "fetched": time.time()}


def freeze(req):
    from ...bracket import sheet
    body = req.json()
    event = req.event()
    _require_bracket(event)
    _check_mtime(req, body.get("mtime") if isinstance(body, dict) else None, creating_ok=False)
    try:
        summary = sheet.freeze(event.dir)
    except sheet.SheetMismatch as e:
        raise ApiError(409, f"not frozen: {e}", reason="mismatch") from None
    except ValueError as e:   # no address, a fetch that failed, a structure that is not valid
        raise ApiError(502 if "fetch" in str(e) or "HTTP" in str(e) else 400, f"not frozen: {e}") from None
    return {"summary": summary, "state": _state(req.event())}


ROUTES = [
    ("GET", "state", state),
    ("POST", "setup", save_setup),
    ("POST", "results", save_results),
    ("POST", "source", save_source),
    ("POST", "sheet/xlsx", sheet_xlsx),
    ("GET", "sheet/check", check_sheet),
    ("POST", "freeze", freeze),
]
