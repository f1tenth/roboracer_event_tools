"""Read, validate and write an event folder.

Every tool goes through this module to read an event (`load_event`) and to write one
of its files (`save_settings`, `save_teams`, ...). Writes are atomic: the new content
goes to a temporary file in the same folder, which then replaces the old file. A save
given the modification time the caller loaded (`expected_mtime`) refuses to overwrite
a file that changed since, raising `ChangedOnDisk`.
"""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import schema
from .schema import Problem  # noqa: F401  (part of this module's interface)

__all__ = [
    "Page", "Problem", "Event", "ChangedOnDisk", "EventError", "UnknownPlaceholder",
    "load_event", "check", "save_settings", "save_teams", "save_bracket", "save_gallery",
    "save_private", "save_page", "placeholders", "expand", "new_event",
    "parse_front_matter", "format_front_matter", "toolkit_root", "starter_dir",
    "examples_dir", "list_examples",
]

EVENT_FILE = "event.json"
TEAMS_FILE = "teams.json"
BRACKET_FILE = "bracket.json"
GALLERY_FILE = "gallery.json"
PRIVATE_FILE = "private/certification.json"
SCHEDULE_FILE = "schedule.csv"
BANNER_FILE = "images/banner.png"
PAGES_DIR = "pages"


@dataclass
class Page:
    """One file of the event's pages/ folder."""

    name: str               # file stem, e.g. "faq" -> faq.html
    title: str
    short_title: str
    section: str
    toc: bool
    numbered_headings: bool
    body: str               # Markdown, placeholders not yet expanded
    path: Path


@dataclass
class Event:
    dir: Path
    settings: dict          # event.json with schema defaults applied
    teams: list[dict]       # teams.json "teams"
    bracket: dict | None
    gallery: dict | None
    pages: list[Page]
    private: dict | None    # private/certification.json
    # Modification time of each file when it was loaded, keyed by its path relative
    # to the event folder ("event.json", "pages/faq.md"). Pass it back to a save
    # function as expected_mtime.
    mtimes: dict[str, float] = field(default_factory=dict)

    def path(self, relative: str) -> Path:
        """A path inside the event folder. Raises ValueError for one that leaves it."""
        return _inside(self.dir, relative)

    def page(self, name: str) -> Page | None:
        return next((p for p in self.pages if p.name == name), None)

    def team_names(self) -> dict[str, str]:
        """Team id -> team name."""
        return {t.get("id", ""): t.get("name", "") for t in self.teams if isinstance(t, dict)}


class ChangedOnDisk(Exception):
    """The file changed on disk since it was loaded; it was not overwritten."""

    def __init__(self, path: Path, message: str | None = None):
        self.path = Path(path)
        super().__init__(message or f"{self.path} changed on disk since it was loaded; not overwritten")


class EventError(Exception):
    """An event folder or one of its files cannot be read."""


class UnknownPlaceholder(ValueError):
    """Text uses a {{ name }} that is not one of the placeholders."""

    def __init__(self, name: str):
        self.name = name
        known = ", ".join(schema.PLACEHOLDERS)
        super().__init__(f"unknown placeholder {{{{ {name} }}}} (known: {known})")


# ---------------------------------------------------------------------------
# Locations of the toolkit's own folders
# ---------------------------------------------------------------------------

def toolkit_root() -> Path:
    """The root of the toolkit repository (holds starter/ and examples/)."""
    return Path(__file__).resolve().parents[2]


def starter_dir() -> Path:
    return toolkit_root() / "starter"


def examples_dir() -> Path:
    return toolkit_root() / "examples"


def list_examples() -> list[str]:
    d = examples_dir()
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if (p / EVENT_FILE).is_file())


def _inside(base: Path, relative: str | Path) -> Path:
    rel = str(relative)
    if os.path.isabs(rel) or re.match(r"^[A-Za-z]:", rel):
        raise ValueError(f"{rel!r} is not a path relative to the event folder")
    base = Path(base)
    target = Path(os.path.normpath(base / rel))
    if target != base and base not in target.parents:
        raise ValueError(f"{rel!r} leaves the event folder")
    return target


# ---------------------------------------------------------------------------
# Front matter
# ---------------------------------------------------------------------------

