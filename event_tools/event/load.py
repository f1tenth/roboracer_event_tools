"""Read, validate and write an event folder.

Every tool goes through this module to read an event (`load_event`) and to write one
of its files (`save_settings`, `save_teams`, ...). Writes are atomic: the new content
goes to a temporary file in the same folder, which then replaces the old file. A save
given the modification time the caller loaded (`expected_mtime`) refuses to overwrite
a file that changed since, raising `ChangedOnDisk`.
"""

from __future__ import annotations

import csv
import html
import json
import os
import re
import shutil
import stat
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
    "examples_dir", "list_examples", "markdown_placeholders", "expand_markdown_tokens",
    "symbolic_links", "page_files", "InsideToolkit", "refuse_inside_toolkit",
]

EVENT_FILE = "event.json"
TEAMS_FILE = "teams.json"
BRACKET_FILE = "bracket.json"
GALLERY_FILE = "gallery.json"
PRIVATE_FILE = "private/certification.json"
SCHEDULE_FILE = "schedule.csv"
# The photo behind the home page's hero, in the order they are looked for.
BANNER_FILES = ("images/banner.jpg", "images/banner.png")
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
    # Why private/certification.json could not be read (then `private` is None): a
    # broken private file never stops the public data from loading. `check` reports it.
    private_error: str | None = None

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


class InsideToolkit(ValueError):
    """A command was asked to write inside the toolkit repository, which using the toolkit
    never changes (`refuse_inside_toolkit`)."""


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


# What every refusal to write into the toolkit suggests instead.
NEW_FROM_EXAMPLE = "event-tools new my-event --from iros2026"


def refuse_inside_toolkit(path, what: str = "the folder", *, holding: bool = False,
                          toolkit=None) -> None:
    """Raise InsideToolkit when path, which a command is about to write, lies inside the
    toolkit repository; with holding, also when path holds the toolkit (a folder whose
    content a command replaces as a whole).

    Every command that writes calls this before writing anything, so all of them refuse
    with the same message and point to the same way out. Symbolic links are resolved.
    what names the path in the message ("the event folder"). toolkit: the toolkit's root,
    `toolkit_root()` when None.
    """
    root = Path(os.path.realpath(toolkit if toolkit is not None else toolkit_root()))
    real = Path(os.path.realpath(path))
    if real == root or root in real.parents:
        where = "is inside"
    elif holding and real in root.parents:
        where = "holds"
    else:
        return
    raise InsideToolkit(f"{what} {real} {where} the toolkit ({root}), and using the toolkit never "
                        "writes into it. Work in an event folder of your own; to start from the "
                        f"bundled example: {NEW_FROM_EXAMPLE}")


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

class _NonFinite(ValueError):
    pass


def _refuse_constant(token: str):
    raise _NonFinite(token)


def _read_json(path: Path, label: str):
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise EventError(f"{label}: cannot read ({e.strerror or e})") from e
    try:
        return json.loads(text, parse_constant=_refuse_constant)
    except _NonFinite as e:
        raise EventError(f"{label}: {e} is not allowed in an event file (strict JSON has no "
                         "NaN or Infinity); write a number or null") from None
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
    private_error = None
    try:
        private = optional(PRIVATE_FILE)
    except EventError as e:
        private, private_error = None, str(e)
    if private is not None and not isinstance(private, dict):
        private, private_error = None, f"{PRIVATE_FILE}: must hold one JSON object"

    pages = []
    for p in page_files(d):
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
        private_error=private_error,
    )


