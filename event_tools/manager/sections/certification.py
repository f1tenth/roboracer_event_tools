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
                      (or is broken: it is never overwritten from here)
POST reset            {mtime} -> {backup, mtime}: a broken state file is kept as a backup
                      in private/ and replaced by an empty state
POST email            {config, team} -> {to, subject, body, kind, status, mailto}
POST emails/export    writes one .eml per registered team into private/emails/
GET  publish/preview  {available, reason, teams, others, teams_mtime, private_mtime}
POST publish          {include_members, hide_members, take_registration, remove,
                      teams_mtime, private_mtime} -> writes teams.json (names only, never an
                      email address; nothing removed unless asked; no id ever changed)

Names and email addresses appear only in these answers and in files under private/.
"""

from __future__ import annotations

import functools
import time
from dataclasses import dataclass, field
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


@dataclass
class Saved:
    """The saved state as the section uses it."""

    config: dict | None             # None when the file is broken
    mtime: float | None
    broken: str | None              # why private/certification.json cannot be read
    exports: list = field(default_factory=list)
    auto: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    processed: object = None


def _load_saved(req) -> Saved:
    """Read, complete and process the saved state. Old ticks are bound to what counts
    (see _certification_helpers.bind_ticks); nothing is written."""
    raw, mtime, broken = ch.read_saved(req.files)
    exports = ch.list_exports(req.files)
    if broken:
        return Saved(None, mtime, broken, exports)
    config, problems = ch.normalize_config(raw if raw is not None else {})
    config, auto, notes = ch.fill_paths(config, req.files, exports, req.event_dir)
    notes = [f"{ch.CONFIG_FILE}: {p} (it was reset)" for p in problems] + notes
    try:
        processed = ch.process(config, req.files)
    except Exception as e:  # noqa: BLE001  (the section must still open and say why)
        processed = ch.Processed(config=config, error=ch.failure("Certification failed", e))
    config = ch.bind_ticks(config, processed)
    processed.config = config
    return Saved(config, mtime, None, exports, auto, notes, processed)


def _saved(req) -> Saved:
    """The saved state for export and publish; 422 when it cannot be used."""
    saved = _load_saved(req)
    if saved.broken:
        raise ApiError(422, f"{saved.broken}. Open the Certification section to start over.")
    if saved.processed.error:
        raise ApiError(422, saved.processed.error)
    return saved


def _publish_refusal(saved: Saved) -> str | None:
    """Why publishing is unavailable now, or None."""
    if saved.broken:
        return f"{saved.broken}. Start over or fix it by hand first."
    p = saved.processed
    if p.error:
        return p.error
    if "registration" in p.missing and not saved.config["manual_teams"]:
        return ("No registration export has been processed, so there is nothing to publish yet: "
                "choose or upload the form exports first (a fresh copy of the event has no "
                "private/ folder).")
    return None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@_guarded
def state(req):
    saved = _load_saved(req)
    return {"config": saved.config, "mtime": saved.mtime, "saved": saved.mtime is not None,
            "broken": saved.broken, "exports": saved.exports, "auto": saved.auto,
            "notes": saved.notes, "patterns": ch.PATTERNS, "email_dir": ch.EMAIL_DIR}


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
    _, _, broken = ch.read_saved(req.files)
    if broken:
        raise ApiError(409, f"{broken}: it was not overwritten. Fix it by hand, or start over "
                       "in the Certification section.", file=ch.CONFIG_FILE)
    mtime = req.files.write_json(ch.CONFIG_FILE, config, private=True,
                                 expected_mtime=req.files.ABSENT if expected is None else expected)
    return {"config": config, "mtime": mtime}


@_guarded
def reset(req):
    """Start over from a broken state file: it is kept as a backup in private/."""
    body = _body(req)
    expected = _mtime(body.get("mtime"), "mtime")
    _, mtime, broken = ch.read_saved(req.files)
    if not broken:
        raise ApiError(400, f"{ch.CONFIG_FILE} is readable: nothing to start over from")
    if expected != mtime:
        raise _changed(req, ch.CONFIG_FILE, private=True)
    content = req.files.read_bytes(ch.CONFIG_FILE, private=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for n in range(1, 100):
        backup = f"private/certification-broken-{stamp}{'' if n == 1 else f'-{n}'}.json"
        if not req.files.exists(backup, private=True):
            break
    req.files.write_bytes(backup, content, private=True, expected_mtime=req.files.ABSENT)
    new = req.files.write_json(ch.CONFIG_FILE, ch.default_config(), private=True,
                               expected_mtime=expected)
    return {"backup": backup, "mtime": new}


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
    saved = _saved(req)
    targets = [t for t in saved.processed.teams if t.registration_matched and t.leader_email]
    if not targets:
        raise ApiError(400, "No registered team has a team-leader email to write to.")
    c = ch.cert()
    ctx = ch.email_context(req.event().settings, saved.config["email"])
    sender = ctx["contact_email"] or ch.DEFAULT_SENDER
    written: list[str] = []
    kinds = {"confirm": 0, "remind": 0}
    for team in targets:
        mail = c.build_email(team, ctx)
        name = ch.eml_name(mail["kind"], team.team_key)
        rel = f"{ch.EMAIL_DIR}/{name}"
        # Replace, never write through: an old file of that name (or a link) goes first.
        req.files.delete(rel, private=True)
        req.files.write_text(rel, c.to_eml(mail, sender), private=True, expected_mtime=req.files.ABSENT)
        written.append(name)
        kinds[mail["kind"]] += 1
    # Emails of an earlier export that this one did not write again (a reminder that is
    # now a confirmation, a team no longer registered) would be misleading: remove them.
    removed = 0
    for entry in req.files.list(ch.EMAIL_DIR, private=True):
        if entry["type"] == "file" and ch._EML_RE.match(entry["name"]) and entry["name"] not in written:
            removed += bool(req.files.delete(entry["path"], private=True))
    return {"folder": ch.EMAIL_DIR, "path": str(req.files.path(ch.EMAIL_DIR, private=True)),
            "written": len(written), "confirm": kinds["confirm"], "remind": kinds["remind"],
            "removed": removed, "files": sorted(written)}


def _publication(req):
    saved = _load_saved(req)
    refusal = _publish_refusal(saved)
    event = req.event()
    certified = [] if refusal else [t for t in saved.processed.teams if t.certified]
    schedule = event.settings.get("schedule") if isinstance(event.settings.get("schedule"), dict) else {}
    aliases = saved.config["aliases"] if saved.config else {}
    pub = ch.publication(certified, event.teams, event.bracket, schedule.get("groups"), aliases)
    return pub, event, saved, refusal


@_guarded
def publish_preview(req):
    pub, event, saved, refusal = _publication(req)
    return {**pub, "available": refusal is None, "reason": refusal,
            "teams_mtime": event.mtimes.get(TEAMS_FILE), "private_mtime": saved.mtime}


def _texts(body: dict, name: str) -> set[str]:
    value = body.get(name) or []
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise ApiError(400, f"{name} must be a list of texts")
    return set(value)


@_guarded
def publish(req):
    """Write teams.json. Nothing leaves it unless named in `remove` (and not in use);
    an id never changes; a team already listed keeps its values unless its key is in
    `take_registration`."""
    body = _body(req)
    include = body.get("include_members", True) is not False
    hide, take, remove = _texts(body, "hide_members"), _texts(body, "take_registration"), _texts(body, "remove")
    pub, event, saved, refusal = _publication(req)
    if refusal:
        raise ApiError(409, refusal)
    if "private_mtime" in body and _mtime(body["private_mtime"], "private_mtime") != saved.mtime:
        raise _changed(req, ch.CONFIG_FILE, private=True)
    others = {o["id"]: o for o in pub["others"]}
    for tid in sorted(remove):
        if tid not in others:
            raise ApiError(400, f"{tid!r} is not a team of teams.json that can be removed here "
                           "(certified teams are not removed)")
        if not others[tid]["removable"]:
            raise ApiError(409, f"{tid!r} cannot be removed: it is used in "
                           f"{' and '.join(others[tid]['used_in'])}")
    expected = _mtime(body.get("teams_mtime"), "teams_mtime")
    req.files.path(TEAMS_FILE)   # refuses a teams.json that leads outside the event folder

    def written(t: dict) -> dict:
        if t["existing"] and t["key"] not in take:
            values = t["current"]
        else:
            values = dict(t["registration"])
            if not include or t["key"] in hide:
                values["members"] = []
        return {"id": t["id"], **values}

    team_of_id = {t["id"]: t for t in pub["teams"]}
    out, placed = [], set()
    for e in event.teams:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str):
            out.append(e)                       # not ours to judge: kept as it is
        elif e["id"] in team_of_id:
            out.append({**ch.kept_entry(e), **written(team_of_id[e["id"]])})
            placed.add(e["id"])
        elif e["id"] not in remove:
            out.append(ch.kept_entry(e))
    out += [written(t) for t in pub["teams"] if t["id"] not in placed]
    if ch.has_email(out):
        raise ApiError(500, "Refused to write teams.json: it would hold an email address.")
    mtime = save_teams(req.event_dir, out,
                       expected_mtime=req.files.ABSENT if expected is None else expected)
    return {"mtime": mtime, "written": len(out), "path": TEAMS_FILE, "members": include}


ROUTES = [
    ("GET", "state", state),
    ("GET", "files", files),
    ("POST", "apply", apply),
    ("POST", "save", save),
    ("POST", "reset", reset),
    ("POST", "email", email),
    ("POST", "emails/export", export_emails),
    ("GET", "publish/preview", publish_preview),
    ("POST", "publish", publish),
]