def parse_front_matter(text: str, where: str = "") -> tuple[dict, str, list[Problem]]:
    """Split a page into (front matter, body, problems).

    Front matter is a block of `key: value` lines between two `---` lines at the top.
    `true` and `false` become booleans; surrounding quotes are removed.
    """
    text = text.replace("\r\n", "\n").lstrip("﻿")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, text, [Problem("error", where, "no front matter: the page must start with a "
                                  "--- line, then key: value lines, then another --- line")]
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}, text, [Problem("error", where, "the front matter has no closing --- line")]
    meta: dict = {}
    problems: list[Problem] = []
    for n, line in enumerate(lines[1:end], start=2):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        key, sep, value = s.partition(":")
        key, value = key.strip(), value.strip()
        if not sep or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            problems.append(Problem("error", where, f"front matter line {n} is not key: value"))
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif value.lower() in ("true", "false"):
            value = value.lower() == "true"
        if key in meta:
            problems.append(Problem("error", where, f"front matter key {key!r} appears twice"))
        meta[key] = value
    body = "\n".join(lines[end + 1:]).lstrip("\n")
    return meta, body, problems


def format_front_matter(meta: dict) -> str:
    """The front matter block for meta, in the order given."""
    out = ["---"]
    for key, value in meta.items():
        if isinstance(value, bool):
            value = "true" if value else "false"
        out.append(f"{key}: {value}")
    out.append("---")
    return "\n".join(out) + "\n"


def _page_from(path: Path, text: str) -> Page:
    meta, body, _ = parse_front_matter(text)
    title = meta.get("title", "")
    title = title if isinstance(title, str) else str(title)
    short = meta.get("short_title") or title
    section = meta.get("section") or schema.PAGE_KEYS["section"][1]
    return Page(
        name=path.stem,
        title=title,
        short_title=short if isinstance(short, str) else str(short),
        section=section if isinstance(section, str) else str(section),
        toc=meta.get("toc") is True,
        numbered_headings=meta.get("numbered_headings") is True,
        body=body,
        path=path,
    )


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def _read_json(path: Path, label: str):
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise EventError(f"{label}: cannot read ({e.strerror or e})") from e
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise EventError(f"{label}: not valid JSON (line {e.lineno}, column {e.colno}: {e.msg})") from e


def load_event(event_dir) -> Event:
    """Read an event folder. Raises EventError when a file is unreadable.

    A folder without event.json loads only when it has a bracket.json (a race with no
    website, e.g. a class race): its settings are then the defaults, and "event.json"
    is missing from Event.mtimes. Any other folder without event.json is an error.
    """
    d = Path(event_dir).resolve()
    event_file = d / EVENT_FILE
    if not event_file.is_file() and not (d / BRACKET_FILE).is_file():
        raise EventError(f"{d} is not an event folder: it has no {EVENT_FILE}")
    mtimes: dict[str, float] = {}

    def optional(rel: str):
        p = d / rel
        if not p.is_file():
            return None
        mtimes[rel] = p.stat().st_mtime
        return _read_json(p, rel)

    raw = optional(EVENT_FILE) if event_file.is_file() else {}
    if not isinstance(raw, dict):
        raise EventError(f"{EVENT_FILE}: must hold one JSON object")
    teams_data = optional(TEAMS_FILE)
    if teams_data is None:
        teams = []
    elif isinstance(teams_data, dict) and isinstance(teams_data.get("teams", []), list):
        teams = teams_data.get("teams", [])
    else:
        raise EventError(f'{TEAMS_FILE}: must be an object with a "teams" list')
    bracket = optional(BRACKET_FILE)
    gallery = optional(GALLERY_FILE)
    private = optional(PRIVATE_FILE)

    pages = []
    pages_dir = d / PAGES_DIR
    if pages_dir.is_dir():
        for p in sorted(pages_dir.glob("*.md")):
            rel = f"{PAGES_DIR}/{p.name}"
            mtimes[rel] = p.stat().st_mtime
            try:
                pages.append(_page_from(p, p.read_text(encoding="utf-8")))
            except (OSError, UnicodeDecodeError) as e:
                raise EventError(f"{rel}: cannot read ({e})") from e

    return Event(
        dir=d,
        settings=schema.apply_defaults(raw),
        teams=teams,
        bracket=bracket if isinstance(bracket, dict) else None,
        gallery=gallery if isinstance(gallery, dict) else None,
        pages=pages,
        private=private if isinstance(private, dict) else None,
        mtimes=mtimes,
    )