def _is_regular_file(path: Path) -> bool:
    """A regular file itself, not a symbolic link (to anything) nor a folder."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def page_files(event_dir) -> list[Path]:
    """The page files of pages/: names ending in .md that do not start with a dot, and
    that are regular files. A linked pages/ folder, linked files, hidden files (editor
    drafts and locks, macOS metadata) and folders are left out."""
    pages_dir = Path(event_dir) / PAGES_DIR
    if pages_dir.is_symlink() or not pages_dir.is_dir():
        return []
    return [p for p in sorted(pages_dir.iterdir())
            if p.suffix == ".md" and not p.name.startswith(".") and _is_regular_file(p)]


# Files the site is made from: their content is published, so they are never read
# through a symbolic link by the site builder.
DATA_FILES = (EVENT_FILE, TEAMS_FILE, BRACKET_FILE, GALLERY_FILE, SCHEDULE_FILE)
LINK_CHECKED_FOLDERS = ("images", "maps", PAGES_DIR)


def symbolic_links(event_dir) -> list[str]:
    """Event-relative paths of the symbolic links the tools refuse to follow: the data
    files, the folders images/, maps/ and pages/ themselves, and anything inside them.
    A linked folder is listed once; nothing inside it is looked at. Hidden names (which
    are never published) are left out."""
    d = Path(event_dir)
    found = [name for name in DATA_FILES if (d / name).is_symlink()]
    for folder in LINK_CHECKED_FOLDERS:
        top = d / folder
        if top.is_symlink():
            found.append(folder)
            continue
        if not top.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(top):  # never follows links
            base = Path(dirpath)
            dirnames[:] = [n for n in dirnames if not n.startswith(".")]
            for name in sorted(dirnames + filenames):
                if not name.startswith(".") and (base / name).is_symlink():
                    found.append((base / name).relative_to(d).as_posix())
    return found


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
    """Replace every {{ name }} in plain text, such as a page title.

    The text is not read as Markdown: code spans are not special here. Markdown is
    expanded on its parsed form instead (`expand_markdown_tokens`, which the site builder
    uses), where code stays as written. Raises UnknownPlaceholder on an unknown name.
    """
    values = placeholders(event)

    def repl(m: re.Match) -> str:
        name = m.group(1)
        if name not in values:
            raise UnknownPlaceholder(name)
        return values[name]

    return _PLACEHOLDER_RE.sub(repl, text or "")


# A placeholder inside a link address, where the Markdown parser has percent-encoded
# the braces and spaces.
_URL_PLACEHOLDER_RE = re.compile(r"(?:\{\{|%7B%7B)(?:\s|%20)*(.*?)(?:\s|%20)*(?:\}\}|%7D%7D)", re.I)
_MARKDOWN = None


def _markdown_parser():
    """A Markdown parser that splits text into the same tokens as the site's renderer."""
    global _MARKDOWN
    if _MARKDOWN is None:
        from markdown_it import MarkdownIt
        _MARKDOWN = MarkdownIt("gfm-like", {"html": True, "linkify": False}).disable("linkify")
    return _MARKDOWN


def _joined_text(children: list) -> list:
    """Adjacent text tokens merged into one, so a placeholder is never split."""
    out = []
    for tok in children:
        if tok.type == "text" and out and out[-1].type == "text":
            out[-1].content += tok.content
        else:
            out.append(tok)
    return out


def _walk_prose(tokens: list, fn) -> None:
    """Call fn(text, kind) on every piece of prose of a markdown-it token stream and
    store what it returns. Code spans and code blocks are never visited.

    kind is "text" (a text node or a title), "html" (raw HTML) or "url" (a link or
    image address, percent-encoded by the parser).
    """
    def inline(children: list) -> list:
        children = _joined_text(children)
        for tok in children:
            if tok.type == "text":
                tok.content = fn(tok.content, "text")
            elif tok.type == "html_inline":
                tok.content = fn(tok.content, "html")
            elif tok.type in ("link_open", "image"):
                for attr, kind in (("href", "url"), ("src", "url"), ("title", "text")):
                    value = tok.attrGet(attr)
                    if isinstance(value, str):
                        tok.attrSet(attr, fn(value, kind))
                if tok.children:
                    tok.children = inline(tok.children)
        return children

    for tok in tokens:
        if tok.type == "inline" and tok.children is not None:
            tok.children = inline(tok.children)
        elif tok.type == "html_block":
            tok.content = fn(tok.content, "html")


