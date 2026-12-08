"""Every setting of an event folder: key, type, default, label, help and section.

This module is the single description of the event folder format. The loader fills
in defaults from it, `event-tools check` validates against it, the Event Manager
builds its forms from it, and `docs/event-format.md` is generated from it
(`uv run python -m event_tools.event.schema` rewrites that file).

`event.json` is described by `SECTIONS` and `FIELDS`. A field's `key` is its dotted
path from the top of the file (`registration.status`), and its section is the first
part of that path. A field of type `list` holds objects whose own fields are listed in
`Field.item`.
"""

from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any

from .dates import OFFSET_LIMIT

FORMAT_VERSION = 1


@dataclass
class Problem:
    """One finding of a validation or check."""

    level: str      # "error" or "warning"
    where: str      # e.g. "event.json: registration.status"
    message: str

    def __str__(self) -> str:
        return f"{self.level:<7} {self.where}: {self.message}"


@dataclass(frozen=True)
class Section:
    key: str        # top-level key in event.json
    title: str
    help: str = ""


@dataclass(frozen=True)
class Field:
    key: str        # dotted path from the top of event.json (or of a list item)
    type: str       # one of TYPES
    default: Any
    label: str
    help: str = ""
    choices: tuple[str, ...] = ()
    item: tuple["Field", ...] = ()   # fields of each element of a "list" field
    minimum: float | None = None     # inclusive bounds of an "int" or "float" field
    maximum: float | None = None

    @property
    def section(self) -> str:
        return self.key.split(".")[0]

    @property
    def name(self) -> str:
        return self.key.split(".")[-1]


# type -> what it holds. Every string type stores a JSON string.
TYPES = {
    "text": "one line of text",
    "markdown": "Markdown text; may use the placeholders",
    "url": "web address (or `mailto:`), empty for none",
    "email": "email address",
    "path": "file path relative to the event folder, empty for none",
    "date": "date as `YYYY-MM-DD`",
    "domain": "domain name without `https://`, empty for none",
    "choice": "one of a fixed set of words",
    "int": "whole number",
    "float": "number",
    "bool": "`true` or `false`",
    "list": "list of objects",
    "map": "object mapping text to text",
}
STRING_TYPES = {"text", "markdown", "url", "email", "path", "date", "domain", "choice"}


SECTIONS: tuple[Section, ...] = (
    Section("format_version", "Format version",
            "Version of the event folder format. This toolkit reads version 1."),
    Section("event", "Event",
            "The conference that hosts the race, its venue, and how to reach the organizers."),
    Section("home", "Home page",
            "The hero video, the introduction, the race-format text, its picture and the "
            "sponsors shown on the home page."),
    Section("dates", "Dates",
            "The race day and how many days before it every other date falls. "
            "The timeline shows the dates computed from these."),
    Section("competition_days", "Competition days",
            "The four days of the in-person competition, as rows of the timeline. "
            "Each date is the race day plus its offset unless overridden."),
    Section("orientation_1", "Orientation 1",
            "The first online orientation session (competition rules overview)."),
    Section("orientation_2", "Orientation 2",
            "The second online orientation session (venue, track, run-of-show)."),
    Section("registration", "Registration",
            "The registration status, the form links and the participants list."),
    Section("sim_racing", "Sim Racing League",
            "The simulated racing series that runs alongside the in-person race."),
    Section("results", "Results",
            "The Results page. Standings and bracket come from `bracket.json`."),
    Section("resources", "Race resources",
            "Extra entries for the list on the Race Resources page."),
    Section("organizers", "Organizers",
            "The organizers shown on the home page, four per row."),
    Section("schedule", "Schedule",
            "Settings of the Schedule page. The timetable itself is `schedule.csv`."),
)

_ORGANIZER_ITEM = (
    Field("name", "text", "", "Name"),
    Field("image", "path", "", "Photo", "Square photo, e.g. `images/organizers/name.jpg`."),
    Field("profile_url", "url", "", "Profile link", "Personal or institutional page."),
    Field("title", "text", "", "Title", "e.g. Associate Professor."),
    Field("department", "text", "", "Department"),
    Field("institution", "text", "", "Institution"),
)

_SPONSOR_ITEM = (
    Field("name", "text", "", "Name", "Used as the logo's alternative text."),
    Field("logo", "path", "", "Logo", "e.g. `images/sponsors/name.png`."),
    Field("url", "url", "", "Link"),
)

