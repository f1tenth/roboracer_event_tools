"""Import the organizers of a past race into an event's `event.json`.

`event-tools import-organizers <source>` reads the organizers of another race and adds
them, with their photos, to this event: names, titles, departments, institutions and
profile links go into `event.json` (`organizers`), each photo into
`images/organizers/<name>.<ext>`. The source is a folder on this computer or a git
repository, which is cloned (shallow) into a temporary folder:

    f1tenth/iv2027_race                       a GitHub repository
    iv2027_race                               the same, in the f1tenth organization
    https://github.com/f1tenth/iv2027_race    its address (any git address works)
    ../iv2027_race                            a folder

Three layouts are read, whichever the source has:

1. an event folder of this toolkit: `event.json`, `organizers`;
2. the old site layout: `event/event_config.json`, `organizers` (`event-tools convert`);
3. the older Jekyll sites (IROS 2026 and before): the organizer grid of `index.html` or
   `index.md`, a row of photos then a row of names, after the "Organizers" heading.

Organizers already listed in this event (same name, any case) are skipped, so the
command can be run again. `exclude` leaves people out and `only` keeps just some; a
name there matches a person's full name, or any one word of it (a first or last name),
in any case.
"""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from . import schema
from .load import EVENT_FILE, dump_json, refuse_inside_toolkit

ORGANIZERS_DIR = "images/organizers"
ORGANIZER_KEYS = ("name", "title", "department", "institution", "image", "profile_url")
PHOTO_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".svg")
DEFAULT_ORG = "f1tenth"
GITHUB_REPO = re.compile(r"^(?:https?://github\.com/|git@github\.com:)?([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")
BARE_REPO = re.compile(r"^[\w.-]+$")


@dataclass
class Report:
    source: str
    imported: list[dict] = field(default_factory=list)    # as written to event.json
    already: list[str] = field(default_factory=list)      # names already in the event
    left_out: list[str] = field(default_factory=list)     # names excluded (or not in only)
    unmatched: list[str] = field(default_factory=list)    # exclude/only words that named nobody
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Where the past race is
# ---------------------------------------------------------------------------

def git_address(source: str) -> str:
    """The git address to clone for a source that is not a folder."""
    s = source.strip()
    m = GITHUB_REPO.match(s)
    if m:
        return f"https://github.com/{m.group(1)}/{m.group(2)}.git"
    if BARE_REPO.match(s):
        return f"https://github.com/{DEFAULT_ORG}/{s}.git"
    return s


