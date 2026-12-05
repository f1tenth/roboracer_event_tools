"""Logic of the Certification section; the routes are in certification.py.

The matching and certification rules are those of `event_tools.certification`, used
unchanged. This module adds what the browser section needs around them:

* the state file `private/certification.json`, in the shape of the old tool's
  `certification` block (`csv_paths`, `ticks`, `overrides`, `member_overrides`,
  `manual_teams`, `email`), with CSV paths relative to the event folder;
* finding the three form exports in `private/` by the old file-name patterns;
* processing the exports into plain JSON for the UI;
* the organizer's decisions, applied to a configuration without writing it (the UI
  keeps the working copy and saves it explicitly);
* the email context, the `.eml` export and the public `teams.json`.

`overrides.chosen_submissions` is the one key the old block did not have: ids of
submissions the organizer chose to count instead of a team's latest one.

`event_tools.certification` (and pandas with it) is imported when first needed, so the
manager starts without loading them.

Privacy: names and email addresses go only into the answers of this section's routes
and into files under `private/`. Error messages pass through `redact` first.
"""

from __future__ import annotations

import copy
import fnmatch
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ..api import ApiError
from ..files import PathRefused, clean_relative

CONFIG_FILE = "private/certification.json"
EMAIL_DIR = "private/emails"
PRIVATE = "private"

FORMS = ("registration", "video", "hardware")
SUBMISSION_FORMS = ("video", "hardware")
FORM_LABELS = {
    "registration": "registration",
    "video": "video submission",
    "hardware": "hardware list",
}
# The file names Google Forms exports get, as the old tool looked for them.
PATTERNS = {
    "registration": "*Registration*Form Responses.csv",
    "video": "*VideoSubmission*Form Responses.csv",
    "hardware": "*HardwareList*Form Responses.csv",
}

EMAIL_DEFAULTS = {
    "signature": "RoboRacer Organizing Team",
    "conference_registration_url": "",
    "conference_registration_note": "",
    "confirmation_extra": "",
    "reminder_extra": "",
}
OVERRIDE_LISTS = ("ignored_submissions", "blocked_links", "allowed_links", "chosen_submissions")
DEFAULT_SENDER = "roboracer@example.com"   # the old tool's sender when no contact email is set

_EMAIL_RE = re.compile(r"[^\s,;:()<>\[\]\"'`]+@[^\s,;:()<>\[\]\"'`]+")
_EML_RE = re.compile(r"^(confirm|remind)_.+\.eml$")


def cert():
    """The certification module (imported on first use: it loads pandas)."""
    from ... import certification
    return certification


def redact(text) -> str:
    """text with every email address replaced, for messages that may be shown or logged."""
    return _EMAIL_RE.sub("[email address]", str(text))