_SCHEDULE_DAY_ITEM = (
    Field("date", "date", "", "Date"),
    Field("label", "text", "", "Label", "e.g. Race Day; shown before the day's heading."),
)

OFFSET_NAMES = (
    "qualification", "team_training", "track_setup", "orientation_2",
    "registration_closes", "orientation_1", "registration_open",
)
_OFFSET_DEFAULTS = {
    "qualification": -1, "team_training": -2, "track_setup": -3, "orientation_2": -38,
    "registration_closes": -40, "orientation_1": -66, "registration_open": -113,
}
_OFFSET_LABELS = {
    "qualification": "Qualification", "team_training": "Team training",
    "track_setup": "Track setup", "orientation_2": "Orientation 2",
    "registration_closes": "Registration closes", "orientation_1": "Orientation 1",
    "registration_open": "Registration opens",
}

COMPETITION_DAYS = (
    ("track_setup", "Track setup", "Teams on-site registration and training/practice sessions"),
    ("team_training", "Team training", "Training/practice sessions"),
    ("qualification", "Qualification", "Qualification Time Trials"),
    ("race", "Race", "Head-to-Head Tournament & Award Ceremony"),
)

ORIENTATION_DESCRIPTIONS = {
    "orientation_1": "Roboracer Orientation 1 ( Competition Rules overview )",
    "orientation_2": ("Roboracer Orientation 2 ( Track set up, Track overview for in-person "
                      "competition, Teams Training )"),
}


def _orientation_fields(key: str, number: int) -> list[Field]:
    return [
        Field(f"{key}.description", "text", ORIENTATION_DESCRIPTIONS[key], "Description",
              "Title of the session on the timeline."),
        Field(f"{key}.date_override", "text", "", "Date override",
              "Free text such as `August 28th`. When set, the computed date is shown struck "
              "through next to it."),
        Field(f"{key}.time_display", "text", "11:00AM - 12:00PM ET", "Time",
              "Shown after the date, e.g. `11:00 AM - 12:00 PM ET`."),
        Field(f"{key}.zoom_link", "url", "", "Meeting link",
              "When set, the session title links to it."),
        Field(f"{key}.slides_link", "url", "", "Slides link",
              f"Slides of orientation {number}, once the session has happened."),
        Field(f"{key}.video_link", "url", "", "Recording link",
              f"Recording of orientation {number}. If it equals the slides link, the "
              "timeline links the folder once."),
    ]


def _competition_day_fields() -> list[Field]:
    out = []
    for key, label, text in COMPETITION_DAYS:
        out += [
            Field(f"competition_days.{key}.enabled", "bool", True, f"{label}: shown",
                  f"Show the \"{text}\" row on the timeline."),
            Field(f"competition_days.{key}.date_override", "text", "", f"{label}: date override",
                  "Free text that replaces the computed date."),
            Field(f"competition_days.{key}.time_display", "text", "", f"{label}: time",
                  "Shown after the date when set."),
        ]
    return out