# ---------------------------------------------------------------------------
# Placeholders
# ---------------------------------------------------------------------------

_PLACEHOLDER_RE = re.compile(r"\{\{\s*(.*?)\s*\}\}")
_LIQUID_TAG_RE = re.compile(r"\{%.*?%\}", re.S)
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_INLINE_CODE_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.S)


def _prose_segments(text: str) -> list[tuple[bool, str]]:
    """Split Markdown into (is_code, text) pieces; fenced blocks and code spans are code."""
    pieces: list[tuple[bool, str]] = []
    prose: list[str] = []
    fence: str | None = None
    code: list[str] = []
    for line in text.splitlines(keepends=True):
        if fence is None:
            m = _FENCE_OPEN_RE.match(line)
            if m:
                if prose:
                    pieces.append((False, "".join(prose)))
                    prose = []
                fence = m.group(1)
                code = [line]
            else:
                prose.append(line)
        else:
            code.append(line)
            m = re.match(r"^ {0,3}(`{3,}|~{3,})\s*$", line)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                pieces.append((True, "".join(code)))
                fence, code = None, []
    if code:
        pieces.append((True, "".join(code)))
    if prose:
        pieces.append((False, "".join(prose)))

    out: list[tuple[bool, str]] = []
    for is_code, piece in pieces:
        if is_code:
            out.append((True, piece))
            continue
        pos = 0
        for m in _INLINE_CODE_RE.finditer(piece):
            out.append((False, piece[pos:m.start()]))
            out.append((True, m.group(0)))
            pos = m.end()
        out.append((False, piece[pos:]))
    return out


def placeholders(event: Event) -> dict[str, str]:
    """Placeholder name -> its value for this event, e.g. {"conference": "IROS 2026", ...}."""
    ev = event.settings.get("event", {}) if isinstance(event.settings, dict) else {}
    if not isinstance(ev, dict):
        ev = {}

    def s(key: str) -> str:
        v = ev.get(key, "")
        return "" if v is None else str(v)

    year = s("year")
    return {
        "conference": f"{s('conference_name')} {year}".strip(),
        "conference_full": f"{year} {s('conference_full_name')}".strip(),
        "year": year,
        "race_number": s("race_number"),
        "venue": s("venue_name"),
        "contact_email": s("contact_email"),
    }


def expand(text: str, event: Event) -> str:
    """Replace every {{ name }} outside code. Raises UnknownPlaceholder on an unknown name."""
    values = placeholders(event)

    def repl(m: re.Match) -> str:
        name = m.group(1)
        if name not in values:
            raise UnknownPlaceholder(name)
        return values[name]

    return "".join(
        piece if is_code else _PLACEHOLDER_RE.sub(repl, piece)
        for is_code, piece in _prose_segments(text or "")
    )


def text_problems(text: str, where: str) -> list[Problem]:
    """Unknown placeholders and leftover Liquid tags in event-written Markdown."""
    problems = []
    for is_code, piece in _prose_segments(text or ""):
        if is_code:
            continue
        for m in _PLACEHOLDER_RE.finditer(piece):
            if m.group(1) not in schema.PLACEHOLDERS:
                problems.append(Problem("error", where, str(UnknownPlaceholder(m.group(1)))))
        for m in _LIQUID_TAG_RE.finditer(piece):
            tag = re.sub(r"\s+", " ", m.group(0))[:60]
            problems.append(Problem("error", where, f"{tag} is a Jekyll tag, which is not "
                                    "interpreted; use a placeholder or a plain relative link"))
        if re.search(r"^\{:toc\}\s*$", piece, re.M):
            problems.append(Problem("error", where, "{:toc} is not interpreted; write a line "
                                    "holding only [[toc]] and set toc: true"))
    return problems


# ---------------------------------------------------------------------------
# Checking
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _check_file_ref(d: Path, value, where: str, problems: list[Problem]) -> None:
    if not isinstance(value, str) or not value or schema.path_problem(value):
        return  # wrong types and bad paths are reported by schema.validate
    if not (d / value).is_file():
        problems.append(Problem("error", where, f"file not found: {value}"))


