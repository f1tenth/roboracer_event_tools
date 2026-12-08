"""Event folder -> the plain data the site templates render.

`build_context(event, warnings)` returns one dict of strings, numbers, booleans, lists
and dicts; the templates turn it into HTML. The logic is ported from `RepositoryUpdater`
in the old `tools/event_manager.py`.

What comes from the event is checked here, so the templates never see it unchecked:
addresses other than http, https and mailto are dropped, images must be files of the
published folders, and team names stay plain text everywhere. Text written by the event
in Markdown is passed on as written: the templates' `markdown` filters expand its
placeholders on the parsed text (`site.placeholders`), never inside code, and always as
plain text. Each problem becomes a build warning.

Top-level names: site, dates, home, timeline, schedule, resources, registration,
results, gallery, rules, pages. The builder adds `page` (one entry of `pages`) for
each page it renders.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from collections import Counter
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from .. import brand
from .. import schedule as sched
from ..bracket import render as bracket_render
from ..event import schema
from ..event.dates import computed_dates, date_problems
from ..event.load import Event, banner_file, markdown_placeholders, parse_front_matter, placeholders
from . import markdown

SITE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = SITE_DIR / "templates"
STATIC_DIR = SITE_DIR / "static"
TOOLKIT_PAGES_DIR = SITE_DIR / "pages"
RULES_DIR = SITE_DIR / "rules"            # the rules submodule; its files are found at call time
RULES_TEXT = "rules_v3.md"
RULES_STYLESHEET = "style.css"
RULES_REPO_URL = "https://github.com/f1tenth/roboracer_rules"

# Heading offsets (docs/design.md, "Heading levels"): event and toolkit pages
# move every heading down two levels; the general rules text, whose title line is
# dropped, moves down one. Either way the first numbered level is a third-level heading.
PAGE_HEADING_OFFSET = 2
RULES_HEADING_OFFSET = 1
NUMBERED_TOP_LEVEL = 3
# style.css numbers from h2 (its h1 is the unnumbered title level).
NUMBERING_SHIFT = NUMBERED_TOP_LEVEL - 2
NUMBERING_CSS = "assets/css/numbered-headings.css"
# Where the brand layer (event_tools/brand) is copied in a built site, and the files of
# it the pages link.
BRAND_HREF = "assets/brand"
FAVICON_ICO = "favicon.ico"   # a copy of the brand favicon at the site root
ASSETS = {
    "fonts_css": f"{BRAND_HREF}/fonts/fonts.css",
    "tokens_css": f"{BRAND_HREF}/tokens.css",
    "site_css": "assets/css/site.css",
    "site_js": "assets/js/site.js",
    "gallery_css": "assets/css/gallery.css",
    "gallery_js": "assets/js/gallery.js",
    "hero_js": "assets/js/hero.js",
    "wordmark": f"{BRAND_HREF}/logo/{brand.LOGOS['wordmark-on-dark']}",
    "stacked_logo": f"{BRAND_HREF}/logo/{brand.LOGOS['stacked-on-dark']}",
    "favicon_svg": f"{BRAND_HREF}/logo/{brand.LOGOS['favicon']}",
    "favicon_ico": FAVICON_ICO,
}
TO_BE_ANNOUNCED = "To be announced"

# The home page's hero video: the clip cycle of roboracer.ai's landing page
# (f1tenth/roboracer-site, src/pages/Landing.tsx, HERO_VIDEO), played from the same
# Cloudflare R2 bucket: the FPV lap's first 5 s once, then three race cuts and the rest
# of the lap, over and over from the first race cut (HERO_LOOP_FROM). Each clip lists its
# encodes as (file, width in px, average Mbit/s, bytes); assets/js/hero.js picks one per
# clip for the screen and the measured connection, as roboracer.ai does. The poster is
# the first clip's first frame, so the video starts without a jump.
HERO_MEDIA_BASE = "https://pub-1174c726236842f08529a0a5cc0c68fb.r2.dev/media/hero/"
HERO_CLIPS = (
    (("hero-fpv-v3-start-960.mp4", 960, 1.56, 979877),
     ("hero-fpv-v3-start-1280.mp4", 1280, 3.17, 1984079),
     ("hero-fpv-v3-start-1920.mp4", 1920, 7.89, 4939005),
     ("hero-fpv-v3-start-2560.mp4", 2560, 11.39, 7132201)),
    (("hero-race-01-960.mp4", 960, 1.94, 2687154),
     ("hero-race-01-1920.mp4", 1920, 6.56, 9082061)),
    (("hero-race-02-960.mp4", 960, 2.07, 3384069),
     ("hero-race-02-1920.mp4", 1920, 7.32, 11952683)),
    (("hero-race-03-960.mp4", 960, 1.56, 1182659),
     ("hero-race-03-1920.mp4", 1920, 5.67, 4305272)),
    (("hero-fpv-v3-rest-960.mp4", 960, 1.74, 6433173),
     ("hero-fpv-v3-rest-1280.mp4", 1280, 3.49, 12887260),
     ("hero-fpv-v3-rest-1920.mp4", 1920, 8.63, 31871819),
     ("hero-fpv-v3-rest-2560.mp4", 2560, 12.26, 45254937)),
)
HERO_LOOP_FROM = 1
HERO_POSTER = "assets/roboracer/hero-poster.webp"
# The home page's introduction when home.intro is empty, and the picture beside the race
# description when home.about_image is (IV 2027's design).
DEFAULT_INTRO = ("**Fast cars, no drivers.** Teams build a 1:10 scale autonomous race car, "
                 "program it themselves and race it at {{ conference }}. The goal is simple: "
                 "be the fastest, and don't crash.")
DEFAULT_ABOUT_IMAGE = ("assets/roboracer/car.webp", "A RoboRacer car")

# Navigation: (section, label, address). A page's section marks its item active.
NAV = (
    ("about", "About", "index.html"),
    ("timeline", "Timeline", "timeline.html"),
    ("schedule", "Schedule", "race_schedule.html"),
    ("race", "Race Resources", "race_resources.html"),
    ("f1tenth", "Getting Started", "roboracer_resources.html"),
    ("reg", "Registration", "registration.html"),
    ("results", "Results", "results.html"),
    ("photos", "Photos", "photos.html"),
)

# Community links of the footer: (label, address, icon name of templates/_icons.html).
# The event's contact email is inserted after the website.
SOCIAL = (
    ("X (Twitter)", "https://x.com/RoboRacerAi", "x"),
    ("RoboRacer website", "https://roboracer.ai/", "website"),
    ("Slack", "https://join.slack.com/t/robo-racer/shared_invite/zt-2sfu4qr7p-3oe27mCnH98muwRR9uEAbg",
     "slack"),
    ("GitHub", "https://github.com/f1tenth", "github"),
)

# Pages the toolkit provides: name -> (title, short title, section). Each has the
# template <name>.html. An empty title means the page draws its own heading.
TOOLKIT_PAGES = {
    "index": ("", "", "about"),
    "timeline": ("", "Timeline", "timeline"),
    "race_schedule": ("Race Day Schedule", "Schedule", "schedule"),
    "race_resources": ("", "Race Resources", "race"),
    "roboracer_resources": ("RoboRacer Resources", "Getting Started", "f1tenth"),
    "registration": ("Registration", "Registration", "reg"),
    "results": ("Results", "Results", "results"),
    "photos": ("Photos and Videos", "Photos", "photos"),
    "rules": ("RoboRacer Rules", "", "race"),
}
NUMBERED_TOOLKIT_PAGES = ("rules",)
# Toolkit pages written in Markdown, in pages/<name>.md next to this module.
TOOLKIT_MARKDOWN_PAGES = ("multi_car_sim",)
# Event pages listed first on the Race Resources page, in this order; the others follow
# by name.
RESOURCE_PAGE_ORDER = ("competition_rules", "faq")

_PLACEHOLDER_RE = re.compile(r"\{\{\s*(.*?)\s*\}\}")


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _warn(warnings: list[str], message: str) -> None:
    if message not in warnings:  # a setting used on several pages is reported once
        warnings.append(message)


# ---------------------------------------------------------------------------
# Checks of what comes from the event
# ---------------------------------------------------------------------------

def safe_url(value, where: str, warnings: list[str]) -> str:
    """The address, or "" (with a warning) when its scheme is not http, https or mailto.
    Addresses without a scheme (relative ones) are kept."""
    url = _text(value)
    why = schema.url_scheme_problem(url) if url else None
    if why:
        _warn(warnings, f"{where}: the link is left out: {why}")
        return ""
    return url


def published_image(event: Event, value, where: str, warnings: list[str]) -> str:
    """The image path, or "" (with a warning) unless it names a regular file of images/
    or maps/ that is not reached through a symbolic link."""
    path = _text(value)
    if not path:
        return ""
    why = schema.path_problem(path) or schema.published_path_problem(path)
    if not why:
        current = event.dir
        for part in PurePosixPath(path).parts:
            current = current / part
            if current.is_symlink():
                why = "is a symbolic link, which is never published"
                break
        else:
            try:
                regular = stat.S_ISREG(os.lstat(current).st_mode)
            except OSError:
                regular = False
            if not regular:
                why = "was not found"
    if why:
        _warn(warnings, f"{where}: the image {path} is left out ({why})")
        return ""
    return path


def markdown_text(value, where: str, warnings: list[str]) -> str:
    """Event-written Markdown, as written; unknown placeholders in it become warnings."""
    text = value if isinstance(value, str) else ""
    for name in markdown_placeholders(text):
        if name not in schema.PLACEHOLDERS:
            _warn(warnings, f"{where}: unknown placeholder {{{{ {name} }}}} left as it is")
    return text


def plain_text(value, values: dict[str, str], where: str, warnings: list[str]) -> str:
    """Plain text (a title) with its placeholders expanded; unknown ones stay, with a warning."""
    def repl(m: re.Match) -> str:
        if m.group(1) in values:
            return values[m.group(1)]
        _warn(warnings, f"{where}: unknown placeholder {{{{ {m.group(1)} }}}} left as it is")
        return m.group(0)
    return _PLACEHOLDER_RE.sub(repl, _text(value))


def shift_headings(css: str, by: int) -> str:
    """Move every hN in a stylesheet by `by` levels at once (h1 -> h2 for by=1)."""
    return re.sub(r"\bh([1-6])\b", lambda m: f"h{int(m.group(1)) + by}", css)


def rules_version(warnings: list[str]) -> str:
    """Short commit of the rules submodule, or "" with a warning."""
    # Only a checked-out submodule has its own .git; without it git would answer for
    # the enclosing repository instead.
    if not (RULES_DIR / ".git").exists():
        warnings.append("rules: the rules submodule is not checked out; the Rules page shows no version")
        return ""
    try:
        done = subprocess.run(["git", "-C", str(RULES_DIR), "rev-parse", "--short=8", "HEAD"],
                              capture_output=True, text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError) as e:
        warnings.append(f"rules: cannot read the rules version with git ({e.__class__.__name__}); "
                        "the Rules page shows no version")
        return ""
    return done.stdout.strip()


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------

def site_context(event: Event, warnings: list[str] | None = None) -> dict:
    warnings = [] if warnings is None else warnings
    s = event.settings
    ev = s.get("event", {})
    values = placeholders(event)
    contact = _text(ev.get("contact_email"))
    social = [{"label": label, "url": url, "icon": icon} for label, url, icon in SOCIAL]
    if contact:
        social.insert(2, {"label": "Email", "url": f"mailto:{contact}", "icon": "email"})
    year = values["year"]
    return {
        "conference": values["conference"],
        "conference_full": values["conference_full"],
        "year": year,
        "race_number": values["race_number"],
        "conference_dates": f"{_text(ev.get('conference_dates'))} {year}".strip(),
        "conference_url": safe_url(ev.get("conference_url"), "event.json: event.conference_url", warnings),
        "venue": {"name": _text(ev.get("venue_name")), "location": _text(ev.get("location")),
                  "url": safe_url(ev.get("venue_url"), "event.json: event.venue_url", warnings)},
        "contact_email": contact,
        "domain": _text(ev.get("domain")),
        "nav": [{"section": sec, "label": label, "href": href} for sec, label, href in NAV],
        "social": social,
        "assets": dict(ASSETS),
        # The browser's interface colour on phones: the top bar's ink.
        "theme_color": brand.token("rr-ink-950"),
        # Values of the placeholders, for the templates' Markdown filters.
        "placeholders": values,
    }


def home_context(event: Event, warnings: list[str]) -> dict:
    s = event.settings
    ev, home, sim = s.get("event", {}), s.get("home", {}), s.get("sim_racing", {})
    logo = published_image(event, ev.get("conference_logo"), "event.json: event.conference_logo", warnings)
    sponsors = []
    for n, sp in enumerate(home.get("sponsors") or []):
        if not isinstance(sp, dict):
            continue
        where = f"event.json: home.sponsors[{n}]"
        image = published_image(event, sp.get("logo"), f"{where}.logo", warnings)
        if image:
            sponsors.append({"name": _text(sp.get("name")), "logo": image,
                             "url": safe_url(sp.get("url"), f"{where}.url", warnings)})
    organizers = []
    for n, o in enumerate(s.get("organizers") or []):
        if not isinstance(o, dict):
            continue
        where = f"event.json: organizers[{n}]"
        person = {k: _text(o.get(k)) for k in ("name", "title", "department", "institution")}
        person["image"] = published_image(event, o.get("image"), f"{where}.image", warnings)
        person["profile_url"] = safe_url(o.get("profile_url"), f"{where}.profile_url", warnings)
        organizers.append(person)
    sim_on = sim.get("enabled") is True
    video = home.get("hero_video") is not False
    about_image = published_image(event, home.get("about_image"), "event.json: home.about_image", warnings)
    intro = _text(home.get("intro")) or DEFAULT_INTRO
    return {
        # The hero's photo: images/banner.jpg, or images/banner.png ("" for none).
        "banner": banner_file(event.dir),
        # Behind the hero's text: the poster under roboracer.ai's clips, or the photo.
        "hero_image": HERO_POSTER if video else banner_file(event.dir),
        "hero_clips": ([[{"src": HERO_MEDIA_BASE + f, "width": w, "mbps": m, "bytes": b}
                         for f, w, m, b in clip] for clip in HERO_CLIPS] if video else []),
        "hero_loop_from": HERO_LOOP_FROM,
        "intro": markdown_text(intro, "event.json: home.intro", warnings),
        "about_image": ({"src": about_image, "alt": _text(home.get("about_image_alt"))} if about_image
                        else {"src": DEFAULT_ABOUT_IMAGE[0], "alt": DEFAULT_ABOUT_IMAGE[1]}),
        "format_text": markdown_text(home.get("format_text"), "event.json: home.format_text", warnings),
        "sim": ({"edition": _text(sim.get("edition")),
                 "website_url": safe_url(sim.get("website_url"), "event.json: sim_racing.website_url",
                                         warnings)} if sim_on else None),
        "logo": ({"src": logo, "url": safe_url(ev.get("conference_url"), "event.json: event.conference_url",
                                              warnings)} if logo else None),
        "sponsors": sponsors,
        # Four organizers per row: a row of photos, then a row of names and titles.
        "organizer_rows": [organizers[i:i + 4] for i in range(0, len(organizers), 4)],
    }


def _date_cell(computed: str, override: str, time: str = "") -> dict:
    """A timeline date: the override replaces the computed date, which is shown struck.
    With neither, the date is to be announced."""
    def with_time(d: str) -> str:
        return f"{d}, {time}" if time else d
    override = _text(override)
    if not (override or computed):
        return {"struck": "", "text": TO_BE_ANNOUNCED}
    return {"struck": with_time(computed) if override and computed else "",
            "text": with_time(override or computed)}


def _session_links(slides: str, video: str) -> list[dict]:
    """The slides and recording links of an orientation row (empty url = plain text)."""
    links = []
    if slides and slides == video:
        links.append({"text": "Slides & Video", "url": slides})  # one folder for both
    elif slides:
        links.append({"text": "Slide", "url": slides})
    elif video:
        links.append({"text": "Slide", "url": ""})
    if slides != video:
        if video:
            links.append({"text": "Video", "url": video})
        elif slides:
            links.append({"text": "Video", "url": ""})
    return links


def timeline_context(event: Event, dates: dict, warnings: list[str] | None = None) -> list[dict]:
    """Rows of the timeline table, in the order they are shown.

    Each row: kind (registration, orientation, competition_day), shaded, date
    ({struck, text}: an overridden computed date is shown struck through), title and
    links (lists of {text, url}; an empty url is plain text).
    """
    warnings = [] if warnings is None else warnings
    s = event.settings
    reg = s.get("registration", {})

    def display(name: str) -> str:
        return dates.get(name, {}).get("display", "")

    def url(section: dict, key: str, where: str) -> str:
        return safe_url(section.get(key), f"event.json: {where}", warnings)

    rows = [{
        "kind": "registration",
        "shaded": True,
        "date": _date_cell(display("registration_open"), reg.get("open_date_override", "")),
        "title": [{"text": "Registration Opens", "url": url(reg, "form_link", "registration.form_link")}],
        "links": [],
    }]

    def orientation(key: str, shaded: bool) -> dict:
        o = s.get(key, {})
        time = _text(o.get("time_display"))
        return {
            "kind": "orientation",
            "shaded": shaded,
            "date": _date_cell(display(key), o.get("date_override", ""), time),
            "title": [{"text": _text(o.get("description")) or schema.ORIENTATION_DESCRIPTIONS[key],
                       "url": url(o, "zoom_link", f"{key}.zoom_link")}],
            "links": _session_links(url(o, "slides_link", f"{key}.slides_link"),
                                    url(o, "video_link", f"{key}.video_link")),
        }

    rows.append(orientation("orientation_1", True))
    # Deadlines that share the registration-close row appear only when the event set a
    # form for them (unlinked when its address was left out).
    title = [{"text": "Registration Closes", "url": ""}]
    for key, label in (("video_demo_form_link", "Video Demonstration Due"),
                       ("hardware_list_form_link", "Hardware List Due")):
        if _text(reg.get(key)):
            title.append({"text": label, "url": url(reg, key, f"registration.{key}")})
    rows.append({
        "kind": "registration",
        "shaded": False,
        "date": _date_cell(display("registration_closes"), reg.get("close_date_override", "")),
        "title": title,
        "links": [],
    })
    rows.append(orientation("orientation_2", False))
    days = s.get("competition_days", {})
    for key, _label, text in schema.COMPETITION_DAYS:
        day = days.get(key, {}) if isinstance(days.get(key), dict) else {}
        if day.get("enabled", True) is False:
            continue
        rows.append({
            "kind": "competition_day",
            "shaded": True,
            "date": _date_cell("", _text(day.get("date_override")) or display(key),
                               _text(day.get("time_display"))),
            "title": [{"text": text, "url": ""}],
            "links": [],
        })
    return rows


def schedule_context(event: Event, warnings: list[str]) -> dict:
    """The Schedule page's content as data: the practice groups and the days.

    The one public function for the schedule content (the Event Manager's preview uses
    it through build_context). It follows event_tools.schedule.render_schedule_markdown
    and render_groups_markdown, but keeps team names as data, so the template prints
    them as plain text. Session and Notes, which the organizer writes in schedule.csv,
    stay Markdown for the template to render. Team ids are shown as the names of
    teams.json.

    Returns {"groups_id", "groups": [{"label", "teams": [names]}], "time_label",
    "days": [{"heading", "id", "table": {"show_group", "rows": [{"time", "group",
    "session", "notes"}]} or None, "bookings": [{"session", "group", "rows": [{"slot",
    "time", "team"}]}], "all_day": [Markdown]}]}.
    """
    sch = event.settings.get("schedule", {})
    names = event.team_names()
    ids: Counter = Counter()  # heading ids, counted over the page as Markdown would

    by_group: dict[str, list[str]] = {}
    groups = sch.get("groups") if isinstance(sch.get("groups"), dict) else {}
    for key, label in groups.items():
        if label:
            by_group.setdefault(str(label), []).append(names.get(key, key))
    group_list = [{"label": label, "teams": sorted(by_group[label], key=str.lower)}
                  for label in sorted(by_group, key=sched._group_sort_key)]
    groups_id = markdown.heading_id("Practice Groups", ids) if group_list else ""

    rows = []
    csv_path = event.dir / "schedule.csv"
    if csv_path.is_file() and not csv_path.is_symlink():  # a linked file is never read
        try:
            rows = sched.load_schedule_csv(csv_path)
        except (OSError, UnicodeDecodeError, ValueError) as e:
            warnings.append(f"schedule.csv: cannot read ({e}); the schedule is left out")
        # Dates are never guessed: an ambiguous or unreadable one is shown as written,
        # and reported here as the Schedule section and `event-tools check` report it.
        for problem in sched.date_problems(rows, event.settings):
            _warn(warnings, f"schedule.csv: {problem['message']}")

    date_order: list[str] = []
    labels: dict[str, list[str]] = {}
    for d in sch.get("days") if isinstance(sch.get("days"), list) else []:
        if not isinstance(d, dict) or not d.get("date"):
            continue
        date, label = str(d["date"]), _text(d.get("label"))
        if date not in labels:
            labels[date] = []
            date_order.append(date)
        if label and label not in labels[date]:
            labels[date].append(label)
    for date in sched._ordered_dates(rows):
        if date and date not in labels:
            labels[date] = []
            date_order.append(date)

    days = []
    for date in date_order:
        day_rows = [r for r in rows if r.date == date]
        blocks = [r for r in day_rows if not r.is_slot and not r.is_all_day]
        slots = [r for r in day_rows if r.is_slot]
        heading = sched._day_heading(date)
        if labels[date]:
            heading = f"{' & '.join(labels[date])} - {heading}"
        table = None
        if blocks:
            table = {"show_group": any(r.group for r in blocks),
                     "rows": [{"time": r.time_range, "group": r.group, "session": r.session,
                               "notes": r.notes} for r in blocks]}
        keys: list[tuple[str, str]] = []
        for r in slots:
            if (r.session, r.group) not in keys:
                keys.append((r.session, r.group))
        bookings = [{"session": session, "group": group,
                     "rows": [{"slot": n, "time": r.time_range, "team": names.get(r.team, r.team)}
                              for n, r in enumerate((r for r in slots
                                                     if (r.session, r.group) == (session, group)), 1)]}
                    for session, group in keys]
        days.append({"heading": heading, "id": markdown.heading_id(heading, ids), "table": table,
                     "bookings": bookings,
                     "all_day": [r.notes or r.session for r in day_rows if r.is_all_day and not r.is_slot]})
    return {
        "groups_id": groups_id,
        "groups": group_list,
        "time_label": f"Time ({_text(sch.get('timezone_label')) or 'ET'})",
        "days": days,
    }


def resources_context(event: Event, pages: list[dict], warnings: list[str]) -> dict:
    """The Race Resources list. pages: the event's own pages (`event_pages`)."""
    s = event.settings
    o1, o2 = s.get("orientation_1", {}), s.get("orientation_2", {})

    def url(section: dict, key: str, where: str) -> str:
        return safe_url(section.get(key), f"event.json: {where}", warnings)

    o1_slides, o1_video = url(o1, "slides_link", "orientation_1.slides_link"), url(
        o1, "video_link", "orientation_1.video_link")
    o2_slides, o2_video = url(o2, "slides_link", "orientation_2.slides_link"), url(
        o2, "video_link", "orientation_2.video_link")
    if o1_slides and o1_slides == o1_video == o2_slides == o2_video:
        orientation = [{"text": "Orientation Slides and Recordings", "url": o1_slides}]
    else:
        orientation = [{"text": text, "url": link} for text, link in (
            ("Orientation 1 Meeting Slides", o1_slides), ("Orientation 1 Recording", o1_video),
            ("Orientation 2 Meeting Slides", o2_slides), ("Orientation 2 Recording", o2_video),
        ) if link]
    resources = s.get("resources") if isinstance(s.get("resources"), dict) else {}
    extra = markdown_text(resources.get("extra_markdown"), "event.json: resources.extra_markdown",
                          warnings).strip()
    return {
        "pages": [{"href": p["file"], "label": p["short_title"]} for p in pages],
        "orientation": orientation,
        "extra": extra,
        "extra_is_list": markdown.is_bullet_list(extra) if extra else False,
    }