FIELDS: tuple[Field, ...] = tuple([
    Field("format_version", "int", FORMAT_VERSION, "Format version",
          "Always 1 for this toolkit."),

    # event
    Field("event.conference_name", "text", "CONF", "Conference acronym",
          "e.g. IROS. With the year it forms `{{ conference }}`."),
    Field("event.conference_full_name", "text", "Conference Full Name", "Conference full name",
          "Without the year, e.g. IEEE/RSJ International Conference on Intelligent Robots "
          "and Systems."),
    Field("event.year", "text", "", "Year", "e.g. 2026."),
    Field("event.race_number", "text", "Nth", "Race number",
          "Which RoboRacer race this is, e.g. 31st."),
    Field("event.conference_dates", "text", "Month Day - Day", "Conference dates",
          "As shown on the home page, without the year, e.g. September 27th - 30th."),
    Field("event.conference_url", "url", "", "Conference website"),
    Field("event.conference_logo", "path", "", "Conference logo",
          "Shown on the home page, over the hero photo, e.g. `images/IROS.png`."),
    Field("event.venue_name", "text", "Venue Name", "Venue"),
    Field("event.location", "text", "City, Country", "Location", "City and country of the venue."),
    Field("event.venue_url", "url", "", "Venue website"),
    Field("event.contact_email", "email", "contact@roboracer.ai", "Contact email",
          "Shown in the navigation and on the Registration page."),
    Field("event.domain", "domain", "", "Domain",
          "Custom domain of the built site, e.g. iros2026-race.roboracer.ai. Written to "
          "`docs/CNAME`; empty for none."),

    # home
    Field("home.hero_video", "bool", True, "Hero video",
          "Play roboracer.ai's hero clips behind the title, in the quality the visitor's "
          "screen and connection can carry (from roboracer.ai's media storage); off: the "
          "photo `images/banner.jpg` (or `.png`) instead."),
    Field("home.intro", "markdown", "", "Introduction",
          "The first sentences of the home page, in large type. Empty: \"**Fast cars, no "
          "drivers.** Teams build a 1:10 scale autonomous race car, program it themselves "
          "and race it at {{ conference }}. The goal is simple: be the fastest, and don't "
          "crash.\""),
    Field("home.format_text", "markdown", "", "Race format",
          "The text about the race format on the home page, under the introduction."),
    Field("home.about_image", "path", "", "Picture",
          "Picture beside the race format, e.g. `images/car.png`. Empty: a RoboRacer car."),
    Field("home.about_image_alt", "text", "", "Picture description",
          "What the picture shows, for screen readers."),
    Field("home.sponsors", "list", [], "Sponsors",
          "Logos shown under \"Sponsored By\" on the home page; none hides the section.",
          item=_SPONSOR_ITEM),

    # dates
    Field("dates.race_day", "date", "", "Race day",
          "The day of the head-to-head race. Every other date is computed from it."),
    *[Field(f"dates.offsets.{name}", "int", _OFFSET_DEFAULTS[name], _OFFSET_LABELS[name],
            "Days relative to the race day (negative = before).",
            minimum=-OFFSET_LIMIT, maximum=OFFSET_LIMIT) for name in OFFSET_NAMES],

    # competition days
    *_competition_day_fields(),

    # orientations
    *_orientation_fields("orientation_1", 1),
    *_orientation_fields("orientation_2", 2),

    # registration
    Field("registration.status", "choice", "closed", "Status",
          "`open` shows a live registration button (when the form link is set).",
          choices=("open", "closed")),
    Field("registration.form_link", "url", "", "Registration form"),
    Field("registration.video_demo_form_link", "url", "", "Video demonstration form",
          "When set, the timeline and the Registration page link to it."),
    Field("registration.hardware_list_form_link", "url", "", "Hardware list form",
          "When set, the timeline and the Registration page link to it."),
    Field("registration.open_date_override", "text", "", "Opening date override",
          "Free text such as `August 11th`; the computed date is shown struck through."),
    Field("registration.close_date_override", "text", "", "Closing date override",
          "Free text such as `September 18th`; the computed date is shown struck through."),
    Field("registration.fee_note", "markdown", "", "Fee note",
          "Optional sentence about fees or subsidies on the Registration page."),
    Field("registration.show_participants", "bool", True, "Show participants",
          "List the teams of `teams.json` on the Registration page."),

    # sim racing
    Field("sim_racing.enabled", "bool", False, "Sim Racing League runs",
          "Mention the league on the home, Registration and Getting Started pages."),
    Field("sim_racing.edition", "text", "", "Edition", "e.g. 6th."),
    Field("sim_racing.website_url", "url", "", "League website"),
    Field("sim_racing.registration_url", "url", "", "League registration"),

    # results
    Field("results.show_placeholder", "bool", True, "Show placeholder",
          "Show the placeholder text on the Results page."),
    Field("results.placeholder_text", "text", "Results will be posted after the competition.",
          "Placeholder text"),
    Field("results.time_trial_sheet_link", "url", "", "Time trial sheet",
          "When set, the Results page links to it."),
    Field("results.intro_text", "markdown", "", "Standings introduction",
          "Paragraph under \"Final Standings\" on the Results page."),

    # resources
    Field("resources.extra_markdown", "markdown", "", "Extra resources",
          "Markdown list items appended to the list on the Race Resources page."),

    # organizers
    Field("organizers", "list", [], "Organizers", item=_ORGANIZER_ITEM),

    # schedule
    Field("schedule.timezone_label", "text", "ET", "Time zone label",
          "Shown in the time column headings."),
    Field("schedule.group_size", "int", 4, "Group size",
          "Teams per practice group when groups are assigned automatically.",
          minimum=1, maximum=100),
    Field("schedule.groups", "map", {}, "Practice groups", "Team id -> group label."),
    Field("schedule.days", "list", [], "Days",
          "Ordered days of the Schedule page, shown even before sessions are listed.",
          item=_SCHEDULE_DAY_ITEM),
])