def _check_teams(data, problems: list[Problem]) -> set[str]:
    where = TEAMS_FILE
    if not isinstance(data, dict) or not isinstance(data.get("teams"), list):
        problems.append(Problem("error", where, 'must be an object with a "teams" list'))
        return set()
    for k in data:
        if k != "teams":
            problems.append(Problem("error", f"{where}: {k}", "unknown key"))
    ids: set[str] = set()
    for n, team in enumerate(data["teams"]):
        at = f"{where}: teams[{n}]"
        if not isinstance(team, dict):
            problems.append(Problem("error", at, "must be an object"))
            continue
        for k in team:
            if k not in schema.TEAM_KEYS:
                problems.append(Problem("error", f"{at}.{k}", "unknown key"))
        tid = team.get("id")
        if not isinstance(tid, str) or not tid.strip():
            problems.append(Problem("error", f"{at}.id", "every team needs an id"))
        elif tid in ids:
            problems.append(Problem("error", f"{at}.id", f"id {tid!r} is used twice"))
        else:
            ids.add(tid)
        for k in ("name", "affiliation"):
            if k in team and not isinstance(team[k], str):
                problems.append(Problem("error", f"{at}.{k}", "must be text"))
        if not isinstance(team.get("name"), str) or not team.get("name", "").strip():
            problems.append(Problem("error", f"{at}.name", "every team needs a name"))
        members = team.get("members", [])
        if not isinstance(members, list) or not all(isinstance(m, str) for m in members):
            problems.append(Problem("error", f"{at}.members", "must be a list of names"))
        elif any(_EMAIL_RE.search(m) for m in members):
            problems.append(Problem("error", f"{at}.members", "holds an email address; "
                                    "teams.json is public, emails belong in private/"))
    return ids


def _check_bracket(data, team_ids: set[str], problems: list[Problem]) -> None:
    where = BRACKET_FILE
    if not isinstance(data, dict):
        problems.append(Problem("error", where, "must be one JSON object"))
        return

    def err(at: str, msg: str) -> None:
        problems.append(Problem("error", f"{where}: {at}", msg))

    def known_team(tid, at: str) -> None:
        if not isinstance(tid, str):
            err(at, "must be a team id (text)")
        elif tid not in team_ids:
            err(at, f"unknown team id {tid!r} (not in teams.json)")

    for k in data:
        if k not in schema.BRACKET_KEYS:
            err(k, "unknown key")
    for key, allowed in (("format", schema.BRACKET_FORMAT_KEYS),
                         ("timing", schema.BRACKET_TIMING_KEYS),
                         ("results_source", schema.BRACKET_SOURCE_KEYS)):
        if key not in data:
            continue
        if not isinstance(data[key], dict):
            err(key, "must be an object")
            continue
        for k in data[key]:
            if k not in allowed:
                err(f"{key}.{k}", "unknown key")
    if "title" in data and not isinstance(data["title"], str):
        err("title", "must be text")
    if "structure" in data and data["structure"] is not None and not isinstance(data["structure"], str):
        err("structure", "must be text or null")
    if "order" in data and data["order"] is not None and not (
            isinstance(data["order"], list) and all(isinstance(x, str) for x in data["order"])):
        err("order", "must be a list of race ids or null")
    fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
    for k in ("cars", "lfHeats", "gfHeats"):
        if k in fmt and (isinstance(fmt[k], bool) or not isinstance(fmt[k], int)):
            err(f"format.{k}", "must be a whole number")
    if "uneven" in fmt and fmt["uneven"] not in ("topup", "bye"):
        err("format.uneven", "must be topup or bye")
    if "points" in fmt and not (isinstance(fmt["points"], list) and all(
            isinstance(p, (int, float)) and not isinstance(p, bool) for p in fmt["points"])):
        err("format.points", "must be a list of numbers")

    seeds = data.get("seeds", [])
    if not isinstance(seeds, list):
        err("seeds", "must be a list of team ids")
    else:
        seen = set()
        for n, tid in enumerate(seeds):
            known_team(tid, f"seeds[{n}]")
            if isinstance(tid, str):
                if tid in seen:
                    err(f"seeds[{n}]", f"team {tid!r} is seeded twice")
                seen.add(tid)
    scores = data.get("scores", {})
    if not isinstance(scores, dict):
        err("scores", "must be an object (team id -> score)")
    else:
        for tid in scores:
            known_team(tid, f"scores.{tid}")
    results = data.get("results", {})
    if not isinstance(results, dict):
        err("results", "must be an object (race id -> heats)")
        return
    for rid, heats in results.items():
        if not isinstance(heats, list):
            err(f"results.{rid}", "must be a list of heats")
            continue
        for h, heat in enumerate(heats):
            at = f"results.{rid}[{h}]"
            if not isinstance(heat, list):
                err(at, "must be a list of team ids in finishing order")
                continue
            for n, tid in enumerate(heat):
                known_team(tid, f"{at}[{n}]")
            names = [t for t in heat if isinstance(t, str)]
            if len(set(names)) != len(names):
                err(at, "names a team twice")