def expand_markdown_tokens(tokens: list, values: dict[str, str]) -> None:
    """Expand placeholders in a parsed Markdown token stream, as plain text.

    Values are inserted as text: the renderer escapes them in text and attributes, they
    are HTML-escaped inside raw HTML and percent-encoded inside addresses. Code is left
    as written, and so are unknown names (`markdown_placeholders` finds them).
    """
    from markdown_it.common.normalize_url import normalizeLink

    def fn(text: str, kind: str) -> str:
        def repl(m: re.Match) -> str:
            name = m.group(1)
            if name not in values:
                return m.group(0)
            value = values[name]
            if kind == "html":
                return html.escape(value, quote=True)
            return normalizeLink(value) if kind == "url" else value
        return (_URL_PLACEHOLDER_RE if kind == "url" else _PLACEHOLDER_RE).sub(repl, text)

    _walk_prose(tokens, fn)


def _prose_pieces(text: str) -> tuple[list[tuple[str, str]], list]:
    """([(piece, kind), ...], tokens) of Markdown, code left out."""
    tokens = _markdown_parser().parse(text or "")
    pieces: list[tuple[str, str]] = []

    def fn(piece: str, kind: str) -> str:
        pieces.append((piece, kind))
        return piece

    _walk_prose(tokens, fn)
    return pieces, tokens


def markdown_placeholders(text: str) -> list[str]:
    """Names of the placeholders in Markdown, in order, as the site builder finds them:
    in text, raw HTML and link addresses, never in code."""
    pieces, _ = _prose_pieces(text)
    return [m.group(1) for piece, kind in pieces
            for m in (_URL_PLACEHOLDER_RE if kind == "url" else _PLACEHOLDER_RE).finditer(piece)]


def has_toc_marker(text: str) -> bool:
    """True when a paragraph of the Markdown holds only [[toc]] (where the contents go)."""
    tokens = _markdown_parser().parse(text or "")
    return any(tok.type == "paragraph_open" and i + 1 < len(tokens)
               and tokens[i + 1].content.strip() == "[[toc]]" for i, tok in enumerate(tokens))


def text_problems(text: str, where: str) -> list[Problem]:
    """Unknown placeholders and leftover Liquid tags in event-written Markdown."""
    problems = []
    pieces, tokens = _prose_pieces(text)
    for name in markdown_placeholders(text):
        if name not in schema.PLACEHOLDERS:
            problems.append(Problem("error", where, str(UnknownPlaceholder(name))))
    for piece, _kind in pieces:
        for m in _LIQUID_TAG_RE.finditer(piece):
            tag = re.sub(r"\s+", " ", m.group(0))[:60]
            problems.append(Problem("error", where, f"{tag} is a Jekyll tag, which is not "
                                    "interpreted; use a placeholder or a plain relative link"))
    if any(tok.type == "inline" and re.search(r"^\{:toc\}\s*$", tok.content, re.M) for tok in tokens):
        problems.append(Problem("error", where, "{:toc} is not interpreted; write a line "
                                "holding only [[toc]] and set toc: true"))
    return problems


def plain_text_problems(text: str, where: str) -> list[Problem]:
    """Unknown placeholders in plain text such as a page title."""
    return [Problem("error", where, str(UnknownPlaceholder(m.group(1))))
            for m in _PLACEHOLDER_RE.finditer(text or "") if m.group(1) not in schema.PLACEHOLDERS]