def registration_context(event: Event, warnings: list[str]) -> dict:
    s = event.settings
    reg, sim = s.get("registration", {}), s.get("sim_racing", {})
    is_open = reg.get("status") == "open"

    def form(key: str) -> str:
        # A submission button links to its form only while registration is open.
        link = safe_url(reg.get(key), f"event.json: registration.{key}", warnings)
        return link if is_open else ""

    return {
        "is_open": is_open,
        "form_link": form("form_link"),
        "video_link": form("video_demo_form_link"),
        "hardware_list_link": form("hardware_list_form_link"),
        "fee_note": markdown_text(reg.get("fee_note"), "event.json: registration.fee_note", warnings).strip(),
        "sim": ({"edition": _text(sim.get("edition")),
                 "registration_url": safe_url(sim.get("registration_url"),
                                              "event.json: sim_racing.registration_url", warnings)}
                if sim.get("enabled") is True else None),
        "show_participants": reg.get("show_participants") is not False,
        "participants": [
            {"name": _text(t.get("name")), "affiliation": _text(t.get("affiliation")),
             "members": ", ".join(m.strip() for m in t.get("members") or []
                                  if isinstance(m, str) and m.strip())}
            for t in event.teams if isinstance(t, dict)
        ],
        "has_competition_rules": event.page("competition_rules") is not None,
    }