def _check_gallery(d: Path, data, problems: list[Problem]) -> None:
    where = GALLERY_FILE
    if not isinstance(data, dict):
        problems.append(Problem("error", where, "must be one JSON object"))
        return
    for k in data:
        if k not in schema.GALLERY_KEYS:
            problems.append(Problem("error", f"{where}: {k}", "unknown key"))
    for key, folder, pattern in (("photos", "images/gallery/thumbs", "{file}"),
                                 ("videos", "images/gallery/video", "{stem}_poster.jpg")):
        items = data.get(key, [])
        if items is None:
            continue
        if not isinstance(items, list):
            problems.append(Problem("error", f"{where}: {key}", "must be a list"))
            continue
        for n, item in enumerate(items):
            if not isinstance(item, dict) or not item.get("file"):
                problems.append(Problem("error", f"{where}: {key}[{n}]", "needs a file"))
                continue
            if key == "videos" and not item.get("stem"):
                problems.append(Problem("error", f"{where}: {key}[{n}]", "needs a stem"))
                continue
            names = [pattern.format(**{k: item.get(k, "") for k in ("file", "stem")})]
            if key == "videos":
                names.append(f"{item['stem']}_preview.mp4")
            for name in names:
                if not (d / folder / name).is_file():
                    problems.append(Problem("warning", f"{where}: {key}[{n}]",
                                            f"{folder}/{name} not found"))


def _check_schedule(d: Path, problems: list[Problem]) -> None:
    p = d / SCHEDULE_FILE
    if not p.is_file():
        return
    try:
        with open(p, newline="", encoding="utf-8-sig") as f:
            header = next(csv.reader(f), [])
    except (OSError, UnicodeDecodeError) as e:
        problems.append(Problem("error", SCHEDULE_FILE, f"cannot read ({e})"))
        return
    header = [h.strip() for h in header]
    missing = [c for c in schema.SCHEDULE_COLUMNS if c not in header]
    if missing:
        problems.append(Problem("error", SCHEDULE_FILE, "header lacks the columns "
                                + ", ".join(missing) + " (expected: "
                                + ",".join(schema.SCHEDULE_COLUMNS) + ")"))


def _check_settings_files(d: Path, settings: dict, problems: list[Problem]) -> None:
    """Files that settings point to, and the event-written Markdown in the settings."""
    ev = settings.get("event", {}) if isinstance(settings.get("event"), dict) else {}
    _check_file_ref(d, ev.get("conference_logo"), f"{EVENT_FILE}: event.conference_logo", problems)
    for f in schema.FIELDS:
        if f.type == "markdown":
            value = schema._get_path(settings, f.key)
            if isinstance(value, str):
                problems += text_problems(value, f"{EVENT_FILE}: {f.key}")
        if f.type != "list" or not any(i.type == "path" for i in f.item):
            continue
        items = schema._get_path(settings, f.key)
        if not isinstance(items, list):
            continue
        for n, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            for i in f.item:
                if i.type == "path":
                    _check_file_ref(d, item.get(i.key), f"{EVENT_FILE}: {f.key}[{n}].{i.key}", problems)


