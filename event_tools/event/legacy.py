"""Convert an event of the old site layout into an event folder.

Before the toolkit, each event's site was a copy of the whole previous site, with the
event in its `event/` folder: `event_config.json`, `schedule.csv`, `gallery.yml`, the
hand-written pages (`competition_rules.md`, `faq.md`), the `snippets/` HTML blocks,
`images/`, `maps/` and `tracks/`.

Every key of `event_config.json` is either mapped to a key of `event.json` (`MAPPING`),
handled specially (`SPECIAL`) or dropped with a reason (`DROPPED`). A key that is
none of these stops the conversion with `UnmappedKeys`, so a setting can never be
lost silently.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from .. import certification as cert
from . import schema
from .load import (EVENT_FILE, PRIVATE_FILE, SCAFFOLD, dump_json, format_front_matter,
                   parse_front_matter, refuse_inside_toolkit, starter_dir)


class UnmappedKeys(ValueError):
    """The old config has keys the converter neither maps nor drops."""

    def __init__(self, keys: list[str]):
        self.keys = keys
        super().__init__("event_config.json has keys the converter does not know: "
                         + ", ".join(keys) + ". Map them in legacy.MAPPING or list them in "
                         "legacy.DROPPED.")


# old key -> new key, for keys whose value moves as it is (or through TRANSFORMS)
MAPPING: dict[str, str] = {
    "event.conference_name": "event.conference_name",
    "event.conference_full_name": "event.conference_full_name",
    "event.race_number": "event.race_number",
    "event.year": "event.year",
    "event.venue_name": "event.venue_name",
    "event.location": "event.location",
    "event.venue_url": "event.venue_url",
    "event.conference_url": "event.conference_url",
    "event.conference_logo": "event.conference_logo",
    "event.contact_email": "event.contact_email",
    "event.cname": "event.domain",
    "event.conference_dates_display": "event.conference_dates",
    "dates.race_day": "dates.race_day",
    **{f"dates.offsets.{n}": f"dates.offsets.{n}" for n in schema.OFFSET_NAMES},
    **{f"competition_days.{day}.{k}": f"competition_days.{day}.{k}"
       for day, _, _ in schema.COMPETITION_DAYS
       for k in ("enabled", "date_override", "time_display")},
    **{f"{o}.{k}": f"{o}.{k}"
       for o in ("orientation_1", "orientation_2")
       for k in ("description", "date_override", "time_display", "zoom_link",
                 "slides_link", "video_link")},
    "registration.status": "registration.status",
    "registration.form_link": "registration.form_link",
    "registration.video_demo_form_link": "registration.video_demo_form_link",
    "registration.hardware_list_form_link": "registration.hardware_list_form_link",
    "registration.hide_participants": "registration.show_participants",
    "registration.registration_open_date_override": "registration.open_date_override",
    "registration.registration_closes_date_override": "registration.close_date_override",
    "registration.fee_note": "registration.fee_note",
    "results.time_trial_sheet_link": "results.time_trial_sheet_link",
    "results.show_results_placeholder": "results.show_placeholder",
    "results.results_placeholder_text": "results.placeholder_text",
    "sim_racing.enabled": "sim_racing.enabled",
    "sim_racing.edition": "sim_racing.edition",
    "sim_racing.website_url": "sim_racing.website_url",
    "sim_racing.registration_url": "sim_racing.registration_url",
    "extra_resources": "resources.extra_markdown",
    "organizers": "organizers",
    "schedule.timezone_label": "schedule.timezone_label",
    "schedule.group_size": "schedule.group_size",
    "schedule.groups": "schedule.groups",
    "schedule.days": "schedule.days",
}

# old keys that do not become a setting of event.json
SPECIAL: dict[str, str] = {
    "certification": "moved to private/certification.json",
    "schedule.csv_path": "its file is copied to schedule.csv (the CSV is always schedule.csv)",
}

# old key -> why it is dropped
DROPPED: dict[str, str] = {
    "results.youtube_stream_id": "no page uses it",
    "results.twitch_parent_domains": "no page uses it",
    "results.show_stream_placeholder": "no page uses it",
    "results.stream_placeholder_text": "no page uses it",
    "results.bracket_link": "replaced by bracket.json",
    "results.bracket_embed_url": "replaced by bracket.json",
    "sim_racing.timeline_url": "no page uses it",
    "ui_scale": "the browser scales the Event Manager",
}

# Old keys whose value is taken whole, even when it is an object.
WHOLE = {"certification", "schedule.groups", "organizers", "schedule.days",
         "results.twitch_parent_domains"}

# Old organizer keys (all kept).
ORGANIZER_KEYS = {"name", "image", "profile_url", "title", "department", "institution"}

# {% include event/<name> %} -> placeholder
INCLUDE_PLACEHOLDERS = {
    "conf_with_year.html": "conference",
    "conf_full_with_year.html": "conference_full",
    "race_number.html": "race_number",
    "tl_race_number.html": "race_number",
}

SNIPPETS = ("home_format.html", "sponsors.html", "results_standings.html")


# ---------------------------------------------------------------------------
# Text rewriting
# ---------------------------------------------------------------------------

_COMMENT_RE = re.compile(r"\{%-?\s*comment\s*-?%\}(.*?)\{%-?\s*endcomment\s*-?%\}", re.S)
_INCLUDE_RE = re.compile(r"\{%-?\s*include\s+event/([\w.-]+)\s*-?%\}")
_LINK_RE = re.compile(r"\{%-?\s*link\s+([^\s%]+)\s*-?%\}")
_EVENT_PATH_RE = re.compile(r"(?P<pre>[\"'(=\s])/?event/(?P<dir>images|maps)/")
_NUMBERING_STYLE_RE = re.compile(
    r"<style>\s*\{%-?\s*capture\s+style\s*-?%\}\s*\{%-?\s*include\s+roboracer_rules/style\.css\s*-?%\}"
    r"\s*\{%-?\s*endcapture\s*-?%\}\s*\{\{[^{}]*\}\}\s*</style>[ \t]*\n?", re.S)
_TOC_RE = re.compile(r"^[ \t]*(?:[-*+]|\d+\.)[^\n]*\n[ \t]*\{:toc\}[ \t]*$", re.M)
_LEFTOVER_RE = re.compile(r"\{%.*?%\}", re.S)


def link_target(path: str) -> str:
    """Address of what `{% link path %}` pointed at, relative to the site root."""
    p = path.strip().lstrip("/")
    for prefix in ("pages/", "event/"):
        if p.startswith(prefix):
            p = p[len(prefix):]
            break
    if p.endswith(".md"):
        p = p[:-3] + ".html"
    return p


def rewrite_text(text: str, notes: list[str], where: str, comments: str = "html") -> str:
    """Rewrite Jekyll tags in event-written text.

    `{% include event/... %}` becomes a placeholder, `{% link x %}` a relative address,
    `event/images/` and `event/maps/` lose the `event/`, and `{% comment %}` blocks
    become HTML comments (comments="html") or disappear (comments="drop").
    """
    if comments == "drop":
        text = _COMMENT_RE.sub("", text)
    else:
        text = _COMMENT_RE.sub(lambda m: "<!--" + m.group(1).replace("--", "- -") + "-->", text)

    def include(m: re.Match) -> str:
        name = m.group(1)
        if name in INCLUDE_PLACEHOLDERS:
            return "{{ " + INCLUDE_PLACEHOLDERS[name] + " }}"
        notes.append(f"{where}: cannot convert {{% include event/{name} %}}; left in place")
        return m.group(0)

    text = _INCLUDE_RE.sub(include, text)
    text = _LINK_RE.sub(lambda m: link_target(m.group(1)), text)
    text = _EVENT_PATH_RE.sub(lambda m: m.group("pre") + m.group("dir") + "/", text)
    for m in _LEFTOVER_RE.finditer(text):
        if not m.group(0).startswith("{% include event/"):
            notes.append(f"{where}: left unconverted: {m.group(0)[:60]}")
    return text


def convert_page(text: str, notes: list[str], where: str) -> str:
    """One old page (Jekyll front matter + kramdown) as a page of pages/."""
    meta, body, problems = parse_front_matter(text, where)
    for p in problems:
        notes.append(f"{where}: {p.message}")
    new_meta: dict = {}
    for key in ("title", "short_title", "section"):
        if key in meta and meta[key] not in ("", None):
            new_meta[key] = meta[key]
    for key in meta:
        if key not in ("title", "short_title", "section", "layout"):
            notes.append(f"{where}: dropped front matter key {key!r}")

    if _TOC_RE.search(body):
        body = _TOC_RE.sub("[[toc]]", body)
        new_meta["toc"] = True
    if _NUMBERING_STYLE_RE.search(body):
        body = _NUMBERING_STYLE_RE.sub("", body)
        new_meta["numbered_headings"] = True
    body = rewrite_text(body, notes, where)
    return format_front_matter(new_meta) + "\n" + body.strip("\n") + "\n"


def _inline_html_to_markdown(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"<(strong|b)>(.*?)</\1>", r"**\2**", text, flags=re.S | re.I)
    text = re.sub(r"<(em|i)>(.*?)</\1>", r"_\2_", text, flags=re.S | re.I)
    text = re.sub(r'<a\s+href="([^"]*)"\s*>(.*?)</a>', r"[\2](\1)", text, flags=re.S | re.I)
    return text


def html_paragraphs_to_markdown(html: str, notes: list[str], where: str,
                                drop_headings_and_tables: bool = False) -> str:
    """The <p> paragraphs of an HTML snippet as Markdown paragraphs."""
    html = rewrite_text(html, notes, where, comments="drop")
    html = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    if drop_headings_and_tables:
        html = re.sub(r"<h[1-6][^>]*>.*?</h[1-6]>", "", html, flags=re.S | re.I)
        html = re.sub(r'<div class="table-wrapper">\s*<table.*?</table>\s*</div>', "", html,
                      flags=re.S | re.I)
        html = re.sub(r"<table.*?</table>", "", html, flags=re.S | re.I)
    paragraphs = re.findall(r"<p(?:\s[^>]*)?>(.*?)</p>", html, flags=re.S | re.I)
    rest = re.sub(r"<p(?:\s[^>]*)?>.*?</p>", "", html, flags=re.S | re.I)
    if rest.strip():
        notes.append(f"{where}: holds more than paragraphs; kept as HTML")
        return "\n".join(line.strip() for line in html.strip().splitlines())
    return "\n\n".join(t for t in (_inline_html_to_markdown(p) for p in paragraphs) if t)


def sponsors_from_html(html: str, notes: list[str], where: str) -> list[dict]:
    html = _COMMENT_RE.sub("", html)
    sponsors = []
    for m in re.finditer(r"<a\s[^>]*>\s*<img\s[^>]*>\s*</a>", html, flags=re.S | re.I):
        tag = m.group(0)
        href = re.search(r'href="([^"]*)"', tag)
        src = re.search(r'src="([^"]*)"', tag)
        alt = re.search(r'alt="([^"]*)"', tag)
        sponsors.append({
            "name": alt.group(1) if alt else "",
            "logo": _event_relative(src.group(1)) if src else "",
            "url": href.group(1) if href else "",
        })
    if not sponsors and re.search(r"<img\s", html, flags=re.I):
        notes.append(f"{where}: has images but no linked logos; no sponsors converted")
    return sponsors


def _event_relative(path: str) -> str:
    """A path stored in the old config or pages, relative to the new event folder."""
    p = (path or "").strip().lstrip("/")
    if p.startswith("event/"):
        p = p[len("event/"):]
    return p


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _leaves(data: dict, prefix: str = ""):
    for k, v in data.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict) and key not in WHOLE:
            yield from _leaves(v, key + ".")
        else:
            yield key, v


def unmapped_keys(config: dict) -> list[str]:
    """Keys of an old config that are neither mapped, special nor dropped."""
    out = []
    for key, value in _leaves(config):
        if key in MAPPING or key in SPECIAL or key in DROPPED:
            if key == "organizers" and isinstance(value, list):
                for n, org in enumerate(value):
                    if isinstance(org, dict):
                        out += [f"organizers[{n}].{k}" for k in org if k not in ORGANIZER_KEYS]
            continue
        out.append(key)
    return out


def _set(data: dict, key: str, value) -> None:
    parts = key.split(".")
    for part in parts[:-1]:
        data = data.setdefault(part, {})
    data[parts[-1]] = value


def _coerce(new_key: str, value):
    """A value of the old config in the type the new setting has (null -> default)."""
    f = schema.FIELD_BY_KEY.get(new_key)
    if f is None:
        return value
    if value is None:
        return f.default
    if f.type in schema.STRING_TYPES and isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return value


def convert_settings(config: dict, notes: list[str], old_dir: Path | None = None) -> dict:
    """The event.json settings for an old config (snippets not included)."""
    settings = schema.defaults()
    for key, value in _leaves(config):
        if key not in MAPPING:
            continue
        new_key = MAPPING[key]
        if key == "registration.hide_participants":
            value = not bool(value)
        elif key == "event.conference_logo":
            value = _event_relative(value or "")
        elif key in ("registration.fee_note", "extra_resources"):
            value = rewrite_text(value or "", notes, key).strip()
        elif key == "event.cname":
            value = (value or "").strip()
        elif key == "organizers":
            item = schema.FIELD_BY_KEY["organizers"].item
            value = [
                {**{i.key: org.get(i.key) or i.default for i in item},
                 "image": _event_relative(org.get("image") or "")}
                for org in (value or []) if isinstance(org, dict)
            ]
        _set(settings, new_key, _coerce(new_key, value))
    present = [k for k, _ in _leaves(config) if k in DROPPED]
    if present:
        notes.append("dropped settings: " + ", ".join(f"{k} ({DROPPED[k]})" for k in present))
    if old_dir is not None:
        for label, rel in [("event.conference_logo", settings["event"]["conference_logo"])] + [
                (f"organizers[{n}].image", o.get("image", ""))
                for n, o in enumerate(settings["organizers"])]:
            if rel and not (old_dir / rel).is_file():
                notes.append(f"{label}: {rel} not found in the old event folder")
    return settings


# ---------------------------------------------------------------------------
# The whole folder
# ---------------------------------------------------------------------------

def _copy_tree(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", ".DS_Store", "*.pyc"))


def _private_dir(target: Path) -> None:
    """private/ holds names and email addresses: readable by its owner only."""
    d = target / "private"
    d.mkdir(mode=0o700, exist_ok=True)
    try:
        d.chmod(0o700)
    except OSError:  # a system without POSIX modes
        pass


def convert(source, target_dir) -> list[str]:
    """Convert an old event folder (or its event_config.json) into target_dir.

    Returns notes for the organizer. Raises UnmappedKeys before writing anything when
    the config has a key that is neither mapped nor dropped, FileExistsError when
    target_dir already holds an event.json, and InsideToolkit when target_dir lies inside
    the toolkit.
    """
    refuse_inside_toolkit(target_dir, "the target folder")
    source = Path(source)
    if source.is_dir():
        old_dir, config_file = source, source / "event_config.json"
    else:
        old_dir, config_file = source.parent, source
    if not config_file.is_file():
        raise FileNotFoundError(f"{config_file} not found")
    config = json.loads(config_file.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError(f"{config_file} must hold one JSON object")
    missing = unmapped_keys(config)
    if missing:
        raise UnmappedKeys(missing)

    target = Path(target_dir)
    if (target / EVENT_FILE).exists():
        raise FileExistsError(f"{target / EVENT_FILE} already exists")
    target.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []

    # event.json, with the three snippets folded in
    settings = convert_settings(config, notes, old_dir)
    snippets = old_dir / "snippets"
    home_format = snippets / "home_format.html"
    if home_format.is_file():
        settings["home"]["format_text"] = html_paragraphs_to_markdown(
            home_format.read_text(encoding="utf-8"), notes, "snippets/home_format.html")
    sponsors = snippets / "sponsors.html"
    if sponsors.is_file():
        settings["home"]["sponsors"] = sponsors_from_html(
            sponsors.read_text(encoding="utf-8"), notes, "snippets/sponsors.html")
    standings = snippets / "results_standings.html"
    if standings.is_file():
        text = standings.read_text(encoding="utf-8")
        settings["results"]["intro_text"] = html_paragraphs_to_markdown(
            text, notes, "snippets/results_standings.html", drop_headings_and_tables=True)
        if re.search(r"<table", text, flags=re.I):
            notes.append("snippets/results_standings.html: the standings table is not converted; "
                         "the Results page draws the standings from bracket.json and teams.json")
    if snippets.is_dir():
        for p in sorted(snippets.iterdir()):
            if p.is_file() and p.name not in SNIPPETS and not p.name.startswith("."):
                notes.append(f"snippets/{p.name}: not converted (no setting takes it)")
    for problem in schema.validate(settings):
        notes.append(f"check: {problem}")
    (target / EVENT_FILE).write_text(dump_json(settings), encoding="utf-8", newline="\n")

    # schedule.csv
    csv_rel = (config.get("schedule") or {}).get("csv_path") or "schedule.csv"
    csv_src = Path(csv_rel) if Path(csv_rel).is_absolute() else old_dir / csv_rel
    if csv_src.is_file():
        shutil.copyfile(csv_src, target / "schedule.csv")
    else:
        (target / "schedule.csv").write_text(",".join(schema.SCHEDULE_COLUMNS) + "\n",
                                             encoding="utf-8", newline="\n")
        notes.append(f"schedule: {csv_rel} not found; wrote an empty schedule.csv")

    # gallery.json
    gallery_src = old_dir / "gallery.yml"
    if gallery_src.is_file():
        import yaml  # only the converter needs it
        gallery = yaml.safe_load(gallery_src.read_text(encoding="utf-8")) or {}
        if not isinstance(gallery, dict):
            notes.append("gallery.yml: not a mapping; not converted")
        elif gallery.get("photos") or gallery.get("videos"):
            for k in gallery:
                if k not in schema.GALLERY_KEYS:
                    notes.append(f"gallery.yml: unknown key {k!r} kept")
            (target / "gallery.json").write_text(dump_json(gallery), encoding="utf-8", newline="\n")
        else:
            notes.append("gallery.yml lists no photos or videos; no gallery.json written")

    # pages
    page_files = sorted(p for p in old_dir.glob("*.md") if p.name.lower() != "readme.md")
    if page_files:
        (target / "pages").mkdir(exist_ok=True)
    for p in page_files:
        text = convert_page(p.read_text(encoding="utf-8"), notes, p.name)
        (target / "pages" / p.name).write_text(text, encoding="utf-8", newline="\n")

    # published and working folders
    for name in ("images", "maps", "tracks"):
        if (old_dir / name).is_dir():
            _copy_tree(old_dir / name, target / name)
    if (target / "images" / "banner.png").is_file() and not (target / "images" / "banner.jpg").exists():
        notes.append("images/banner.png: the old site's banner has the logos composed into it; the "
                     "home page now lays the conference logo over a plain photo, so replace it with "
                     "the photo alone (images/banner.jpg or images/banner.png)")

    # private: certification, form exports, emails
    copied_csvs = {csv_src.resolve()} if csv_src.is_file() else set()
    certc = config.get("certification")
    certified = []
    if isinstance(certc, dict):
        certc = json.loads(json.dumps(certc))
        paths = certc.get("csv_paths") if isinstance(certc.get("csv_paths"), dict) else {}
        absolute = {}
        for form, rel in paths.items():
            if not rel:
                continue
            src = Path(rel) if Path(rel).is_absolute() else old_dir / rel
            if src.is_file():
                _private_dir(target)
                shutil.copyfile(src, target / "private" / src.name)
                copied_csvs.add(src.resolve())
                paths[form] = f"private/{src.name}"
                absolute[form] = str(target / "private" / src.name)
            else:
                notes.append(f"certification: the {form} export {rel} was not found")
        _private_dir(target)
        (target / PRIVATE_FILE).write_text(dump_json(certc), encoding="utf-8", newline="\n")
        try:
            teams = cert.teams_from_config({**certc, "csv_paths": {**paths, **absolute}})
            certified = [t for t in teams if t.certified]
        except Exception as e:  # noqa: BLE001  the old data may be incomplete
            notes.append(f"certification: could not build the team list ({e})")
    for p in sorted(old_dir.iterdir()):
        if not p.is_file() or p.name.startswith("."):
            continue
        if p.suffix.lower() == ".csv" and p.resolve() not in copied_csvs:
            _private_dir(target)
            shutil.copyfile(p, target / "private" / p.name)
            notes.append(f"{p.name}: copied to private/")
        elif p.suffix.lower() == ".eml":
            _private_dir(target); (target / "private" / "emails").mkdir(mode=0o700, exist_ok=True)
            shutil.copyfile(p, target / "private" / "emails" / p.name)
        elif p.suffix.lower() not in (".md", ".csv", ".json", ".yml", ".eml") and p.name != "event_config.json":
            notes.append(f"{p.name}: not copied")

    # teams.json: the certified teams, names only
    teams_out = [
        {"id": t.team_key, "name": t.display_name, "affiliation": t.affiliation,
         "members": [name for name, _ in t.members if name]}
        for t in certified
    ]
    (target / "teams.json").write_text(dump_json({"teams": teams_out}), encoding="utf-8", newline="\n")
    if not teams_out:
        notes.append("teams.json has no teams yet: publish the certified teams from the "
                     "Event Manager, or list them by hand")

    # what every event folder has
    for name in SCAFFOLD:
        src = starter_dir() / name
        if src.is_file() and not (target / name).exists():
            shutil.copy2(src, target / name)
    return notes
