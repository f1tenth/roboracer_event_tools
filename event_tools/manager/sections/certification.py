"""Certification: certify teams from the three Google Form exports, email the team
leaders and publish the certified teams to teams.json.

The state lives in private/certification.json (see _certification_helpers.py). The UI
keeps a working copy of it: every decision is sent with that copy to `apply`, which
returns the changed copy and the processed result without writing anything; `save`
writes it. Export and publish work from the saved state.

Routes (under /api/sections/certification/):

GET  state            saved state (with the exports found in private/), its mtime, notes
GET  files            the .csv files of private/ and the forms each one matches
POST apply            {config, actions: [...]} -> {config, result, select}; writes nothing
POST save             {config, mtime} -> {config, mtime}; 409 when the file changed on disk
POST email            {config, team} -> {to, subject, body, kind, status, mailto}
POST emails/export    writes one .eml per registered team into private/emails/
GET  publish/preview  what teams.json would hold: {teams, removed, teams_mtime, private_mtime}
POST publish          {include_members, hide_members, keep, teams_mtime, private_mtime}
                      -> writes teams.json (names only, never an email address)

Names and email addresses appear only in these answers and in files under private/.
"""

from __future__ import annotations

import functools
from numbers import Real

from ...event.load import TEAMS_FILE, ChangedOnDisk, save_teams
from ..api import ApiError
from ..files import PathRefused
from . import _certification_helpers as ch

ID = "certification"
TITLE = "Certification"
ORDER = 80
SCRIPT = "certification.js"
HELP = ("Certify teams from the Google Form exports in `private/`: check each team's video "
        "and hardware list, email the team leaders, then publish the certified teams to "
        "`teams.json`. Names and emails never leave `private/`.")


def _guarded(handler):
    """Unexpected failures answer 500 with a message that holds no email address and no
    traceback (the default 500 answer carries the traceback, which could quote data)."""
    @functools.wraps(handler)
    def run(req):
        try:
            return handler(req)
        except (ApiError, ChangedOnDisk, PathRefused, FileNotFoundError):
            raise
        except Exception as e:  # noqa: BLE001
            raise ApiError(500, ch.failure("Certification failed", e)) from None
    return run


def _body(req) -> dict:
    body = req.json()
    if not isinstance(body, dict):
        raise ApiError(400, "send one JSON object")
    return body


def _mtime(value, name: str):
    if value is not None and (isinstance(value, bool) or not isinstance(value, Real)):
        raise ApiError(400, f"{name} must be a number or null")
    return value


def _changed(req, rel: str, private: bool = False) -> ChangedOnDisk:
    return ChangedOnDisk(req.files.path(rel, private=private))


def _saved(req):
    """(config, mtime, processed) from the saved state; 422 when an export is unreadable."""
    raw, mtime = ch.read_saved(req.files)
    config, _ = ch.normalize_config(raw if raw is not None else {})
    config, _, _ = ch.fill_paths(config, req.files, ch.list_exports(req.files), req.event_dir)
    processed = ch.process(config, req.files)
    if processed.error:
        raise ApiError(422, processed.error)
    return config, mtime, processed


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@_guarded
def state(req):
    raw, mtime = ch.read_saved(req.files)
    config, problems = ch.normalize_config(raw if raw is not None else {})
    exports = ch.list_exports(req.files)
    config, auto, notes = ch.fill_paths(config, req.files, exports, req.event_dir)
    notes = [f"{ch.CONFIG_FILE}: {p} (it was reset)" for p in problems] + notes
    return {"config": config, "mtime": mtime, "saved": raw is not None, "exports": exports,
            "auto": auto, "notes": notes, "patterns": ch.PATTERNS, "email_dir": ch.EMAIL_DIR}


@_guarded
def files(req):
    return {"exports": ch.list_exports(req.files)}


@_guarded
def apply(req):
    body = _body(req)
    config = ch.config_from_request(body)
    actions = body.get("actions", [])
    if not isinstance(actions, list):
        raise ApiError(400, "actions must be a list")
    select = None
    for action in actions:
        config, chosen = ch.apply_action(config, action, req.files)
        select = chosen or select
    processed = ch.process(config, req.files)
    return {"config": config, "result": ch.result_json(processed), "select": select}


@_guarded
def save(req):
    body = _body(req)
    config = ch.config_from_request(body)
    expected = _mtime(body.get("mtime"), "mtime")
    if expected is None and req.files.exists(ch.CONFIG_FILE, private=True):
        raise _changed(req, ch.CONFIG_FILE, private=True)
    mtime = req.files.write_json(ch.CONFIG_FILE, config, private=True, expected_mtime=expected)
    return {"config": config, "mtime": mtime}


