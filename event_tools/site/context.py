"""Event folder -> the plain data the site templates render.

`build_context(event, warnings)` returns one dict of strings, numbers, booleans, lists
and dicts; the templates turn it into HTML. The logic is ported from `RepositoryUpdater`
in the old `tools/event_manager.py`. Text written by the event (Markdown settings and
pages) comes out with its placeholders expanded and is converted by the templates'
`markdown` filters.

Top-level names: site, dates, home, timeline, schedule, resources, registration,
results, gallery, rules, pages. The builder adds `page` (one entry of `pages`) for
each page it renders.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .. import schedule as sched
from ..bracket import render as bracket_render
from ..event import schema
from ..event.dates import computed_dates
from ..event.load import Event, UnknownPlaceholder, expand, parse_front_matter, placeholders
from . import markdown

SITE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = SITE_DIR / "templates"
STATIC_DIR = SITE_DIR / "static"
TOOLKIT_PAGES_DIR = SITE_DIR / "pages"
RULES_DIR = SITE_DIR / "rules"
RULES_FILE = RULES_DIR / "rules_v3.md"
RULES_STYLE = RULES_DIR / "style.css"
RULES_REPO_URL = "https://github.com/f1tenth/roboracer_rules"

# Heading offsets (PLAN.md, "Heading levels, stated exactly"): event and toolkit pages
# move every heading down two levels; the general rules text, whose title line is
# dropped, moves down one. Either way the first numbered level is a third-level heading.
PAGE_HEADING_OFFSET = 2
RULES_HEADING_OFFSET = 1
NUMBERED_TOP_LEVEL = 3
# style.css numbers from h2 (its h1 is the unnumbered title level).
NUMBERING_SHIFT = NUMBERED_TOP_LEVEL - 2
NUMBERING_CSS = "assets/css/numbered-headings.css"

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

# Icons of the navigation: (label, address, icon classes). The event's contact email
# is inserted after the website.
SOCIAL = (
    ("Twitter", "https://x.com/RoboRacerAi", "icon brands alt fa-twitter"),
    ("Website", "https://roboracer.ai/", "icon solid solo fa-home"),
    ("Slack", "https://join.slack.com/t/robo-racer/shared_invite/zt-2sfu4qr7p-3oe27mCnH98muwRR9uEAbg",
     "icon brands alt fa-slack"),
    ("GitHub", "https://github.com/f1tenth", "icon brands alt fa-github"),
)

# Pages the toolkit provides: name -> (title, short title, section). Each has the
# template <name>.html. An empty title means the page draws its own heading.
TOOLKIT_PAGES = {
    "index": ("", "", "about"),
    "timeline": ("", "Timeline", "timeline"),
    "race_schedule": ("Race Day Schedule", "Schedule", "schedule"),
    "race_resources": ("", "Race Resources", "race"),
    "roboracer_resources": ("Roboracer Resources", "Getting Started", "f1tenth"),
    "registration": ("Registration", "Registration", "reg"),
    "results": ("Results", "Results", "results"),
    "photos": ("Photos and Videos", "Photos", "photos"),
    "rules": ("Roboracer Rules", "", "race"),
}
NUMBERED_TOOLKIT_PAGES = ("rules",)
# Toolkit pages written in Markdown, in pages/<name>.md next to this module.
TOOLKIT_MARKDOWN_PAGES = ("multi_car_sim",)
# Event pages listed first on the Race Resources page, in this order; the others follow
# by name.
RESOURCE_PAGE_ORDER = ("competition_rules", "faq")


def _get(data, *keys, default=""):
    for k in keys:
        if not isinstance(data, dict):
            return default
        data = data.get(k)
    return default if data is None else data


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def expand_text(text: str, event: Event, where: str, warnings: list[str]) -> str:
    """Expand the placeholders; an unknown one is left as it is, with a warning."""
    protected: dict[str, str] = {}
    for _ in range(100):
        try:
            out = expand(text or "", event)
            break
        except UnknownPlaceholder as e:
            warnings.append(f"{where}: unknown placeholder {{{{ {e.name} }}}} left as it is")
            pattern = re.compile(r"\{\{\s*" + re.escape(e.name) + r"\s*\}\}")
            for m in set(pattern.findall(text)):
                key = f"\x00{len(protected)}\x00"
                protected[key] = m
                text = text.replace(m, key)
    else:  # pragma: no cover - would need 100 different unknown names
        return text
    for key, original in protected.items():
        out = out.replace(key, original)
    return out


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

def site_context(event: Event) -> dict:
    s = event.settings
    ev = s.get("event", {})
    values = placeholders(event)
    contact = _text(ev.get("contact_email"))
    social = [{"label": label, "url": url, "icon": icon} for label, url, icon in SOCIAL]
    if contact:
        social.insert(2, {"label": "Email", "url": f"mailto:{contact}",
                          "icon": "icon solid solo fa-envelope"})
    year = values["year"]
    return {
        "conference": values["conference"],
        "conference_full": values["conference_full"],
        "year": year,
        "race_number": values["race_number"],
        "conference_dates": f"{_text(ev.get('conference_dates'))} {year}".strip(),
        "conference_url": _text(ev.get("conference_url")),
        "venue": {"name": _text(ev.get("venue_name")), "location": _text(ev.get("location")),
                  "url": _text(ev.get("venue_url"))},
        "contact_email": contact,
        "domain": _text(ev.get("domain")),
        "nav": [{"section": sec, "label": label, "href": href} for sec, label, href in NAV],
        "social": social,
    }


def home_context(event: Event, warnings: list[str]) -> dict:
    s = event.settings
    ev, home, sim = s.get("event", {}), s.get("home", {}), s.get("sim_racing", {})
    logo = _text(ev.get("conference_logo"))
    sponsors = [
        {"name": _text(sp.get("name")), "logo": _text(sp.get("logo")), "url": _text(sp.get("url"))}
        for sp in home.get("sponsors") or [] if isinstance(sp, dict) and _text(sp.get("logo"))
    ]
    organizers = [
        {k: _text(o.get(k)) for k in ("name", "image", "profile_url", "title", "department",
                                      "institution")}
        for o in s.get("organizers") or [] if isinstance(o, dict)
    ]
    return {
        "format_text": expand_text(_text(home.get("format_text")), event, "event.json: home.format_text",
                                   warnings),
        "sim": ({"edition": _text(sim.get("edition")), "website_url": _text(sim.get("website_url"))}
                if sim.get("enabled") is True else None),
        "logo": {"src": logo, "url": _text(ev.get("conference_url"))} if logo else None,
        "sponsors": sponsors,
        # Four organizers per row: a row of photos, then a row of names and titles.
        "organizer_rows": [organizers[i:i + 4] for i in range(0, len(organizers), 4)],
    }


def _date_cell(computed: str, override: str, time: str = "") -> dict:
    """A timeline date: the override replaces the computed date, which is shown struck."""
    def with_time(d: str) -> str:
        return f"{d}, {time}" if d and time else (d or time)
    override = _text(override)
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


def timeline_context(event: Event, dates: dict) -> list[dict]:
    """Rows of the timeline table, in the order they are shown.

    Each row: kind (registration, orientation, competition_day), shaded, date
    ({struck, text}: an overridden computed date is shown struck through), title and
    links (lists of {text, url}; an empty url is plain text).
    """
    s = event.settings
    reg = s.get("registration", {})

    def display(name: str) -> str:
        return dates.get(name, {}).get("display", "")

    rows = [{
        "kind": "registration",
        "shaded": True,
        "date": _date_cell(display("registration_open"), reg.get("open_date_override", "")),
        "title": [{"text": "Registration Opens", "url": _text(reg.get("form_link"))}],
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
                       "url": _text(o.get("zoom_link"))}],
            "links": _session_links(_text(o.get("slides_link")), _text(o.get("video_link"))),
        }

    rows.append(orientation("orientation_1", True))
    # Deadlines that share the registration-close row appear only with their form link.
    title = [{"text": "Registration Closes", "url": ""}]
    for key, label in (("video_demo_form_link", "Video Demonstration Due"),
                       ("hardware_list_form_link", "Hardware List Due")):
        if _text(reg.get(key)):
            title.append({"text": label, "url": _text(reg.get(key))})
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
        date = _text(day.get("date_override")) or display(key)
        time = _text(day.get("time_display"))
        rows.append({
            "kind": "competition_day",
            "shaded": True,
            "date": {"struck": "", "text": f"{date}, {time}" if date and time else (date or time)},
            "title": [{"text": text, "url": ""}],
            "links": [],
        })
    return rows


def schedule_context(event: Event, warnings: list[str]) -> dict:
    """The schedule as Markdown, from schedule.csv and the practice groups.

    The one exception to "templates render": the Schedule page's tables are Markdown
    made by event_tools.schedule (render_groups_markdown, render_schedule_markdown),
    which the template then converts like any other Markdown (PLAN.md allows this for
    this version). Team ids are shown as the team names of teams.json.
    """
    sch = event.settings.get("schedule", {})
    names = event.team_names()
    groups = sch.get("groups") if isinstance(sch.get("groups"), dict) else {}
    groups_md = sched.render_groups_markdown(groups, names)
    rows = []
    csv_path = event.dir / "schedule.csv"
    if csv_path.is_file():
        try:
            rows = sched.load_schedule_csv(csv_path)
        except (OSError, UnicodeDecodeError, ValueError) as e:
            warnings.append(f"schedule.csv: cannot read ({e}); the schedule is left out")
    for row in rows:  # booking tables show team names, not ids
        row.team = names.get(row.team, row.team)
    days = sch.get("days") if isinstance(sch.get("days"), list) else []
    schedule_md = sched.render_schedule_markdown(rows, _text(sch.get("timezone_label")) or "ET",
                                                 days=days)
    return {"markdown": "\n\n".join(p for p in (groups_md, schedule_md) if p)}


def resources_context(event: Event, pages: list[dict], warnings: list[str]) -> dict:
    """The Race Resources list. pages: the event's own pages (`event_pages`)."""
    s = event.settings
    o1, o2 = s.get("orientation_1", {}), s.get("orientation_2", {})
    o1_slides, o1_video = _text(o1.get("slides_link")), _text(o1.get("video_link"))
    o2_slides, o2_video = _text(o2.get("slides_link")), _text(o2.get("video_link"))
    if o1_slides and o1_slides == o1_video == o2_slides == o2_video:
        orientation = [{"text": "Orientation Slides and Recordings", "url": o1_slides}]
    else:
        orientation = [{"text": text, "url": url} for text, url in (
            ("Orientation 1 Meeting Slides", o1_slides), ("Orientation 1 Recording", o1_video),
            ("Orientation 2 Meeting Slides", o2_slides), ("Orientation 2 Recording", o2_video),
        ) if url]
    extra = expand_text(_text(_get(s, "resources", "extra_markdown")), event,
                        "event.json: resources.extra_markdown", warnings)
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
        return _text(reg.get(key)) if is_open else ""

    return {
        "is_open": is_open,
        "form_link": form("form_link"),
        "video_link": form("video_demo_form_link"),
        "hardware_list_link": form("hardware_list_form_link"),
        "fee_note": expand_text(_text(reg.get("fee_note")), event, "event.json: registration.fee_note",
                                warnings),
        "sim": ({"edition": _text(sim.get("edition")), "registration_url": _text(sim.get("registration_url"))}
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
        "intro_text": expand_text(_text(res.get("intro_text")), event, "event.json: results.intro_text",
                                  warnings),
        "time_trial_link": _text(res.get("time_trial_sheet_link")),
        # Trusted HTML from event_tools.bracket.render, inserted as it is.
        "bracket_html": bracket_html or "",
    }


def gallery_context(event: Event) -> dict:
    g = event.gallery if isinstance(event.gallery, dict) else {}
    base = _text(g.get("base_url")).rstrip("/")
    videos = [
        {
            "index": n, "file": v["file"], "duration": _text(v.get("duration")),
            "size_mb": v.get("size_mb", ""),
            "url": f"{base}/videos/{v['file']}",
            "poster": f"images/gallery/video/{v['stem']}_poster.jpg",
            "preview": f"images/gallery/video/{v['stem']}_preview.mp4",
        }
        for n, v in enumerate((x for x in g.get("videos") or []
                               if isinstance(x, dict) and x.get("file") and x.get("stem")), start=1)
    ]
    photos = [
        {
            "index": n, "file": p["file"], "w": p.get("w", ""), "h": p.get("h", ""),
            "size_mb": p.get("size_mb", ""),
            "view": f"{base}/photos/view/{p['file']}",
            "original": f"{base}/photos/original/{p['file']}",
            "thumb": f"images/gallery/thumbs/{p['file']}",
        }
        for n, p in enumerate((x for x in g.get("photos") or []
                               if isinstance(x, dict) and x.get("file")), start=1)
    ]
    zip_ = g.get("zip") if isinstance(g.get("zip"), dict) and g["zip"].get("file") else None
    return {
        "intro": _text(g.get("intro")),
        "alt": _text(g.get("alt")),
        "credit": _text(g.get("credit")),
        "zip": ({"url": f"{base}/{zip_['file']}", "file": zip_["file"],
                 "size_mb": zip_.get("size_mb", "")} if zip_ else None),
        "videos": videos,
        "photos": photos,
        "has_items": bool(videos or photos),
    }


def rules_context(warnings: list[str]) -> dict:
    try:
        text = RULES_FILE.read_text(encoding="utf-8")
    except OSError:
        warnings.append(f"rules: {RULES_FILE.name} not found (is the rules submodule checked out?); "
                        "the Rules page links to the rules repository instead")
        return {"markdown": "", "offset": RULES_HEADING_OFFSET, "version": "",
                "repo_url": RULES_REPO_URL}
    # Drop the "# RoboRacer Rules" title line; the page has its own title.
    text = re.sub(r"\A\s*#[ \t]+[^\n]*\n", "", text.replace("\r\n", "\n"))
    return {"markdown": text, "offset": RULES_HEADING_OFFSET, "version": rules_version(warnings),
            "repo_url": RULES_REPO_URL}


def numbering_css(warnings: list[str]) -> str:
    """The rules' numbering stylesheet shifted to the site's heading levels ("" if missing)."""
    try:
        css = RULES_STYLE.read_text(encoding="utf-8")
    except OSError:
        warnings.append(f"rules: {RULES_STYLE.name} not found; headings are not numbered")
        return ""
    return shift_headings(css, NUMBERING_SHIFT)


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
    pages = []
    for p in event.pages:
        where = f"pages/{p.name}.md"
        if p.name in reserved:
            warnings.append(f"{where}: {p.name}.html is a page of the toolkit; this page is not built")
            continue
        if not re.match(r"^[A-Za-z0-9_-]+$", p.name):
            warnings.append(f"{where}: use only letters, digits, - and _ in page file names")
        pages.append(_page(p.name, "page.html", p.title, p.short_title, p.section,
                           numbered_headings=p.numbered_headings, toc=p.toc,
                           body=expand_text(p.body, event, where, warnings)))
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
    if not dates:
        warnings.append("event.json: dates.race_day is not a date; the timeline has no computed dates")
    own_pages = event_pages(event, warnings)
    rules = rules_context(warnings)
    rules["numbering_css"] = numbering_css(warnings)
    rules["numbering_css_href"] = NUMBERING_CSS if rules["numbering_css"] else ""
    return {
        "site": site_context(event),
        "dates": dates,
        "home": home_context(event, warnings),
        "timeline": timeline_context(event, dates),
        "schedule": schedule_context(event, warnings),
        "resources": resources_context(event, own_pages, warnings),
        "registration": registration_context(event, warnings),
        "results": results_context(event, warnings),
        "gallery": gallery_context(event),
        "rules": rules,
        "pages": toolkit_pages() + own_pages,
    }