FIELD_BY_KEY = {f.key: f for f in FIELDS}

# Settings an earlier version of the format had: key -> why it went. `validate` reports
# one as a warning (not an unknown key), and `apply_defaults` leaves it out, so the next
# save drops it from event.json.
RETIRED = {
    "event.banner_logo_scale": "the banner composer is gone: the home page shows the plain "
                               "photo and the conference logo separately",
}


# ---------------------------------------------------------------------------
# Placeholders, pages and the other files
# ---------------------------------------------------------------------------

# name -> what it is replaced with
PLACEHOLDERS = {
    "conference": "conference acronym and year, e.g. `IROS 2026`",
    "conference_full": "year and full conference name, e.g. `2026 IEEE/RSJ International "
                       "Conference on Intelligent Robots and Systems`",
    "year": "the year, e.g. `2026`",
    "race_number": "the race number, e.g. `31st`",
    "venue": "the venue name",
    "contact_email": "the contact email address",
}

# Section words of the navigation; a page's `section` decides which item is highlighted.
PAGE_SECTIONS = ("about", "timeline", "schedule", "race", "f1tenth", "reg", "results", "photos")

# Front matter keys of a page in pages/: key -> (type, default, help)
PAGE_KEYS = {
    "title": ("text", "", "Heading of the page and part of the browser title. Required."),
    "short_title": ("text", "", "Shorter name for the browser title; defaults to the title."),
    "section": ("choice", "race", "Navigation item shown as active: "
                + ", ".join(f"`{s}`" for s in PAGE_SECTIONS) + "."),
    "toc": ("bool", False, "The page has a contents list, placed where a line holds only "
            "`[[toc]]`."),
    "numbered_headings": ("bool", False, "Headings are numbered like the general rules."),
}

# Names of the pages the toolkit itself provides; an event page may not reuse them.
TOOLKIT_PAGES = (
    "index", "timeline", "race_schedule", "race_resources", "roboracer_resources",
    "registration", "results", "photos", "rules", "multi_car_sim", "bracket",
)

TEAM_KEYS = {
    "id": ("text", "Stable id, assigned once from the name and never changed. Seeds, "
                   "practice groups and results refer to teams by id."),
    "name": ("text", "Team name as published."),
    "affiliation": ("text", "University or organization; may be empty."),
    "members": ("list of text", "Member names (never emails)."),
}

BRACKET_KEYS = {
    "title": ("text", "Name of the race, for a bracket used without an event. Optional."),
    "format": ("object", "`cars` (cars per race), `uneven` (`topup` or `bye`), `lfHeats` and "
                         "`gfHeats` (heats in the losers and grand final), `points` (points "
                         "per finishing place)."),
    "seeds": ("list of text", "Team ids, best seed first."),
    "scores": ("object", "Team id -> qualifying score shown beside the seed. Optional."),
    "structure": ("text or null", "Bracket structure in text form, or `null` to generate it."),
    "order": ("list of text or null", "Running order of the race ids, or `null` for the default."),
    "timing": ("object", "`date`, `start` (`HH:MM`), `raceMin`, `heatMin`, `clock` (`12` or "
                         "`24`), `breaks` (list of `after`, `min`, `label`)."),
    "results_source": ("object", "`csv_url` (the published results sheet as CSV), "
                                 "`refresh_seconds` (15 to 3600), `frozen` (results are final "
                                 "and stored below), `sheet_names` (optional: team name as "
                                 "written in the sheet -> team id), `sheet_code` (optional: the "
                                 "structure code those names belong to, 8 hex digits)."),
    "results": ("object", "Race id -> list of heats, each a list of team ids in finishing "
                          "order."),
}
BRACKET_FORMAT_KEYS = ("cars", "uneven", "lfHeats", "gfHeats", "points")
BRACKET_TIMING_KEYS = ("date", "start", "raceMin", "heatMin", "clock", "breaks")
BRACKET_SOURCE_KEYS = ("csv_url", "refresh_seconds", "frozen", "sheet_names", "sheet_code")
REFRESH_SECONDS_RANGE = (15, 3600)