def results_context(event: Event, warnings: list[str]) -> dict:
    res = event.settings.get("results", {})
    try:
        bracket_html = bracket_render.results_block(event)
    except Exception as e:  # the bracket package must never break the rest of the site
        warnings.append(f"bracket: the Results page block failed ({e.__class__.__name__}: {e})")
        bracket_html = ""
    return {
        "show_placeholder": res.get("show_placeholder") is not False,
        "placeholder_text": _text(res.get("placeholder_text")),
        "intro_text": markdown_text(res.get("intro_text"), "event.json: results.intro_text", warnings).strip(),
        "time_trial_link": safe_url(res.get("time_trial_sheet_link"),
                                    "event.json: results.time_trial_sheet_link", warnings),
        # Trusted HTML from event_tools.bracket.render, inserted as it is.
        "bracket_html": bracket_html or "",
    }


def gallery_context(event: Event, warnings: list[str] | None = None) -> dict:
    """The Photos page. Full-size files come from base_url; without one, the items link
    the published files under images/gallery/ and there is no download of all photos.
    File names are percent-encoded in every address."""
    warnings = [] if warnings is None else warnings
    g = event.gallery if isinstance(event.gallery, dict) else {}
    base = safe_url(g.get("base_url"), "gallery.json: base_url", warnings).rstrip("/")

    def remote(*parts: str) -> str:
        return "/".join([base, *(quote(p) for p in parts)])

    videos = []
    for n, v in enumerate((x for x in g.get("videos") or []
                           if isinstance(x, dict) and x.get("file") and x.get("stem")), start=1):
        file, stem = str(v["file"]), str(v["stem"])
        preview = f"images/gallery/video/{quote(stem + '_preview.mp4')}"
        full = remote("videos", file) if base else preview
        videos.append({"index": n, "file": file, "duration": _text(v.get("duration")),
                       "size_mb": v.get("size_mb", ""), "url": full,
                       "poster": f"images/gallery/video/{quote(stem + '_poster.jpg')}",
                       "preview": preview})
    photos = []
    for n, p in enumerate((x for x in g.get("photos") or [] if isinstance(x, dict) and x.get("file")),
                          start=1):
        file = str(p["file"])
        thumb = f"images/gallery/thumbs/{quote(file)}"
        photos.append({"index": n, "file": file, "w": p.get("w", ""), "h": p.get("h", ""),
                       "size_mb": p.get("size_mb", ""),
                       "view": remote("photos", "view", file) if base else thumb,
                       "original": remote("photos", "original", file) if base else thumb,
                       "thumb": thumb})
    zip_ = g.get("zip") if isinstance(g.get("zip"), dict) and g["zip"].get("file") else None
    return {
        "intro": _text(g.get("intro")),
        "alt": _text(g.get("alt")),
        "credit": _text(g.get("credit")),
        "zip": ({"url": remote(str(zip_["file"])), "file": str(zip_["file"]),
                 "size_mb": zip_.get("size_mb", "")} if zip_ and base else None),
        "videos": videos,
        "photos": photos,
        "has_items": bool(videos or photos),
    }