@_guarded
def email(req):
    body = _body(req)
    config = ch.config_from_request(body)
    key = body.get("team")
    if not isinstance(key, str):
        raise ApiError(400, 'send {"config": ..., "team": team key}')
    processed = ch.process(config, req.files)
    if processed.error:
        raise ApiError(422, processed.error)
    team = processed.by_key.get(key)
    if team is None:
        raise ApiError(404, "no such team (reprocess and try again)")
    if not team.leader_email:
        raise ApiError(400, "This team has no team-leader email on file: it is not matched to "
                       "a registration. Link its submissions to a registration, or add it as "
                       "a manual team.")
    c = ch.cert()
    mail = c.build_email(team, ch.email_context(req.event().settings, config["email"]))
    mail["mailto"] = c.mailto_url(mail["to"], mail["subject"], mail["body"])
    return mail


@_guarded
def export_emails(req):
    config, _, processed = _saved(req)
    targets = [t for t in processed.teams if t.registration_matched and t.leader_email]
    if not targets:
        raise ApiError(400, "No registered team has a team-leader email to write to.")
    c = ch.cert()
    ctx = ch.email_context(req.event().settings, config["email"])
    sender = ctx["contact_email"] or ch.DEFAULT_SENDER
    written: list[str] = []
    kinds = {"confirm": 0, "remind": 0}
    for team in targets:
        mail = c.build_email(team, ctx)
        name = ch.eml_name(mail["kind"], team.team_key)
        req.files.write_text(f"{ch.EMAIL_DIR}/{name}", c.to_eml(mail, sender), private=True)
        written.append(name)
        kinds[mail["kind"]] += 1
    # Emails of an earlier export that this one did not write again (a reminder that is
    # now a confirmation, a team no longer registered) would be misleading: remove them.
    removed = 0
    for entry in req.files.list(ch.EMAIL_DIR, private=True):
        if entry["type"] == "file" and ch._EML_RE.match(entry["name"]) and entry["name"] not in written:
            req.files.path(entry["path"], private=True).unlink()
            removed += 1
    return {"folder": ch.EMAIL_DIR, "path": str(req.files.path(ch.EMAIL_DIR, private=True)),
            "written": len(written), "confirm": kinds["confirm"], "remind": kinds["remind"],
            "removed": removed, "files": sorted(written)}


def _publication(req):
    config, private_mtime, processed = _saved(req)
    event = req.event()
    certified = [t for t in processed.teams if t.certified]
    schedule = event.settings.get("schedule") if isinstance(event.settings.get("schedule"), dict) else {}
    pub = ch.publication(certified, event.teams, event.bracket, schedule.get("groups"))
    return pub, event, private_mtime


@_guarded
def publish_preview(req):
    pub, event, private_mtime = _publication(req)
    return {**pub, "certified": len(pub["teams"]),
            "teams_mtime": event.mtimes.get(TEAMS_FILE), "private_mtime": private_mtime}


@_guarded
def publish(req):
    body = _body(req)
    include = body.get("include_members", True) is not False
    hide = body.get("hide_members") or []
    keep = body.get("keep") or []
    if not (isinstance(hide, list) and isinstance(keep, list)
            and all(isinstance(x, str) for x in hide + keep)):
        raise ApiError(400, "hide_members and keep must be lists of texts")
    pub, event, private_mtime = _publication(req)
    if "private_mtime" in body and _mtime(body["private_mtime"], "private_mtime") != private_mtime:
        raise _changed(req, ch.CONFIG_FILE, private=True)
    expected = _mtime(body.get("teams_mtime"), "teams_mtime")
    current = event.mtimes.get(TEAMS_FILE)
    if expected is None and current is not None:
        raise _changed(req, TEAMS_FILE)
    req.files.path(TEAMS_FILE)   # refuses a teams.json that leads outside the event folder

    def public(t: dict) -> dict:
        show = include and t["key"] not in hide
        return {"id": t["id"], "name": t["name"], "affiliation": t["affiliation"],
                "members": t["members"] if show else []}

    team_of_id = {t["id"]: t for t in pub["teams"]}
    out, placed = [], set()
    for e in event.teams:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str):
            continue
        if e["id"] in team_of_id:
            out.append(public(team_of_id[e["id"]]))
            placed.add(e["id"])
        elif e["id"] in keep:
            out.append(ch.kept_entry(e))
    out += [public(t) for t in pub["teams"] if t["id"] not in placed]
    if ch.has_email(out):
        raise ApiError(500, "Refused to write teams.json: it would hold an email address.")
    mtime = save_teams(req.event_dir, out, expected_mtime=expected)
    return {"mtime": mtime, "written": len(out), "path": TEAMS_FILE, "members": include}


ROUTES = [
    ("GET", "state", state),
    ("GET", "files", files),
    ("POST", "apply", apply),
    ("POST", "save", save),
    ("POST", "email", email),
    ("POST", "emails/export", export_emails),
    ("GET", "publish/preview", publish_preview),
    ("POST", "publish", publish),
]