def fetch(source: str, workdir: Path) -> Path:
    """The folder of the past race: source itself when it is a folder, else a shallow
    clone of the repository into workdir."""
    local = Path(source).expanduser()
    if local.is_dir():
        return local
    address = git_address(source)
    target = workdir / "source"
    try:
        done = subprocess.run(["git", "clone", "--depth", "1", "--quiet", address, str(target)],
                              capture_output=True, text=True, timeout=300,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(f"cannot run git to fetch {address} ({e.__class__.__name__})") from e
    if done.returncode != 0:
        why = (done.stderr.strip().splitlines() or ["git failed"])[-1]
        raise ValueError(f"cannot clone {address}: {why}. A private repository needs your git "
                         "credentials (for GitHub: `gh auth login`, then `gh auth setup-git`); "
                         "a folder on this computer works too")
    return target


# ---------------------------------------------------------------------------
# Reading the organizers of each layout
# ---------------------------------------------------------------------------

def _person(data: dict, photo: Path | None) -> dict:
    person = {k: str(data.get(k) or "").strip() for k in ORGANIZER_KEYS if k != "image"}
    person["_photo"] = photo if photo is not None and photo.is_file() else None
    return person


def _photo_in(root: Path, rel: str) -> Path | None:
    rel = (rel or "").strip().lstrip("/")
    if not rel or re.match(r"^[a-z][a-z0-9+.-]*:", rel, re.I):
        return None
    path = (root / rel).resolve()
    return path if path.is_relative_to(root.resolve()) else None


def _from_event_json(folder: Path) -> list[dict] | None:
    path = folder / EVENT_FILE
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    orgs = data.get("organizers") if isinstance(data, dict) else None
    if not isinstance(orgs, list):
        return None
    return [_person(o, _photo_in(folder, o.get("image"))) for o in orgs if isinstance(o, dict)]


def _from_legacy_config(folder: Path) -> list[dict] | None:
    path = folder / "event" / "event_config.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    orgs = data.get("organizers") if isinstance(data, dict) else None
    if not isinstance(orgs, list):
        return None
    out = []
    for o in orgs:
        if isinstance(o, dict):
            rel = str(o.get("image") or "").strip().lstrip("/")
            rel = rel[len("event/"):] if rel.startswith("event/") else rel
            out.append(_person(o, _photo_in(folder / "event", rel)))
    return out


def _clean(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def organizers_from_html(text: str, root: Path) -> list[dict]:
    """The organizer grid of an old Jekyll home page: after the "Organizers" heading,
    rows of photos (<img>) alternate with rows of text cells (a <b> name, optionally a
    link, then <h6> lines: title, department, institution). Photos and names pair up in
    order."""
    m = re.search(r"<h([1-5])[^>]*>\s*Organi[sz]ers\b[^<]*</h\1>", text, re.I)
    if not m:
        return []
    region = text[m.end():]
    # to the next heading of the same level or above (the cells' lines are <h6>)
    end = re.search(rf"<h[1-{m.group(1)}][\s>]|</section>|</article>", region, re.I)
    region = region[:end.start()] if end else region
    photos = re.findall(r"<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"']", region, re.I)
    cells = re.findall(r"<b>\s*(.*?)\s*</b>(.*?)(?=<b>|</div>\s*</div>|\Z)", region, re.S | re.I)
    people = []
    for n, (name_html, rest) in enumerate(cells):
        link = re.search(r"<a\b[^>]*?\bhref\s*=\s*[\"']([^\"']*)[\"']", name_html, re.I)
        url = html.unescape(link.group(1)).strip() if link else ""
        lines = [_clean(h) for h in re.findall(r"<h6[^>]*>(.*?)</h6>", rest, re.S | re.I)]
        lines += [""] * (3 - len(lines))
        photo = _photo_in(root, photos[n]) if n < len(photos) else None
        people.append(_person({
            "name": _clean(name_html), "title": lines[0], "department": lines[1],
            "institution": ", ".join(x for x in lines[2:] if x),
            "profile_url": url if url.startswith(("http://", "https://")) else "",
        }, photo))
    return [p for p in people if p["name"]]


def _from_old_home_page(folder: Path) -> list[dict] | None:
    for name in ("index.html", "index.md"):
        path = folder / name
        if path.is_file():
            people = organizers_from_html(path.read_text(encoding="utf-8", errors="replace"), folder)
            if people:
                return people
    return None


def read_organizers(folder: Path) -> list[dict]:
    """The organizers of the race in folder, each with `_photo` (a file, or None)."""
    for reader in (_from_event_json, _from_legacy_config, _from_old_home_page):
        people = reader(folder)
        if people:
            return people
    raise ValueError(f"found no organizers in {folder}: no event.json or event/event_config.json "
                     "with organizers, and no organizer grid in index.html or index.md")


# ---------------------------------------------------------------------------
# Choosing and writing
# ---------------------------------------------------------------------------

def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").casefold().strip()


def matches(name: str, word: str) -> bool:
    """Whether word names this person: the full name, or one word of it, in any case."""
    w = _fold(word)
    return bool(w) and (w == _fold(name) or w in _fold(name).split())


def photo_name(name: str, suffix: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", _fold(name)).strip("-") or "organizer"
    return slug + suffix.lower()


def _place_photo(event_dir: Path, name: str, photo: Path, dry_run: bool) -> str:
    """Copy the photo into images/organizers/ (reusing an identical file) and return its
    path relative to the event folder."""
    folder = event_dir / ORGANIZERS_DIR
    suffix = photo.suffix if photo.suffix.lower() in PHOTO_SUFFIXES else ".jpg"
    data = photo.read_bytes()
    base = photo_name(name, suffix)
    candidate, n = base, 1
    while (folder / candidate).exists() and (folder / candidate).read_bytes() != data:
        n += 1
        candidate = f"{Path(base).stem}-{n}{Path(base).suffix}"
    if not dry_run:
        folder.mkdir(parents=True, exist_ok=True)
        if not (folder / candidate).exists():
            (folder / candidate).write_bytes(data)
    return f"{ORGANIZERS_DIR}/{candidate}"


def import_organizers(event_dir, source: str, *, exclude=(), only=(), dry_run: bool = False) -> Report:
    """Add the organizers of the race at source to the event in event_dir (see the
    module's description). With dry_run nothing is written."""
    event_dir = Path(event_dir)
    path = event_dir / EVENT_FILE
    if not path.is_file():
        raise ValueError(f"{event_dir} has no {EVENT_FILE}: run it in an event folder")
    if not dry_run:
        refuse_inside_toolkit(event_dir, "the event folder")
    settings = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(settings, dict):
        raise ValueError(f"{path}: is not a JSON object")
    current = settings.get("organizers")
    current = current if isinstance(current, list) else []
    have = {_fold(str(o.get("name") or "")) for o in current if isinstance(o, dict)}

    report = Report(source)
    with tempfile.TemporaryDirectory(prefix="event-tools-organizers-") as tmp:
        folder = fetch(source, Path(tmp))
        if folder.resolve() == event_dir.resolve():
            raise ValueError("the source is this event itself")
        people = read_organizers(folder)
        for word in list(exclude) + list(only):
            if not any(matches(p["name"], word) for p in people):
                report.unmatched.append(word)
        added = []
        for person in people:
            name = person["name"]
            if any(matches(name, w) for w in exclude) or (only and not any(matches(name, w) for w in only)):
                report.left_out.append(name)
                continue
            if _fold(name) in have:
                report.already.append(name)
                continue
            entry = {k: person.get(k, "") for k in ORGANIZER_KEYS}
            if person["_photo"] is not None:
                entry["image"] = _place_photo(event_dir, name, person["_photo"], dry_run)
            else:
                report.notes.append(f"{name}: no photo found in the source")
            have.add(_fold(name))
            added.append(entry)
        report.imported = added

    if added and not dry_run:
        settings["organizers"] = current + added
        errors = [p for p in schema.validate(settings) if p.level == "error"
                  and p.where.startswith(f"{EVENT_FILE}: organizers")]
        if errors:
            raise ValueError("the imported organizers do not validate: "
                             + "; ".join(f"{p.where}: {p.message}" for p in errors))
        path.write_text(dump_json(settings), encoding="utf-8")
    return report