GALLERY_KEYS = {
    "intro": ("text", "Sentence above the gallery."),
    "alt": ("text", "Alternative text of the photos, numbered automatically."),
    "credit": ("text", "Photo credit under the gallery."),
    "base_url": ("url", "Where full-size photos (`photos/view/`, `photos/original/`) and full "
                        "videos (`videos/`) are served from."),
    "zip": ("object or null", "`file` and `size_mb` of a download of all photos."),
    "videos": ("list", "`file`, `stem`, `duration`, `size_mb`. The poster and loop are "
                       "`images/gallery/video/<stem>_poster.jpg` and `<stem>_preview.mp4`."),
    "photos": ("list", "`file`, `w`, `h`, `size_mb`. The thumbnail is "
                       "`images/gallery/thumbs/<file>`."),
}

SCHEDULE_COLUMNS = ("Date", "Start", "End", "Session", "Group", "Team", "Notes")

# The folders of an event that are published as they are; every image a setting names
# must be in one of them.
PUBLISHED_FOLDERS = ("images", "maps")
# The only address schemes the site publishes.
SAFE_URL_SCHEMES = ("http", "https", "mailto")

FILES = (
    ("event.json", "public settings, described below"),
    ("teams.json", "public team list"),
    ("schedule.csv", "race schedule: " + ", ".join(SCHEDULE_COLUMNS)),
    ("bracket.json", "bracket format, seeds, timing, results source and results (optional)"),
    ("gallery.json", "photos and videos of the Photos page (optional)"),
    ("pages/*.md", "the event's own pages, e.g. `competition_rules.md` and `faq.md`"),
    ("images/, maps/", "published as they are; `images/banner.jpg` (or `images/banner.png`) is "
                       "the photo behind the home page's hero when the hero video is off "
                       "(`home.hero_video`): a plain photo, no logos on it"),
    ("private/", "never published: `certification.json`, form exports, emails"),
    ("tracks/", "working files for planning the track, not published"),
    ("docs/", "the built site, output of `event-tools build`"),
)


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

def _set_path(data: dict, key: str, value: Any) -> None:
    parts = key.split(".")
    for part in parts[:-1]:
        data = data.setdefault(part, {})
    data[parts[-1]] = value


def _get_path(data: dict, key: str, missing: Any = None) -> Any:
    for part in key.split("."):
        if not isinstance(data, dict) or part not in data:
            return missing
        data = data[part]
    return data


def defaults() -> dict:
    """A complete event.json with every setting at its default."""
    out: dict = {}
    for f in FIELDS:
        _set_path(out, f.key, copy.deepcopy(f.default))
    return out


def item_defaults(f: Field) -> dict:
    """Defaults of one element of a list field."""
    return {i.key: copy.deepcopy(i.default) for i in f.item}