def failure(what: str, exc: BaseException) -> str:
    return redact(f"{what}: {type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------
# The configuration (private/certification.json)
# ---------------------------------------------------------------------------

def default_config() -> dict:
    return {
        "csv_paths": {f: "" for f in FORMS},
        "ticks": {},
        "overrides": {
            "submission_links": {},
            "ignored_submissions": [],
            "blocked_links": [],
            "allowed_links": [],
            "chosen_submissions": [],
        },
        "member_overrides": {},
        "manual_teams": [],
        "email": dict(EMAIL_DEFAULTS),
        "aliases": {},
    }


def _text(value) -> str:
    return value if isinstance(value, str) else ("" if value is None else str(value))


def _pair(value) -> list[str] | None:
    """A member [name, email] from a list or tuple of up to two texts."""
    if isinstance(value, (list, tuple)) and len(value) <= 2 and all(
            isinstance(v, str) or v is None for v in value):
        v = [_text(x) for x in value] + ["", ""]
        return [v[0], v[1]]
    return None


def normalize_config(raw) -> tuple[dict, list[str]]:
    """raw (the file, or the UI's working copy) -> (config with every key typed, problems).

    Keys this module does not know are kept as they are. A value of the wrong type is
    replaced by its default and named in `problems` (no personal data in them).
    """
    problems: list[str] = []
    if not isinstance(raw, dict):
        return default_config(), ["the configuration must be one JSON object"]
    out = copy.deepcopy(raw)
    base = default_config()

    def section(key: str, kind):
        value = out.get(key, base[key])
        if not isinstance(value, kind):
            problems.append(f"{key} has the wrong type")
            return copy.deepcopy(base[key])
        return value

    paths = section("csv_paths", dict)
    out["csv_paths"] = {**{f: "" for f in FORMS}, **paths}
    for form in FORMS:
        if not isinstance(out["csv_paths"][form], str):
            problems.append(f"csv_paths.{form} must be text")
            out["csv_paths"][form] = ""

    ticks = {}
    for key, entry in section("ticks", dict).items():
        if not isinstance(entry, dict):
            problems.append("ticks: every entry must be an object")
            continue
        tick = {"video_satisfied": bool(entry.get("video_satisfied", False)),
                "hardware_satisfied": bool(entry.get("hardware_satisfied", False))}
        for form in SUBMISSION_FORMS:
            record = f"{form}_submission"       # the submission the tick approved
            if record in entry:
                if entry[record] is not None and not isinstance(entry[record], str):
                    problems.append(f"ticks: {record} must be a submission id or null")
                    continue
                tick[record] = entry[record]
        ticks[str(key)] = tick
    out["ticks"] = ticks

    aliases = section("aliases", dict)
    if not all(isinstance(v, str) for v in aliases.values()):
        problems.append("aliases must map old team keys to team keys")
        aliases = {}
    out["aliases"] = {str(k): v for k, v in aliases.items() if str(k) != v}

    ov = section("overrides", dict)
    links = ov.get("submission_links", {})
    if not isinstance(links, dict) or not all(isinstance(v, str) for v in links.values()):
        problems.append("overrides.submission_links must map submission ids to team keys")
        links = {}
    ov["submission_links"] = {str(k): v for k, v in links.items()}
    for name in OVERRIDE_LISTS:
        items = ov.get(name, [])
        if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
            problems.append(f"overrides.{name} must be a list of texts")
            items = []
        ov[name] = list(dict.fromkeys(items))
    out["overrides"] = ov

    members = {}
    for key, entry in section("member_overrides", dict).items():
        if not isinstance(entry, dict):
            problems.append("member_overrides: every entry must be an object")
            continue
        added = []
        for m in entry.get("added", []) if isinstance(entry.get("added", []), list) else []:
            pair = _pair(m)
            if pair is None:
                problems.append("member_overrides: an added member must be [name, email]")
                continue
            added.append(pair)
        removed = entry.get("removed", [])
        if not isinstance(removed, list):
            problems.append("member_overrides: removed must be a list")
            removed = []
        members[str(key)] = {**entry, "added": added, "removed": [_text(r) for r in removed]}
    out["member_overrides"] = members

    manual = []
    for entry in section("manual_teams", list):
        if not isinstance(entry, dict) or not isinstance(entry.get("team_key"), str) \
                or not entry["team_key"].strip():
            problems.append("manual_teams: every team needs a team_key")
            continue
        team = dict(entry)
        for k in ("display_name", "affiliation", "leader_name", "leader_email"):
            team[k] = _text(entry.get(k, entry["team_key"] if k == "display_name" else ""))
        pairs = []
        for m in entry.get("members", []) if isinstance(entry.get("members", []), list) else []:
            pair = _pair(m)
            if pair is None:
                problems.append("manual_teams: a member must be [name, email]")
                continue
            pairs.append(pair)
        team["members"] = pairs
        manual.append(team)
    out["manual_teams"] = manual

    email = section("email", dict)
    for k, default in EMAIL_DEFAULTS.items():
        if k not in email:
            email[k] = default
        elif not isinstance(email[k], str):
            problems.append(f"email.{k} must be text")
            email[k] = default
    out["email"] = email
    return out, problems


def config_from_request(body) -> dict:
    """The working configuration a POST sent, checked; ApiError(400) when malformed."""
    if not isinstance(body, dict) or not isinstance(body.get("config"), dict):
        raise ApiError(400, 'send {"config": {...}} (the working certification state)')
    config, problems = normalize_config(body["config"])
    if problems:
        raise ApiError(400, "the certification state sent is malformed: " + "; ".join(problems[:5]))
    for form in FORMS:
        rel = config["csv_paths"][form]
        if rel:
            config["csv_paths"][form] = export_path(rel)
    return config


def read_saved(files) -> tuple[dict | None, float | None, str | None]:
    """(content of private/certification.json or None, its mtime or None, why it cannot
    be read or None). A broken file is reported, never repaired or overwritten here."""
    if not files.exists(CONFIG_FILE, private=True):
        return None, None, None
    mtime = files.mtime(CONFIG_FILE, private=True)
    try:
        data = json.loads(files.read_text(CONFIG_FILE, private=True),
                          parse_constant=_refuse_constant)
    except UnicodeDecodeError:
        return None, mtime, f"{CONFIG_FILE}: not UTF-8 text"
    except json.JSONDecodeError as e:
        return None, mtime, (f"{CONFIG_FILE}: not valid JSON (line {e.lineno}, column {e.colno}: "
                             f"{e.msg})")
    except ValueError as e:
        return None, mtime, f"{CONFIG_FILE}: {e}"
    if not isinstance(data, dict):
        return None, mtime, f"{CONFIG_FILE}: must hold one JSON object"
    return data, mtime, None


def _refuse_constant(token: str):
    raise ValueError(f"{token} is not allowed (strict JSON has no NaN or Infinity)")


# ---------------------------------------------------------------------------
# Form exports in private/
# ---------------------------------------------------------------------------

def export_path(rel: str) -> str:
    """A form export's path, checked: a .csv file inside private/. ApiError otherwise."""
    try:
        clean = clean_relative(rel)
    except PathRefused as e:
        raise ApiError(400, f"not a usable path for a form export: {e}") from None
    parts = clean.split("/")
    if len(parts) < 2 or parts[0] != PRIVATE or not clean.lower().endswith(".csv"):
        raise ApiError(400, "form exports are .csv files in private/")
    return clean


def list_exports(files) -> list[dict]:
    """The .csv files directly inside private/, each with the forms whose name pattern it
    matches: [{path, name, size, mtime, matches}]."""
    out = []
    for entry in files.list(PRIVATE, private=True):
        if entry["type"] != "file" or not entry["name"].lower().endswith(".csv"):
            continue
        matches = [f for f in FORMS if fnmatch.fnmatchcase(entry["name"], PATTERNS[f])]
        out.append({**entry, "matches": matches})
    return out


def fill_paths(config: dict, files, exports: list[dict], event_dir) -> tuple[dict, dict, list[str]]:
    """Resolve the chosen exports: a saved path that is missing (or absolute, from the
    old tool) is replaced, and an empty one filled, with the first export matching the
    form's pattern. Returns (config, {form: True when found automatically}, notes)."""
    config = copy.deepcopy(config)
    event_dir = Path(event_dir).resolve()
    auto: dict[str, bool] = {}
    notes: list[str] = []
    for form in FORMS:
        rel = config["csv_paths"].get(form, "") or ""
        if rel and os.path.isabs(rel):
            try:
                rel = Path(rel).resolve().relative_to(event_dir).as_posix()
            except ValueError:
                notes.append(f"The saved {FORM_LABELS[form]} export lies outside the event "
                             "folder; choose the file again (it goes into private/).")
                rel = ""
        if rel:
            try:
                rel = export_path(rel)
                if not files.path(rel, private=True).is_file():
                    notes.append(f"The saved {FORM_LABELS[form]} export {rel} is missing.")
                    rel = ""
            except (ApiError, PathRefused):
                notes.append(f"The saved {FORM_LABELS[form]} export is not a .csv file in "
                             "private/; choose the file again.")
                rel = ""
        if not rel:
            found = next((e["path"] for e in exports if form in e["matches"]), "")
            if found:
                rel, auto[form] = found, True
        config["csv_paths"][form] = rel
    return config, auto, notes


# ---------------------------------------------------------------------------
# Processing
# ---------------------------------------------------------------------------

def _ts(sub) -> datetime:
    return sub.timestamp or datetime.min


@dataclass
class Processed:
    """One run of the certification logic over the exports and a configuration."""

    config: dict
    teams: list = field(default_factory=list)          # certification.Team, by name
    regs: list = field(default_factory=list)
    videos: list = field(default_factory=list)
    hardware: list = field(default_factory=list)
    ignored: list = field(default_factory=list)        # ignored Submissions, team_key set
    missing: list[str] = field(default_factory=list)   # forms with no export chosen
    error: str | None = None

    @property
    def complete(self) -> bool:
        """All three exports were read: keys that match no team are really orphaned."""
        return not self.missing and not self.error

    @property
    def by_key(self) -> dict:
        return {t.team_key: t for t in self.teams}

    def submission(self, sid: str):
        """(Submission, Team or None, ignored?) for a submission id, or (None, None, False)."""
        for t in self.teams:
            for s in t.all_video + t.all_hardware:
                if s.submission_id == sid:
                    return s, t, False
        for s in self.ignored:
            if s.submission_id == sid:
                return s, self.by_key.get(s.team_key), True
        return None, None, False

    def counted(self, team, form: str):
        """The submission of `form` that counts for team: the latest one, unless the
        organizer chose an older one (build_teams decides it)."""
        return team.latest_video if form == "video" else team.latest_hardware


def bind_ticks(config: dict, p: Processed) -> dict:
    """Ticks saved before ticks recorded what they approved are bound to the submission
    that counts now, so upgrading certifies and un-certifies nobody. Only when all
    exports were read (else nothing counts and the binding would be wrong); ticks of
    keys that match no team stay unbound until they are attached to one."""
    if not p.complete:
        return config
    config = copy.deepcopy(config)
    teams = p.by_key
    for key, tick in config["ticks"].items():
        team = teams.get(key)
        if team is None:
            continue
        for form in SUBMISSION_FORMS:
            if f"{form}_submission" not in tick:
                counted = p.counted(team, form) if tick.get(f"{form}_satisfied") else None
                tick[f"{form}_submission"] = counted.submission_id if counted else None
    return config


def orphans(p: Processed) -> list[dict]:
    """Decisions whose team key matches no registered team any more (a team renamed in
    a later export): ticks, member edits and manual links to it."""
    if not p.complete:
        return []
    config = p.config
    teams = p.by_key
    links = config["overrides"]["submission_links"]
    targets = set(links.values())
    keys = set(config["ticks"]) | set(config["member_overrides"]) | targets
    out = []
    for key in sorted(keys):
        team = teams.get(key)
        if team is not None and (team.registration_matched or key not in targets):
            continue
        tick = config["ticks"].get(key, {})
        edit = config["member_overrides"].get(key, {})
        out.append({
            "key": key,
            "ticks": {f: bool(tick.get(f"{f}_satisfied")) for f in SUBMISSION_FORMS},
            "members": {"added": len(edit.get("added", [])), "removed": len(edit.get("removed", []))},
            "links": sum(1 for v in links.values() if v == key),
        })
    return out


def process(config: dict, files) -> Processed:
    """Load the chosen exports and run certification.build_teams with the decisions."""
    c = cert()
    p = Processed(config=config)
    loaders = {"registration": c.load_registrations, "video": c.load_video_submissions,
               "hardware": c.load_hardware_submissions}
    loaded = {}
    for form in FORMS:
        rel = config["csv_paths"].get(form, "")
        if not rel:
            p.missing.append(form)
            loaded[form] = []
            continue
        try:
            path = files.path(export_path(rel), private=True)
            if not path.is_file():
                raise FileNotFoundError(rel)
            loaded[form] = loaders[form](path)
        except FileNotFoundError:
            p.error = f"The {FORM_LABELS[form]} export {rel} does not exist."
        except Exception as e:  # noqa: BLE001  (a broken export is reported, not raised)
            p.error = failure(f"Could not read the {FORM_LABELS[form]} export {rel}", e)
        if p.error:
            loaded = {f: [] for f in FORMS}
            break
    p.regs, p.videos, p.hardware = loaded["registration"], loaded["video"], loaded["hardware"]
    ov = config["overrides"]
    spare_v, spare_h = copy.deepcopy(p.videos), copy.deepcopy(p.hardware)
    kwargs = {"ticks": config["ticks"], "member_overrides": config["member_overrides"],
              "manual_teams": config["manual_teams"]}
    p.teams = c.build_teams(p.regs, p.videos, p.hardware, overrides=ov, **kwargs)
    ignored = set(ov["ignored_submissions"])
    if ignored & {s.submission_id for s in spare_v + spare_h}:
        # Where the ignored submissions would go, so the UI can show and restore them.
        c.build_teams(p.regs, spare_v, spare_h,
                      overrides={**ov, "ignored_submissions": []}, **kwargs)
        p.ignored = [s for s in spare_v + spare_h if s.submission_id in ignored]
    return p


def match_kind(reason: str) -> str:
    if reason == "Exact team name":
        return "exact"
    if reason.startswith("Member email"):
        return "member_email"
    if reason.startswith("Member name"):
        return "member_name"
    if reason.startswith("Fuzzy team name"):
        return "fuzzy"
    if reason == "Manual override":
        return "manual"
    return "none"


def team_notes(team) -> list[str]:
    """Why a tick no longer holds."""
    return [f"A newer {label} was submitted after the tick: check it and tick again."
            for label, stale in (("video", team.video_stale), ("hardware list", team.hardware_stale))
            if stale]


def team_status(team) -> tuple[str, list[str], str]:
    """(status, waiting_for, reason): certified, waiting (a candidate not yet certified)
    or not_considered (missing the video or the hardware list)."""
    if team.certified:
        return "certified", [], "Certified"
    if team.is_candidate:
        waiting = [k for k, ok in (("registration", team.registration_matched),
                                   ("video", team.video_satisfied),
                                   ("hardware", team.hardware_satisfied)) if not ok]
        return "waiting", waiting, "Waiting"
    if not team.has_video and not team.has_hardware:
        reason = "No video or hardware submission"
    elif not team.has_video:
        reason = "No video submission"
    else:
        reason = "No hardware submission"
    return "not_considered", [], reason


def _sub_json(s, p: Processed, *, counts: bool, ignored: bool) -> dict:
    c = cert()
    ov = p.config["overrides"]
    blocked, allowed = set(ov["blocked_links"]), set(ov["allowed_links"])
    status, reasons = s.link_status(blocked, allowed)
    links = []
    for url in s.links:
        st, rs = c.classify_link(url, blocked, allowed)
        links.append({"url": url, "status": st, "reasons": rs})
    return {
        "id": s.submission_id,
        "form": s.form,
        "submitter_name": s.submitter_name,
        "submitter_email": s.submitter_email,
        "team_name": s.team_name,
        "raw": s.raw_cell,
        "links": links,
        "timestamp": s.timestamp.isoformat() if s.timestamp else None,
        "when": s.timestamp.strftime("%Y-%m-%d %H:%M") if s.timestamp else "no date",
        "match": match_kind(s.match_reason),
        "match_reason": s.match_reason,
        "manual_link": s.submission_id in ov["submission_links"],
        "status": status,
        "reasons": reasons,
        "malicious": bool(s.primary_link) and s.primary_link in blocked,
        "counts": counts,
        "ignored": ignored,
    }


def result_json(p: Processed) -> dict:
    """What the UI shows after processing."""
    c = cert()
    config = p.config
    teams = []
    ignored_by_team: dict[str, list] = {}
    for s in p.ignored:
        ignored_by_team.setdefault(s.team_key, []).append(s)
    for t in p.teams:
        status, waiting, reason = team_status(t)
        subs, ignored = {}, {}
        for form in SUBMISSION_FORMS:
            mine = t.all_video if form == "video" else t.all_hardware
            counted = p.counted(t, form)
            subs[form] = [_sub_json(s, p, counts=s is counted, ignored=False)
                          for s in sorted(mine, key=_ts, reverse=True)]
            ignored[form] = [_sub_json(s, p, counts=False, ignored=True)
                             for s in sorted(ignored_by_team.get(t.team_key, []), key=_ts,
                                             reverse=True) if s.form == form]
        added = {(a[0].strip().lower(), a[1].strip().lower())
                 for a in config["member_overrides"].get(t.team_key, {}).get("added", [])}
        latest = t.latest_video or t.latest_hardware
        requirements = c.requirement_status(t)
        teams.append({
            "key": t.team_key,
            "name": t.display_name,
            "submitted_name": latest.team_name if (latest and not t.registration) else "",
            "affiliation": t.affiliation,
            "manual": t.manual,
            "registered": t.registration_matched,
            "candidate": t.is_candidate,
            "certified": t.certified,
            "status": status,
            "waiting_for": waiting,
            "reason": reason,
            "video_satisfied": t.video_satisfied,
            "hardware_satisfied": t.hardware_satisfied,
            "has_video": t.has_video,
            "has_hardware": t.has_hardware,
            "stale": {"video": t.video_stale, "hardware": t.hardware_stale},
            "reviewed": {f: config["ticks"].get(t.team_key, {}).get(f"{f}_submission")
                         for f in SUBMISSION_FORMS},
            "notes": team_notes(t),
            "leader": {"name": t.leader_name, "email": t.leader_email},
            "members": [{"name": n, "email": e,
                         "added": (n.strip().lower(), (e or "").strip().lower()) in added}
                        for n, e in t.members],
            "submissions": subs,
            "ignored": ignored,
            "requirements": requirements,
            "email_kind": ("confirm" if all(v == c.REQ_CONFIRMED for v in requirements.values())
                           else "remind"),
        })
    registered = [t for t in p.teams if t.registration_matched]
    counts = {
        "registrations": len(p.regs),
        "videos": len(p.videos),
        "hardware": len(p.hardware),
        "teams": len(p.teams),
        "registered": len(registered),
        "candidates": sum(1 for t in p.teams if t.is_candidate),
        "certified": sum(1 for t in p.teams if t.certified),
        "waiting": sum(1 for t in teams if t["status"] == "waiting"),
        "not_considered": sum(1 for t in teams if t["status"] == "not_considered"),
        "ignored": len(p.ignored),
    }
    return {
        "teams": teams,
        "counts": counts,
        "registrations": sorted(({"key": t.team_key, "name": t.display_name} for t in registered),
                                key=lambda r: r["name"].lower()),
        "ignored": [_sub_json(s, p, counts=False, ignored=True) for s in p.ignored],
        "missing": p.missing,
        "error": p.error,
        "complete": p.complete,
        "orphans": orphans(p),
        "aliases": dict(config["aliases"]),
        "files": dict(config["csv_paths"]),
    }


# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------

def _need(action: dict, key: str, kind=str):
    value = action.get(key)
    if not isinstance(value, kind) or (kind is str and not value.strip()):
        raise ApiError(400, f"the action {action.get('type')!r} needs {key!r}")
    return value


def _team(p: Processed, key: str):
    team = p.by_key.get(key)
    if team is None:
        raise ApiError(404, "no such team (reprocess and try again)")
    return team


def _toggle(items: list, value: str, on: bool) -> None:
    if on and value not in items:
        items.append(value)
    if not on:
        while value in items:
            items.remove(value)


def apply_action(config: dict, action, files) -> tuple[dict, str | None]:
    """One decision of the organizer applied to config (a copy is returned).

    Returns (new config, team key to select or None). Nothing is written.
    """
    if not isinstance(action, dict) or not isinstance(action.get("type"), str):
        raise ApiError(400, 'every action is an object with a "type"')
    config = copy.deepcopy(config)
    kind = action["type"]
    ov = config["overrides"]
    c = cert()

    if kind == "files":
        form = action.get("form")
        if form not in FORMS:
            raise ApiError(400, f"form must be one of {', '.join(FORMS)}")
        rel = action.get("path") or ""
        if rel:
            rel = export_path(rel)
            if not files.path(rel, private=True).is_file():
                raise ApiError(404, f"{rel} does not exist")
        config["csv_paths"][form] = rel
        return config, None

    if kind == "email_settings":
        values = _need(action, "values", dict)
        for k, v in values.items():
            if k not in EMAIL_DEFAULTS or not isinstance(v, str):
                raise ApiError(400, f"unknown email setting {k!r} (or not text)")
            config["email"][k] = v
        return config, None

    if kind == "ignore":
        sid = _need(action, "submission")
        on = bool(action.get("value", True))
        if on:
            sub, _, _ = process(config, files).submission(sid)
            if sub is None:
                raise ApiError(404, "no such submission (reprocess and try again)")
            _toggle(ov["chosen_submissions"], sid, False)
        _toggle(ov["ignored_submissions"], sid, on)
        return config, None

    if kind == "malicious":
        sid = _need(action, "submission")
        sub, _, _ = process(config, files).submission(sid)
        if sub is None:
            raise ApiError(404, "no such submission (reprocess and try again)")
        if not sub.primary_link:
            raise ApiError(400, "this submission holds no link")
        on = bool(action.get("value", True))
        _toggle(ov["blocked_links"], sub.primary_link, on)
        if on:
            _toggle(ov["allowed_links"], sub.primary_link, False)
        return config, None

    if kind == "choose":
        p = process(config, files)
        sid = action.get("submission")
        if sid:
            sub, team, ignored = p.submission(sid)
            if sub is None or team is None:
                raise ApiError(404, "no such submission (reprocess and try again)")
            if ignored:
                raise ApiError(400, "this submission is ignored; restore it first")
            form = sub.form
        else:
            team = _team(p, _need(action, "team"))
            form = action.get("form")
            if form not in SUBMISSION_FORMS:
                raise ApiError(400, "form must be video or hardware")
            sub = None
        subs = team.all_video if form == "video" else team.all_hardware
        for s in subs:
            _toggle(ov["chosen_submissions"], s.submission_id, False)
        latest = team.latest_video if form == "video" else team.latest_hardware
        if sub is not None and sub is not latest:
            _toggle(ov["chosen_submissions"], sub.submission_id, True)
        return config, team.team_key

    if kind == "link":
        sid = _need(action, "submission")
        target = action.get("team")
        if target:
            p = process(config, files)
            if p.submission(sid)[0] is None:
                raise ApiError(404, "no such submission (reprocess and try again)")
            team = p.by_key.get(target)
            if team is None or not team.registration_matched:
                raise ApiError(400, "link a submission to a registered team")
            ov["submission_links"][sid] = target
        else:
            ov["submission_links"].pop(sid, None)
        _toggle(ov["chosen_submissions"], sid, False)
        return config, target or None

    if kind == "tick":
        p = process(config, files)
        team = _team(p, _need(action, "team"))
        form = action.get("form")
        if form not in SUBMISSION_FORMS:
            raise ApiError(400, "form must be video or hardware")
        value = bool(action.get("value"))
        counted = p.counted(team, form)
        if value and counted is None and not team.manual:
            raise ApiError(400, "there is no submission to approve")
        entry = dict(config["ticks"].get(team.team_key) or {
            "video_satisfied": team.video_satisfied,
            "hardware_satisfied": team.hardware_satisfied})
        for other in SUBMISSION_FORMS:          # bind what an older tick approved
            if f"{other}_submission" not in entry:
                was = p.counted(team, other) if entry.get(f"{other}_satisfied") else None
                entry[f"{other}_submission"] = was.submission_id if was else None
        entry[f"{form}_satisfied"] = value
        # The tick approves the submission that counts now, and holds only for it.
        entry[f"{form}_submission"] = counted.submission_id if (value and counted) else None
        if not team.manual and not entry["video_satisfied"] and not entry["hardware_satisfied"]:
            config["ticks"].pop(team.team_key, None)
        else:
            config["ticks"][team.team_key] = entry
        return config, team.team_key

    if kind == "member_add":
        key = _need(action, "team")
        _team(process(config, files), key)
        name = _text(action.get("name")).strip()
        email = _text(action.get("email")).strip()
        if not name and not email:
            raise ApiError(400, "give the member a name or an email address")
        edit = config["member_overrides"].setdefault(key, {"added": [], "removed": []})
        edit.setdefault("added", []).append([name, email])
        removed = edit.setdefault("removed", [])
        for token in (name.lower(), email.lower()):
            while token and token in removed:
                removed.remove(token)
        return config, key

    if kind == "member_remove":
        key = _need(action, "team")
        name = _text(action.get("name")).strip()
        email = _text(action.get("email")).strip()
        if not name and not email:
            raise ApiError(400, "say which member to remove (name or email)")
        edit = config["member_overrides"].setdefault(key, {"added": [], "removed": []})
        added = edit.setdefault("added", [])
        at = next((i for i, m in enumerate(added)
                   if m[0].strip().lower() == name.lower() and m[1].strip().lower() == email.lower()),
                  None)
        if at is not None:
            added.pop(at)
        else:
            token = email.lower() or name.lower()
            removed = edit.setdefault("removed", [])
            if token not in removed:
                removed.append(token)
        return config, key

    if kind == "manual_add":
        name = _text(action.get("name")).strip()
        key = c.normalize_team_name(name)
        if not key:
            raise ApiError(400, "a manual team needs a name")
        same = next((m for m in config["manual_teams"] if m["team_key"] == key), None)
        if same is not None:
            raise ApiError(409, f"The manual team \u201c{same['display_name']}\u201d has the same "
                           "name once spaces, case and punctuation are ignored: choose another name.")
        taken = next((t for t in process(config, files).teams
                      if t.team_key == key and t.registration_matched), None)
        if taken is not None:
            raise ApiError(409, f"\u201c{taken.display_name}\u201d is already registered under this "
                           "name (spaces, case and punctuation are ignored): a manual team would "
                           "replace it. Choose another name, or review the registered team.")
        leader_name = _text(action.get("leader_name")).strip()
        leader_email = _text(action.get("leader_email")).strip()
        members = c.parse_member_lines(_text(action.get("members")))
        if leader_name or leader_email:
            members = [(leader_name, leader_email)] + members
        config["manual_teams"].append({
            "team_key": key,
            "display_name": name,
            "affiliation": _text(action.get("affiliation")).strip(),
            "leader_name": leader_name,
            "leader_email": leader_email,
            "members": [list(m) for m in members],
        })
        # A manual team is certified by default: the organizer vouches for it (the
        # ticks approve no particular submission).
        config["ticks"][key] = {"video_satisfied": True, "hardware_satisfied": True,
                                "video_submission": None, "hardware_submission": None}
        return config, key

    if kind == "manual_remove":
        key = _need(action, "team")
        if not any(m["team_key"] == key for m in config["manual_teams"]):
            raise ApiError(400, "only a manual team can be removed")
        config["manual_teams"] = [m for m in config["manual_teams"] if m["team_key"] != key]
        # Its decisions go with it, unless a registered team has the same key (a manual
        # team added before such collisions were refused): those are that team's.
        if not any(t.team_key == key and t.registration_matched
                   for t in process(config, files).teams):
            config["ticks"].pop(key, None)
            config["member_overrides"].pop(key, None)
        return config, None

    if kind == "attach":
        old, new = _need(action, "from"), _need(action, "to")
        p = process(config, files)
        if old not in {o["key"] for o in orphans(p)}:
            raise ApiError(400, "only decisions that match no registered team can be attached")
        team = p.by_key.get(new)
        if team is None or not team.registration_matched or new == old:
            raise ApiError(400, "attach the decisions to a registered team")
        if old in config["ticks"]:
            tick = config["ticks"].pop(old)
            for form in SUBMISSION_FORMS:       # bind an unrecorded tick to what counts now
                if f"{form}_submission" not in tick:
                    counted = p.counted(team, form) if tick.get(f"{form}_satisfied") else None
                    tick[f"{form}_submission"] = counted.submission_id if counted else None
            config["ticks"][new] = tick
        if old in config["member_overrides"]:
            moved = config["member_overrides"].pop(old)
            into = config["member_overrides"].setdefault(new, {"added": [], "removed": []})
            into["added"] = into.get("added", []) + [m for m in moved.get("added", [])
                                                     if m not in into.get("added", [])]
            into["removed"] = list(dict.fromkeys(into.get("removed", []) + moved.get("removed", [])))
        for sid, target in list(ov["submission_links"].items()):
            if target == old:
                ov["submission_links"][sid] = new
        # Remembered, so the team keeps the id it was published under.
        aliases = config["aliases"]
        for k, v in list(aliases.items()):
            if v == old:
                aliases[k] = new
        aliases[old] = new
        aliases.pop(new, None)
        return config, new

    raise ApiError(400, f"unknown action {kind!r}")


# ---------------------------------------------------------------------------
# Emails
# ---------------------------------------------------------------------------

def email_context(settings: dict, email_settings: dict) -> dict:
    """The template context of certification.build_email, as the old tool built it."""
    ev = settings.get("event") if isinstance(settings.get("event"), dict) else {}
    reg = settings.get("registration") if isinstance(settings.get("registration"), dict) else {}
    acronym = _text(ev.get("conference_name")).strip()
    year = _text(ev.get("year")).strip()
    conf_label = " ".join(x for x in (acronym, year) if x)
    event_name = " ".join(x for x in ("Roboracer", acronym, year) if x) or "Roboracer"
    competition = f"{conf_label} RoboRacer Competition".strip() or "RoboRacer Competition"
    em = {**EMAIL_DEFAULTS, **email_settings}
    return {
        "event_name": event_name,
        "competition_name": competition,
        "conf_label": conf_label or "conference",
        "contact_email": _text(ev.get("contact_email")),
        "signature": em["signature"] or EMAIL_DEFAULTS["signature"],
        "conf_reg_url": em["conference_registration_url"],
        "conf_reg_note": em["conference_registration_note"],
        "confirmation_extra": em["confirmation_extra"],
        "reminder_extra": em["reminder_extra"],
        "video_form": _text(reg.get("video_demo_form_link")),
        "hardware_form": _text(reg.get("hardware_list_form_link")),
        "reg_form": _text(reg.get("form_link")),
    }


def eml_name(kind: str, team_key: str) -> str:
    """confirm_<key>.eml: letters and digits of any script kept, the rest one "_"."""
    safe = "".join(ch if unicodedata.category(ch)[0] in "LNM" else "_" for ch in team_key)
    safe = re.sub(r"_+", "_", safe).strip("_") or "team"
    return f"{kind}_{safe}.eml"


# ---------------------------------------------------------------------------
# The public teams.json
# ---------------------------------------------------------------------------

def scrub(text: str) -> str:
    """Public text with any email address taken out (and the brackets it was in)."""
    text = _text(text).strip()
    if not _EMAIL_RE.search(text):
        return text
    text = re.sub(r"[(<\[]\s*[)>\]]", "", _EMAIL_RE.sub("", text))
    return re.sub(r"\s{2,}", " ", text).strip(" ,;")


def public_members(members) -> list[str]:
    """Member names for teams.json: names only, each once, never an email address."""
    names, seen = [], set()
    for name, _ in members:
        n = scrub(name)
        if n and n.lower() not in seen:
            seen.add(n.lower())
            names.append(n)
    return names


def has_email(value) -> bool:
    if isinstance(value, str):
        return bool(_EMAIL_RE.search(value))
    if isinstance(value, dict):
        return any(has_email(v) for v in value.values())
    if isinstance(value, list):
        return any(has_email(v) for v in value)
    return False


PUBLIC_FIELDS = ("name", "affiliation", "members")


def _public_values(team) -> dict:
    """What the registration (or the manual team) says, as teams.json would hold it."""
    return {"name": scrub(team.display_name) or team.team_key, "affiliation": scrub(team.affiliation),
            "members": public_members(team.members)}


def _current_values(entry: dict) -> dict:
    """What an entry of teams.json says now (without any email address)."""
    kept = kept_entry(entry)
    members = kept.get("members") if isinstance(kept.get("members"), list) else []
    return {"name": _text(kept.get("name")), "affiliation": _text(kept.get("affiliation")),
            "members": [m for m in members if isinstance(m, str)]}


def publication(certified: list, existing: list, bracket: dict | None,
                groups: dict | None, aliases: dict | None = None) -> dict:
    """What publishing would write: the certified teams with stable ids.

    An id in teams.json never changes. A certified team is the entry whose id is its
    key, or an old key it was attached from (`aliases`), or whose name normalizes to its
    key or to its name; a team with no entry gets its key as id. For an existing entry
    the preview lists which fields differ from the registration (`differs`); publishing
    keeps the entry's values unless the organizer takes the registration's.

    Returns {"teams": [...certified, in teams.json's order, new ones last by name],
    "others": [...entries of teams.json that are not certified, with where they are
    used; one in use cannot be removed]}.
    """
    c = cert()
    aliases = aliases or {}
    entries = [e for e in existing if isinstance(e, dict) and isinstance(e.get("id"), str)]
    by_id = {e["id"]: e for e in entries}
    by_name: dict[str, str] = {}
    for e in entries:
        by_name.setdefault(c.normalize_team_name(_text(e.get("name"))), e["id"])
    used: set[str] = set()
    assigned: dict[str, str] = {}
    for t in sorted(certified, key=lambda t: t.display_name.lower()):
        candidates = [t.team_key if t.team_key in by_id else None]
        candidates += [old for old, new in aliases.items() if new == t.team_key and old in by_id]
        candidates += [by_name.get(t.team_key), by_name.get(c.normalize_team_name(t.display_name))]
        tid = next((x for x in candidates if x and x not in used), None)
        if tid is None:
            tid, n = t.team_key, 2
            while tid in used or tid in by_id:
                tid, n = f"{t.team_key} {n}", n + 1
        used.add(tid)
        assigned[t.team_key] = tid

    def entry(t) -> dict:
        tid = assigned[t.team_key]
        registration = _public_values(t)
        current = _current_values(by_id[tid]) if tid in by_id else None
        differs = [f for f in PUBLIC_FIELDS if current is not None and current[f] != registration[f]]
        return {"key": t.team_key, "id": tid, "existing": current is not None,
                "registration": registration, "current": current, "differs": differs}

    team_of_id = {assigned[t.team_key]: t for t in certified}
    teams, others = [], []
    refs = _references(bracket, groups)
    for e in entries:
        if e["id"] in team_of_id:
            teams.append(entry(team_of_id.pop(e["id"])))
        else:
            used_in = refs.get(e["id"], [])
            others.append({"id": e["id"], "name": scrub(_text(e.get("name"))), "used_in": used_in,
                           "removable": not used_in})
    teams += [entry(t) for t in sorted(team_of_id.values(), key=lambda t: t.display_name.lower())]
    return {"teams": teams, "others": others}


def _references(bracket: dict | None, groups: dict | None) -> dict[str, list[str]]:
    """team id -> where it is used: bracket.json (seeds, scores, results, the results
    sheet's names) and the practice groups of event.json."""
    refs: dict[str, list[str]] = {}

    def add(tid, where):
        if isinstance(tid, str) and where not in refs.setdefault(tid, []):
            refs[tid].append(where)

    if isinstance(bracket, dict):
        seeds = bracket.get("seeds")
        for tid in seeds if isinstance(seeds, list) else []:
            add(tid, "bracket.json")
        if isinstance(bracket.get("scores"), dict):
            for tid in bracket["scores"]:
                add(tid, "bracket.json")
        results = bracket.get("results") if isinstance(bracket.get("results"), dict) else {}
        for heats in results.values():
            for heat in heats if isinstance(heats, list) else []:
                for tid in heat if isinstance(heat, list) else []:
                    add(tid, "bracket.json")
        source = bracket.get("results_source") if isinstance(bracket.get("results_source"), dict) else {}
        names = source.get("sheet_names") if isinstance(source.get("sheet_names"), dict) else {}
        for tid in names.values():
            add(tid, "bracket.json")
    if isinstance(groups, dict):
        for tid in groups:
            add(tid, "practice groups")
    return refs


def kept_entry(e: dict) -> dict:
    """An entry of teams.json the organizer chose to keep, without email addresses."""
    out = {k: v for k, v in e.items()}
    for k in ("name", "affiliation"):
        if isinstance(out.get(k), str):
            out[k] = scrub(out[k])
    if isinstance(out.get("members"), list):
        out["members"] = [scrub(m) for m in out["members"] if isinstance(m, str) and scrub(m)]
    return out