def _check_pages(d: Path, problems: list[Problem]) -> None:
    pages_dir = d / PAGES_DIR
    if not pages_dir.is_dir():
        return
    for p in sorted(pages_dir.iterdir()):
        rel = f"{PAGES_DIR}/{p.name}"
        if p.name.startswith("."):
            continue
        if p.suffix != ".md" or not p.is_file():
            problems.append(Problem("warning", rel, "ignored: pages are .md files"))
            continue
        if p.stem in schema.TOOLKIT_PAGES:
            problems.append(Problem("error", rel, f"{p.stem}.html is a page of the toolkit; "
                                    "rename this page"))
        if not re.match(r"^[A-Za-z0-9_-]+$", p.stem):
            problems.append(Problem("warning", rel, "use only letters, digits, - and _ in "
                                    "page file names (they become addresses)"))
        try:
            text = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            problems.append(Problem("error", rel, f"cannot read ({e})"))
            continue
        meta, body, fm_problems = parse_front_matter(text, rel)
        problems += fm_problems
        if meta or not fm_problems:
            problems += schema.validate_front_matter(meta, rel)
        problems += text_problems(body, rel)
        has_marker = any(not code and re.search(r"^\[\[toc\]\]\s*$", piece, re.M)
                         for code, piece in _prose_segments(body))
        if meta.get("toc") is True and not has_marker:
            problems.append(Problem("warning", rel, "toc: true but no line holds only [[toc]]"))
        if has_marker and meta.get("toc") is not True:
            problems.append(Problem("warning", rel, "has a [[toc]] line but not toc: true"))


def check(event_dir) -> list[Problem]:
    """Validate an event folder; returns every problem found (never raises for bad content)."""
    d = Path(event_dir).resolve()
    if not d.is_dir():
        return [Problem("error", str(event_dir), "is not a folder")]
    problems: list[Problem] = []

    def read(rel: str):
        p = d / rel
        if not p.is_file():
            return None, False
        try:
            return _read_json(p, rel), True
        except EventError as e:
            problems.append(Problem("error", rel, str(e).split(": ", 1)[-1]))
            return None, False

    raw, ok = read(EVENT_FILE)
    if not ok:
        if (d / EVENT_FILE).is_file():
            return problems  # unreadable; reported by read()
        if not (d / BRACKET_FILE).is_file():
            problems.append(Problem("error", EVENT_FILE, "missing: this is not an event folder"))
            return problems
        problems.append(Problem("warning", EVENT_FILE, "missing: only the bracket tools can "
                                "use this folder (no site can be built)"))
        settings = None
    else:
        problems += schema.validate(raw)
        settings = schema.apply_defaults(raw) if isinstance(raw, dict) else schema.defaults()
        _check_settings_files(d, settings, problems)

    # Teams, bracket, gallery, private
    teams_data, ok = read(TEAMS_FILE)
    team_ids: set[str] = set()
    if ok:
        team_ids = _check_teams(teams_data, problems)
    elif not (d / TEAMS_FILE).exists():
        problems.append(Problem("warning", TEAMS_FILE, "missing: the event has no teams yet"))
    bracket, ok = read(BRACKET_FILE)
    if ok:
        _check_bracket(bracket, team_ids, problems)
    gallery, ok = read(GALLERY_FILE)
    if ok:
        _check_gallery(d, gallery, problems)
    private, ok = read(PRIVATE_FILE)
    if ok and not isinstance(private, dict):
        problems.append(Problem("error", PRIVATE_FILE, "must be one JSON object"))
    if settings is None:
        return problems

    groups = schema._get_path(settings, "schedule.groups")
    if isinstance(groups, dict) and (d / TEAMS_FILE).is_file():
        for tid in groups:
            if tid not in team_ids:
                problems.append(Problem("warning", f"{EVENT_FILE}: schedule.groups.{tid}",
                                        "not a team id in teams.json"))
    _check_schedule(d, problems)
    _check_pages(d, problems)
    if not (d / BANNER_FILE).is_file():
        problems.append(Problem("warning", BANNER_FILE, "missing: the site has no banner "
                                "(`event-tools banner` composes one)"))
    return problems


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------