RULES_SUBMODULE = "event_tools/site/rules"   # its path in the toolkit repository
FETCH_RULES_COMMAND = "git submodule update --init --recursive"


def fetch_rules() -> None:
    """Check out the rules submodule when it was never fetched.

    An event repository cloned without `--recursive`, or one whose toolkit was added with
    `git submodule add` alone, has the toolkit but an empty rules folder, and the Rules
    page then shows only a link to the rules repository. Checking the submodule out at
    the commit the toolkit pins leaves the toolkit's `git status` clean. Only the real
    submodule folder, empty, in a toolkit that is a git checkout, is fetched; failures
    (offline, no git) are left to the caller's warning.
    """
    toolkit = SITE_DIR.parents[1]
    if (RULES_DIR != SITE_DIR / "rules" or not RULES_DIR.is_dir() or any(RULES_DIR.iterdir())
            or not (toolkit / ".git").exists()):
        return
    try:
        subprocess.run(["git", "-C", str(toolkit), "submodule", "update", "--init", RULES_SUBMODULE],
                       capture_output=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def rules_context(warnings: list[str]) -> dict:
    path = RULES_DIR / RULES_TEXT
    if not path.is_file():
        fetch_rules()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        warnings.append(f"rules: {RULES_TEXT} not found, so the Rules page shows NO rules, only a "
                        "link to the rules repository. The toolkit's rules submodule is not checked "
                        f"out: run `git -C roboracer_event_tools {FETCH_RULES_COMMAND}` in the event "
                        "folder, then build again")
        return {"markdown": "", "offset": RULES_HEADING_OFFSET, "version": "",
                "repo_url": RULES_REPO_URL}
    # Drop the "# RoboRacer Rules" title line; the page has its own title.
    text = re.sub(r"\A\s*#[ \t]+[^\n]*\n", "", text.replace("\r\n", "\n"))
    return {"markdown": text, "offset": RULES_HEADING_OFFSET, "version": rules_version(warnings),
            "repo_url": RULES_REPO_URL}


def numbering_css(warnings: list[str]) -> str:
    """The rules' numbering stylesheet shifted to the site's heading levels ("" if missing).
    Its comments (rules switched off, and the address of the post it came from) are left
    out, so the built site names no other host."""
    try:
        css = (RULES_DIR / RULES_STYLESHEET).read_text(encoding="utf-8")
    except OSError:
        warnings.append(f"rules: {RULES_STYLESHEET} not found; headings are not numbered")
        return ""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"[ \t]+\n", "\n", css)
    return shift_headings(re.sub(r"\n{3,}", "\n\n", css).strip() + "\n", NUMBERING_SHIFT)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