def apply_defaults(settings: dict) -> dict:
    """A copy of settings with every missing setting (and list item key) filled in.

    Keys the schema does not know are kept, so that saving never loses data;
    `validate` reports them. Retired keys (`RETIRED`) are left out.
    """
    out = copy.deepcopy(settings) if isinstance(settings, dict) else {}
    for key in RETIRED:
        parts = key.split(".")
        parent = _get_path(out, ".".join(parts[:-1])) if len(parts) > 1 else out
        if isinstance(parent, dict):
            parent.pop(parts[-1], None)
    for f in FIELDS:
        missing = object()
        value = _get_path(out, f.key, missing)
        if value is missing:
            parent = out
            ok = True
            for part in f.key.split(".")[:-1]:
                if part not in parent:
                    parent[part] = {}
                if not isinstance(parent[part], dict):
                    ok = False
                    break
                parent = parent[part]
            if ok:
                parent[f.name] = copy.deepcopy(f.default)
        elif f.type == "list" and f.item and isinstance(value, list):
            for element in value:
                if isinstance(element, dict):
                    for i in f.item:
                        element.setdefault(i.key, copy.deepcopy(i.default))
    return out


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")
_DOMAIN_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$")
_URL_RE = re.compile(r"^(https?://|mailto:)\S+$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true/false"
    if isinstance(value, (int, float)):
        return "a number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list):
        return "a list"
    if isinstance(value, dict):
        return "an object"
    return type(value).__name__


def url_scheme_problem(value: str) -> str | None:
    """Why an address may not be published (a scheme other than http, https or mailto),
    or None. Addresses without a scheme (relative ones) are fine here."""
    # Browsers ignore white space and control characters inside a scheme.
    cleaned = re.sub(r"[\x00-\x20\x7f]", "", value or "")
    m = _SCHEME_RE.match(cleaned)
    if m and m.group(1).lower() not in SAFE_URL_SCHEMES:
        return (f"{m.group(1).lower()}: addresses are not published; use an http, https or "
                "mailto address")
    return None


def published_path_problem(value: str) -> str | None:
    """Why a file path is not in a published folder (images/ or maps/), or None."""
    first = PurePosixPath(value).parts[0] if value else ""
    if first not in PUBLISHED_FOLDERS or PurePosixPath(value).parts == (first,):
        return ("is not published: only images/ and maps/ are copied to the site, so put the "
                "file in images/")
    return None


def _number_range_problem(f: Field, value) -> str | None:
    lo, hi = f.minimum, f.maximum
    if (lo is not None and value < lo) or (hi is not None and value > hi):
        if lo is not None and hi is not None:
            return f"must be from {lo:g} to {hi:g}, not {value:g}"
        return f"must be at least {lo:g}" if lo is not None else f"must be at most {hi:g}"
    return None


def non_finite_numbers(data, prefix: str = "") -> list[str]:
    """Dotted paths of every NaN or infinite number in data."""
    found = []
    if isinstance(data, float) and not math.isfinite(data):
        found.append(prefix)
    elif isinstance(data, dict):
        for k, v in data.items():
            found += non_finite_numbers(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(data, list):
        for n, v in enumerate(data):
            found += non_finite_numbers(v, f"{prefix}[{n}]")
    return found


def path_problem(value: str) -> str | None:
    """Why a stored path is not a plain path inside the event folder, or None."""
    if "\\" in value:
        return "use / in paths"
    p = PurePosixPath(value)
    if p.is_absolute() or re.match(r"^[A-Za-z]:", value):
        return "must be relative to the event folder"
    if ".." in p.parts:
        return "must stay inside the event folder"
    return None


def _check_value(f: Field, value: Any, where: str, problems: list[Problem]) -> None:
    def err(msg: str) -> None:
        problems.append(Problem("error", where, msg))

    def warn(msg: str) -> None:
        problems.append(Problem("warning", where, msg))

    t = f.type
    if t in STRING_TYPES:
        if not isinstance(value, str):
            err(f"must be text, not {_type_name(value)}")
            return
        if t == "choice" and value not in f.choices:
            err("must be one of " + ", ".join(f.choices))
        elif t == "date":
            if not value:
                warn("not set")
            else:
                try:
                    datetime.strptime(value, "%Y-%m-%d")
                except ValueError:
                    err(f"{value!r} is not a date as YYYY-MM-DD")
        elif t == "email" and value and not _EMAIL_RE.match(value):
            err(f"{value!r} is not an email address")
        elif t == "url" and value:
            why = url_scheme_problem(value)
            if why:
                err(why)
            elif not _URL_RE.match(value):
                warn(f"{value!r} does not start with https://, http:// or mailto:")
        elif t == "domain" and value and not _DOMAIN_RE.match(value):
            err(f"{value!r} is not a domain name (no https://, no slashes)")
        elif t == "path" and value:
            why = path_problem(value)
            if why:
                err(why)
    elif t == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            err(f"must be a whole number, not {_type_name(value)}")
        elif _number_range_problem(f, value):
            err(_number_range_problem(f, value))
    elif t == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            err(f"must be a number, not {_type_name(value)}")
        elif not math.isfinite(value):
            err("must be a finite number")
        elif value <= 0:
            err("must be greater than 0")
        elif _number_range_problem(f, value):
            err(_number_range_problem(f, value))
    elif t == "bool":
        if not isinstance(value, bool):
            err(f"must be true or false, not {_type_name(value)}")
    elif t == "map":
        if not isinstance(value, dict):
            err(f"must be an object, not {_type_name(value)}")
            return
        for k, v in value.items():
            if not isinstance(v, str):
                problems.append(Problem("error", f"{where}.{k}", f"must be text, not {_type_name(v)}"))
    elif t == "list":
        if not isinstance(value, list):
            err(f"must be a list, not {_type_name(value)}")
            return
        known = {i.key: i for i in f.item}
        for n, element in enumerate(value):
            at = f"{where}[{n}]"
            if not isinstance(element, dict):
                problems.append(Problem("error", at, f"must be an object, not {_type_name(element)}"))
                continue
            for k, v in element.items():
                if k not in known:
                    problems.append(Problem("error", f"{at}.{k}", "unknown key"))
                else:
                    _check_value(known[k], v, f"{at}.{k}", problems)


def validate(settings: dict, where: str = "event.json") -> list[Problem]:
    """Check event.json settings against the schema: types, choices, unknown keys.

    Missing keys are not problems (the loader fills in their defaults). File
    existence is checked by `load.check`, which knows the event folder.
    """
    problems: list[Problem] = []
    if not isinstance(settings, dict):
        return [Problem("error", where, f"must be an object, not {_type_name(settings)}")]

    # Unknown keys: walk the settings against the tree of known keys.
    tree: dict = {}
    for f in FIELDS:
        _set_path(tree, f.key, f)

    def walk(data: dict, node: dict, prefix: str) -> None:
        for k, v in data.items():
            key = f"{prefix}{k}"
            if key in RETIRED:
                problems.append(Problem("warning", f"{where}: {key}",
                                        f"no longer used ({RETIRED[key]}); delete it"))
            elif k not in node:
                problems.append(Problem("error", f"{where}: {key}", "unknown key"))
            elif isinstance(node[k], dict):
                if isinstance(v, dict):
                    walk(v, node[k], key + ".")
                else:
                    problems.append(Problem("error", f"{where}: {key}",
                                            f"must be an object, not {_type_name(v)}"))

    walk(settings, tree, "")

    float_keys = {f.key for f in FIELDS if f.type == "float"}
    for key in non_finite_numbers(settings):
        if key not in float_keys and key not in RETIRED:  # float fields say so themselves below
            problems.append(Problem("error", f"{where}: {key}", "must be a finite number"))

    for f in FIELDS:
        missing = object()
        value = _get_path(settings, f.key, missing)
        if value is missing:
            continue
        _check_value(f, value, f"{where}: {f.key}", problems)

    version = settings.get("format_version", FORMAT_VERSION)
    if isinstance(version, int) and not isinstance(version, bool) and version != FORMAT_VERSION:
        problems.append(Problem("error", f"{where}: format_version",
                                f"this toolkit reads format version {FORMAT_VERSION}, not {version}"))
    return problems


def validate_front_matter(meta: dict, where: str) -> list[Problem]:
    """Check the front matter of a page (already parsed into a dict)."""
    problems = []
    for k, v in meta.items():
        if k not in PAGE_KEYS:
            problems.append(Problem("error", where, f"unknown front matter key {k!r} "
                                    f"(known: {', '.join(PAGE_KEYS)})"))
            continue
        t = PAGE_KEYS[k][0]
        if t == "bool" and not isinstance(v, bool):
            problems.append(Problem("error", where, f"{k} must be true or false, not {v!r}"))
        elif t != "bool" and not isinstance(v, str):
            problems.append(Problem("error", where, f"{k} must be text"))
    if not str(meta.get("title", "")).strip():
        problems.append(Problem("error", where, "the front matter needs a title"))
    section = meta.get("section")
    if isinstance(section, str) and section not in PAGE_SECTIONS:
        problems.append(Problem("warning", where, f"section {section!r} is not a navigation "
                                f"item ({', '.join(PAGE_SECTIONS)})"))
    return problems


# ---------------------------------------------------------------------------
# Documentation
# ---------------------------------------------------------------------------

def _md_cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _default_text(f: Field) -> str:
    import json
    if f.type in STRING_TYPES and f.default == "":
        return "(empty)"
    return "`" + json.dumps(f.default, ensure_ascii=False) + "`"


def _field_table(fields, prefix: str = "") -> list[str]:
    lines = ["| Key | Type | Default | Description |", "|---|---|---|---|"]
    for f in fields:
        type_text = f.type
        if f.choices:
            type_text += ": " + ", ".join(f"`{c}`" for c in f.choices)
        desc = f"**{f.label}.**" + (f" {f.help}" if f.help else "")
        if f.minimum is not None and f.maximum is not None:
            desc += f" From {f.minimum:g} to {f.maximum:g}."
        elif f.maximum is not None:
            desc += f" At most {f.maximum:g}."
        lines.append(f"| `{prefix}{f.key}` | {_md_cell(type_text)} | "
                     f"{_md_cell(_default_text(f))} | {_md_cell(desc)} |")
    return lines


def to_markdown() -> str:
    """The text of docs/event-format.md."""
    out = [
        "# The event folder format",
        "",
        "<!-- Generated from event_tools/event/schema.py by "
        "`uv run python -m event_tools.event.schema`. Do not edit by hand. -->",
        "",
        "An event is a folder. Every tool of the toolkit reads and writes files in it, "
        "and `event-tools check` validates it.",
        "",
        "| File | Content |",
        "|---|---|",
    ]
    out += [f"| `{name}` | {_md_cell(text)} |" for name, text in FILES]
    out += [
        "",
        "## `event.json`",
        "",
        f"Public settings, as one JSON object. `format_version` is {FORMAT_VERSION}. A "
        "missing setting takes its default; an unknown key is an error. Paths are "
        "relative to the event folder.",
        "",
        "Types: " + "; ".join(f"**{t}**: {d}" for t, d in TYPES.items()) + ".",
    ]
    for section in SECTIONS:
        fields = [f for f in FIELDS if f.section == section.key]
        out += ["", f"### `{section.key}`: {section.title}", ""]
        if section.help:
            out += [section.help, ""]
        out += _field_table(fields)
        for f in fields:
            if f.item:
                out += ["", f"Each element of `{f.key}`:", ""]
                out += _field_table(f.item)
    out += [
        "",
        "## Placeholders",
        "",
        "Text written by the event (`pages/*.md` and the Markdown settings above) may use "
        "these placeholders, written as `{{ name }}`. Nothing else is interpreted, and an "
        "unknown name is an error. Placeholders inside code are left as they are.",
        "",
        "| Placeholder | Replaced with |",
        "|---|---|",
    ]
    out += [f"| `{{{{ {name} }}}}` | {_md_cell(text)} |" for name, text in PLACEHOLDERS.items()]
    out += [
        "",
        "Links between pages are plain relative addresses such as `rules.html#green-flag` "
        "or `competition_rules.html`.",
        "",
        "## `pages/*.md`",
        "",
        "Each file is one page of the site: `pages/faq.md` becomes `faq.html`. It starts "
        "with front matter, a block of `key: value` lines between two `---` lines, followed "
        "by the page in Markdown. Headings start at `#`. A page may not reuse the name of "
        "a page the toolkit provides (" + ", ".join(f"`{p}`" for p in TOOLKIT_PAGES) + ").",
        "",
        "| Key | Type | Default | Description |",
        "|---|---|---|---|",
    ]
    for key, (t, default, text) in PAGE_KEYS.items():
        d = "(empty)" if default == "" else f"`{str(default).lower() if isinstance(default, bool) else default}`"
        out.append(f"| `{key}` | {t} | {d} | {_md_cell(text)} |")
    out += [
        "",
        "## `teams.json`",
        "",
        "`{\"teams\": [...]}`, one object per team. Public by definition: names only, "
        "never emails.",
        "",
        "| Key | Type | Description |",
        "|---|---|---|",
    ]
    out += [f"| `{k}` | {t} | {_md_cell(d)} |" for k, (t, d) in TEAM_KEYS.items()]
    out += [
        "",
        "## `bracket.json`",
        "",
        "Optional. When present, the Results page shows the bracket and the standings, "
        "and the site gets a full-screen `bracket.html`.",
        "",
        "| Key | Type | Description |",
        "|---|---|---|",
    ]
    out += [f"| `{k}` | {t} | {_md_cell(d)} |" for k, (t, d) in BRACKET_KEYS.items()]
    out += [
        "",
        "## `gallery.json`",
        "",
        "Optional. The Photos page lists these photos and videos.",
        "",
        "| Key | Type | Description |",
        "|---|---|---|",
    ]
    out += [f"| `{k}` | {t} | {_md_cell(d)} |" for k, (t, d) in GALLERY_KEYS.items()]
    out += [
        "",
        "## `schedule.csv`",
        "",
        "Columns `" + ", ".join(SCHEDULE_COLUMNS) + "`. A row with `Team` filled is a "
        "bookable slot; a row without is a shared block. A blank `Date` repeats the day "
        "above.",
        "",
    ]
    return "\n".join(out)


def doc_path():
    from pathlib import Path
    return Path(__file__).resolve().parents[2] / "docs" / "event-format.md"


if __name__ == "__main__":
    target = doc_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(to_markdown(), encoding="utf-8", newline="\n")
    print(f"wrote {target}")