def _atomic_write(path: Path, text: str, expected_mtime: float | None, private: bool = False) -> float:
    if expected_mtime is not None:
        try:
            current = path.stat().st_mtime
        except FileNotFoundError:
            raise ChangedOnDisk(path, f"{path} was removed since it was loaded; not written") from None
        if current != expected_mtime:
            raise ChangedOnDisk(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = path.stat().st_mode & 0o777
    except FileNotFoundError:
        mode = 0o600 if private else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    return path.stat().st_mtime


def dump_json(data) -> str:
    """The text every event JSON file is written with.

    Indented by two spaces, except that a list holding no objects or lists stays on one
    line (a heat's finishing order, a team's members), which keeps the files readable.
    """
    def enc(value, pad: str) -> str:
        inner = pad + "  "
        if isinstance(value, dict) and value:
            items = [f"{inner}{json.dumps(str(k), ensure_ascii=False)}: {enc(v, inner)}"
                     for k, v in value.items()]
            return "{\n" + ",\n".join(items) + "\n" + pad + "}"
        if isinstance(value, list) and value and any(isinstance(v, (dict, list)) for v in value):
            return "[\n" + ",\n".join(inner + enc(v, inner) for v in value) + "\n" + pad + "]"
        return json.dumps(value, ensure_ascii=False)

    return enc(data, "") + "\n"


def save_settings(event_dir, settings: dict, expected_mtime: float | None = None) -> float:
    """Write event.json. Returns its new modification time."""
    return _atomic_write(Path(event_dir) / EVENT_FILE, dump_json(settings), expected_mtime)


def save_teams(event_dir, teams: list[dict], expected_mtime=None) -> float:
    """Write teams.json as {"teams": teams}. Returns its new modification time."""
    return _atomic_write(Path(event_dir) / TEAMS_FILE, dump_json({"teams": teams}), expected_mtime)


def save_bracket(event_dir, bracket: dict, expected_mtime=None) -> float:
    return _atomic_write(Path(event_dir) / BRACKET_FILE, dump_json(bracket), expected_mtime)


def save_gallery(event_dir, gallery: dict, expected_mtime=None) -> float:
    return _atomic_write(Path(event_dir) / GALLERY_FILE, dump_json(gallery), expected_mtime)


def save_private(event_dir, private: dict, expected_mtime=None) -> float:
    """Write private/certification.json (created readable by the owner only)."""
    return _atomic_write(Path(event_dir) / PRIVATE_FILE, dump_json(private), expected_mtime,
                         private=True)


def save_page(event_dir, name: str, meta: dict, body: str, expected_mtime=None) -> float:
    """Write pages/<name>.md from its front matter and Markdown body."""
    if not re.match(r"^[A-Za-z0-9_-]+$", name):
        raise ValueError(f"{name!r} is not a page name (letters, digits, - and _)")
    text = format_front_matter(meta) + "\n" + body.lstrip("\n")
    if not text.endswith("\n"):
        text += "\n"
    return _atomic_write(Path(event_dir) / PAGES_DIR / f"{name}.md", text, expected_mtime)


# ---------------------------------------------------------------------------
# New event
# ---------------------------------------------------------------------------

# Files of the starter that every event folder gets, also one made from an example.
SCAFFOLD = (".gitignore", "event-tools", "event-tools.cmd")


def new_event(target_dir, from_example: str | None = None) -> Path:
    """Copy starter/ (or examples/<from_example>/) into a new event folder.

    The target must not exist or be empty. An example's domain is cleared, so the new
    event never publishes under another event's address.
    """
    if from_example is None:
        source = starter_dir()
    else:
        source = examples_dir() / from_example
        if not (source / EVENT_FILE).is_file():
            available = ", ".join(list_examples()) or "none"
            raise ValueError(f"no example named {from_example!r} (available: {available})")
    if not (source / EVENT_FILE).is_file():
        raise EventError(f"{source} is missing; the toolkit is incomplete")
    target = Path(target_dir)
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise FileExistsError(f"{target} already exists and is not empty")
    shutil.copytree(source, target, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("docs", "private", "__pycache__", ".DS_Store"))
    for name in SCAFFOLD:
        src = starter_dir() / name
        if not (target / name).exists() and src.is_file():
            shutil.copy2(src, target / name)
    if from_example is not None:
        settings = _read_json(target / EVENT_FILE, EVENT_FILE)
        if isinstance(settings.get("event"), dict) and settings["event"].get("domain"):
            settings["event"]["domain"] = ""
            save_settings(target, settings)
    return target.resolve()