def _page(name: str, template: str, title: str, short_title: str, section: str, **extra) -> dict:
    return {"name": name, "file": f"{name}.html", "template": template, "title": title,
            "short_title": short_title or title, "section": section,
            "numbered_headings": False, "toc": False, "body": "", **extra}


def event_pages(event: Event, warnings: list[str]) -> list[dict]:
    """The event's own pages, in the order the Race Resources page lists them."""
    reserved = set(schema.TOOLKIT_PAGES) | set(TOOLKIT_MARKDOWN_PAGES)
    values = placeholders(event)
    pages = []
    for p in event.pages:
        where = f"pages/{p.name}.md"
        if p.name in reserved:
            warnings.append(f"{where}: {p.name}.html is a page of the toolkit; this page is not built")
            continue
        if not re.match(r"^[A-Za-z0-9_-]+$", p.name):
            warnings.append(f"{where}: use only letters, digits, - and _ in page file names")
        pages.append(_page(p.name, "page.html", plain_text(p.title, values, where, warnings),
                           plain_text(p.short_title, values, where, warnings), p.section,
                           numbered_headings=p.numbered_headings, toc=p.toc,
                           body=markdown_text(p.body, where, warnings)))
    order = {name: n for n, name in enumerate(RESOURCE_PAGE_ORDER)}
    return sorted(pages, key=lambda p: (order.get(p["name"], len(order)), p["name"]))