# ---------------------------------------------------------------------------
# Checking
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _check_file_ref(d: Path, value, where: str, problems: list[Problem]) -> None:
    if not isinstance(value, str) or not value or schema.path_problem(value):
        return  # wrong types and bad paths are reported by schema.validate
    why = schema.published_path_problem(value)
    if why:
        problems.append(Problem("error", where, f"{value} {why}"))
    elif not (d / value).is_file():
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
    source = data.get("results_source") if isinstance(data.get("results_source"), dict) else {}
    if "refresh_seconds" in source:
        lo, hi = schema.REFRESH_SECONDS_RANGE
        value = source["refresh_seconds"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
            err("results_source.refresh_seconds", f"must be a number of seconds from {lo} to {hi}")
    if "sheet_names" in source:
        names = source["sheet_names"]
        if not isinstance(names, dict):
            err("results_source.sheet_names", "must be an object (team name in the sheet -> team id)")
        else:
            for name, tid in names.items():
                if not isinstance(name, str) or not name.strip():
                    err("results_source.sheet_names", "every key must be a team name (text)")
                else:
                    known_team(tid, f"results_source.sheet_names.{name}")
    if "sheet_code" in source and not (isinstance(source["sheet_code"], str)
                                       and re.fullmatch(r"[0-9a-f]{8}", source["sheet_code"])):
        err("results_source.sheet_code", "must be the structure code, 8 hex digits (written by bracket sheet)")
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
    base = data.get("base_url")
    if base is not None and not isinstance(base, str):
        problems.append(Problem("error", f"{where}: base_url", "must be text"))
    elif base and schema.url_scheme_problem(base):
        problems.append(Problem("error", f"{where}: base_url", schema.url_scheme_problem(base)))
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


def _check_schedule(d: Path, problems: list[Problem], settings: dict | None = None) -> None:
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
        return
    _check_schedule_dates(p, settings, problems)


def _schedule_lines(path: Path) -> list[int]:
    """The line each row of schedule.load_schedule_csv starts on (the header is line 1;
    a row with no session, team, start, end or notes is a spacer, as there)."""
    from .. import schedule
    lines: list[int] = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = [h.strip().lower() for h in next(reader, [])]
        prev_end = reader.line_num
        for cells in reader:
            start_line, prev_end = prev_end + 1, reader.line_num

            def get(col: str) -> str:
                i = header.index(col.lower()) if col.lower() in header else None
                return cells[i].strip() if i is not None and i < len(cells) else ""

            start, end = schedule.normalize_time(get("Start")), schedule.normalize_time(get("End"))
            if any((get("Session"), get("Team"), start, end, get("Notes"))):
                lines.append(start_line)
    return lines


def _check_schedule_dates(path: Path, settings: dict | None, problems: list[Problem]) -> None:
    """The date problems of schedule.csv, as the Schedule section reports them
    (schedule.date_problems is the one check of schedule dates)."""
    from .. import schedule
    try:
        rows = schedule.load_schedule_csv(path)
        lines = _schedule_lines(path)
    except (OSError, UnicodeDecodeError, csv.Error, ValueError) as e:
        problems.append(Problem("error", SCHEDULE_FILE, f"cannot read ({e})"))
        return
    if len(lines) != len(rows):        # cannot happen while the two rules match
        lines = [None] * len(rows)
    for found in schedule.date_problems(rows, settings):
        line = lines[found["index"]]
        where = f"{SCHEDULE_FILE}: line {line}" if line else SCHEDULE_FILE
        problems.append(Problem(found["level"], where, found["message"]))


def _check_private_folder(d: Path, problems: list[Problem]) -> None:
    """private/ holds names and emails: on POSIX it should be readable by its owner only.
    (The Event Manager tightens it to 0700 when it starts; the command line does not.)"""
    if os.name != "posix":
        return
    p = d / "private"
    try:
        st = os.lstat(p)
    except OSError:
        return
    if stat.S_ISDIR(st.st_mode) and st.st_mode & 0o077:
        problems.append(Problem("warning", "private/", f"can be read by others than its owner "
                                f"(mode {stat.S_IMODE(st.st_mode):o}); it holds names and emails: "
                                "run chmod 700 private (the Event Manager does it when it starts)"))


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
    if pages_dir.is_symlink():
        return  # reported with the other symbolic links
    for p in sorted(pages_dir.iterdir()):
        rel = f"{PAGES_DIR}/{p.name}"
        if p.name.startswith(".") or p.is_symlink():
            continue  # hidden files are ignored; links are reported with the others
        if p.suffix != ".md" or not _is_regular_file(p):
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
        for key in ("title", "short_title"):
            if isinstance(meta.get(key), str):
                problems += plain_text_problems(meta[key], rel)
        problems += text_problems(body, rel)
        has_marker = has_toc_marker(body)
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
    _check_schedule(d, problems, settings)
    _check_private_folder(d, problems)
    _check_pages(d, problems)
    for rel in symbolic_links(d):
        problems.append(Problem("error", rel, "is a symbolic link: the tools never follow links "
                                "in an event folder (it could publish files from elsewhere); "
                                "put the file itself here"))
    hero_video = settings is None or (settings.get("home") or {}).get("hero_video") is not False
    if not banner_file(d) and not hero_video:
        problems.append(Problem("warning", BANNER_FILES[0], f"missing (or {BANNER_FILES[1]}): the "
                                "home page's hero has no photo, since the hero video is off "
                                "(home.hero_video); add a plain photo, no logos on it"))
    return problems


def banner_file(event_dir) -> str:
    """The event's hero photo (`BANNER_FILES`, the first that is a regular file and not a
    symbolic link), relative to the event folder, or ""."""
    d = Path(event_dir)
    if (d / "images").is_symlink():
        return ""
    return next((rel for rel in BANNER_FILES if _is_regular_file(d / rel)), "")


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------

def _create_only(expected_mtime) -> bool:
    """expected_mtime is the manager's ABSENT: the file must not exist yet."""
    if expected_mtime is None or isinstance(expected_mtime, (int, float)):
        return False
    from ..manager.files import ABSENT  # here, not at the top: manager.files imports this module
    if expected_mtime is ABSENT:
        return True
    raise TypeError(f"expected_mtime must be a number, None or ABSENT, not {expected_mtime!r}")


def _atomic_write(path: Path, text: str, expected_mtime, private: bool = False) -> float:
    """expected_mtime: None writes in any case, a number refuses (ChangedOnDisk) a file
    changed since, and `manager.files.ABSENT` refuses a file that exists."""
    create_only = _create_only(expected_mtime)
    if create_only:
        if path.exists() or path.is_symlink():
            raise ChangedOnDisk(path, f"{path} exists now; it was not overwritten")
    elif expected_mtime is not None:
        try:
            current = path.stat().st_mtime
        except FileNotFoundError:
            raise ChangedOnDisk(path, f"{path} was removed since it was loaded; not written") from None
        if current != expected_mtime:
            raise ChangedOnDisk(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if private and os.name == "posix":
        os.chmod(path.parent, 0o700)    # private/ is readable by its owner only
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
        if not create_only:
            os.replace(tmp, path)
        else:
            try:
                os.link(tmp, path)          # fails, atomically, when path exists
            except FileExistsError:
                raise ChangedOnDisk(path, f"{path} exists now; it was not overwritten") from None
            except OSError:                 # no hard links on this file system
                if path.exists():
                    raise ChangedOnDisk(path, f"{path} exists now; it was not overwritten") from None
                os.replace(tmp, path)
            else:
                os.unlink(tmp)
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

# Files of the starter that every event folder gets, also one made from an example or
# converted from the old site layout: the git settings, the two wrappers, and the README
# of the event's repository.
SCAFFOLD = (".gitignore", "event-tools", "event-tools.cmd", "README.md")
# What a new event repository may already hold: `git init` and `git submodule add`
# leave these behind, and `event-tools new .` then fills the folder around them.
REPOSITORY_ENTRIES = (".git", ".gitmodules", "roboracer_event_tools")


def new_event(target_dir, from_example: str | None = None) -> Path:
    """Copy starter/ (or examples/<from_example>/) into a new event folder.

    The target must not exist, be empty, or hold nothing but what a new event repository
    holds (`REPOSITORY_ENTRIES`: .git, .gitmodules and the roboracer_event_tools
    submodule), which is left as it is. A target inside the toolkit is refused. An
    example's domain is cleared, so the new event never publishes under another event's
    address.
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
    refuse_inside_toolkit(target, "the target folder")
    if target.exists():
        if not target.is_dir():
            raise FileExistsError(f"{target} already exists and is a file")
        others = sorted(p.name for p in target.iterdir() if p.name not in REPOSITORY_ENTRIES)
        if others:
            shown = ", ".join(others[:5]) + (", ..." if len(others) > 5 else "")
            raise FileExistsError(f"{target} already exists and is not empty ({shown}); a new event "
                                  "goes into an empty folder, or one that holds only .git, "
                                  ".gitmodules and the roboracer_event_tools submodule")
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