def toolkit_markdown_page(name: str) -> dict:
    meta, body, _ = parse_front_matter((TOOLKIT_PAGES_DIR / f"{name}.md").read_text(encoding="utf-8"))
    return _page(name, "page.html", str(meta.get("title", "")), str(meta.get("short_title", "")),
                 str(meta.get("section", "race")), body=body)


def toolkit_pages() -> list[dict]:
    pages = [_page(name, f"{name}.html", title, short, section,
                   numbered_headings=name in NUMBERED_TOOLKIT_PAGES)
             for name, (title, short, section) in TOOLKIT_PAGES.items()]
    return pages + [toolkit_markdown_page(name) for name in TOOLKIT_MARKDOWN_PAGES]


def build_context(event: Event, warnings: list[str] | None = None) -> dict:
    """Everything the templates need, as plain data. Problems are appended to warnings."""
    warnings = [] if warnings is None else warnings
    dates = computed_dates(event.settings)
    for problem in date_problems(event.settings):
        warnings.append(f"event.json: {problem}; the timeline shows {TO_BE_ANNOUNCED.lower()} instead")
    own_pages = event_pages(event, warnings)
    rules = rules_context(warnings)
    rules["numbering_css"] = numbering_css(warnings)
    rules["numbering_css_href"] = NUMBERING_CSS if rules["numbering_css"] else ""
    return {
        "site": site_context(event, warnings),
        "dates": dates,
        "home": home_context(event, warnings),
        "timeline": timeline_context(event, dates, warnings),
        "schedule": schedule_context(event, warnings),
        "resources": resources_context(event, own_pages, warnings),
        "registration": registration_context(event, warnings),
        "results": results_context(event, warnings),
        "gallery": gallery_context(event, warnings),
        "rules": rules,
        "pages": toolkit_pages() + own_pages,
    }
