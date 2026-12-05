"""The Certification section, through its API on a running manager.

The form exports are synthetic (tests/manager/fixtures/certification/): invented teams
and people, addresses at example.org, in the column order the certification module reads
by position. They hold the awkward cases the matching exists for:

* Velocity Vipers: two video submissions (the later one by another member), hardware
  sent under the spelling "velocity-vipers";
* Team Kestrel (tentative): video sent as "Kestrel" by a member, matched by her email;
* Circuit Breakers: video sent as "Circuit Breakrs" by a non-member (fuzzy name), the
  hardware list typed as text with no link;
* Apex Autonomy: two videos, hardware sent as "Apex" by a member (member email);
* Pit Stop Penguins: only a video (not considered);
* Drift Kings: registered, no submission; its member sent both as "DK Racing" under an
  address the registration does not list (no match: a manual link fixes it);
* Quantum Quokkas: the video link points to an .exe (blocked);
* Torque Titans: hardware sent as "Torque Titans Racing" from another address by a
  member (member name), through a URL shortener (suspicious).
"""

from __future__ import annotations

import email
import json
import os
import re
import shutil
import stat
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import pytest
from bs4 import BeautifulSoup

from event_tools.event.load import check

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "certification"
REG = "Roboracer Registration - Form Responses.csv"
VIDEO = "Roboracer VideoSubmission - Form Responses.csv"
HARDWARE = "Roboracer HardwareList - Form Responses.csv"
BASE = "/api/sections/certification"
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ADDED = {"rosa.diaz@example.org", "uma.singh@example.org", "victor.hugo@example.org",
         "temp.lead@example.org"}


def fixture_emails() -> set[str]:
    found = set()
    for p in FIXTURES.glob("*.csv"):
        found |= {m.lower() for m in EMAIL_RE.findall(p.read_text(encoding="utf-8"))}
    return found


def set_settings(event_dir: Path, **values) -> None:
    """Set dotted keys of event.json (a temporary copy)."""
    path = event_dir / "event.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for key, value in values.items():
        node = data
        *parents, last = key.split(".")
        for part in parents:
            node = node.setdefault(part, {})
        node[last] = value
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


@pytest.fixture
def event(starter_copy) -> Path:
    """A starter event with the three exports in private/ and the email settings set."""
    private = starter_copy / "private"
    private.mkdir()
    for name in (REG, VIDEO, HARDWARE):
        shutil.copy(FIXTURES / name, private / name)
    set_settings(starter_copy, **{
        "event.conference_name": "IV", "event.year": "2027",
        "event.contact_email": "contact@roboracer.ai",
        "registration.form_link": "https://forms.example.org/register",
        "registration.video_demo_form_link": "https://forms.example.org/video",
        "registration.hardware_list_form_link": "https://forms.example.org/hardware",
    })
    return starter_copy


# ---------------------------------------------------------------------------
# A small client for the section's routes
# ---------------------------------------------------------------------------

class Cert:
    def __init__(self, client):
        self.c = client

    def state(self) -> dict:
        r = self.c.get(f"{BASE}/state")
        assert r.status == 200, r.text
        return r.json()

    def apply(self, config, *actions, status=200):
        r = self.c.post(f"{BASE}/apply", {"config": config, "actions": list(actions)})
        assert r.status == status, r.text
        return r.json()

    def save(self, config, mtime, status=200):
        r = self.c.post(f"{BASE}/save", {"config": config, "mtime": mtime})
        assert r.status == status, r.text
        return r.json()

    def start(self):
        """(config, result, mtime) after loading and processing."""
        st = self.state()
        res = self.apply(st["config"])
        return res["config"], res["result"], st["mtime"]


def team(result, key) -> dict:
    found = [t for t in result["teams"] if t["key"] == key]
    assert found, f"no team {key!r} in {[t['key'] for t in result['teams']]}"
    return found[0]


def sub(result, key, form, submitter) -> dict:
    t = team(result, key)
    for s in t["submissions"][form] + t["ignored"][form]:
        if s["submitter_name"] == submitter:
            return s
    raise AssertionError(f"no {form} submission by {submitter} for {key}")


def stop(client) -> None:
    client.server.shutdown()
    client.server.server_close()


# ---------------------------------------------------------------------------
# Exports: found automatically, uploaded, chosen
# ---------------------------------------------------------------------------

def test_exports_are_found_and_can_be_uploaded_and_chosen(run_manager, starter_copy):
    private = starter_copy / "private"
    private.mkdir()
    shutil.copy(FIXTURES / REG, private / REG)
    shutil.copy(FIXTURES / REG, private / "Archive Registration - Form Responses.csv")
    shutil.copy(FIXTURES / VIDEO, private / VIDEO)
    c = run_manager(starter_copy)
    cert = Cert(c)

    st = cert.state()
    assert st["saved"] is False and st["mtime"] is None
    by_name = {e["name"]: e for e in st["exports"]}
    assert by_name[REG]["matches"] == ["registration"]
    assert by_name["Archive Registration - Form Responses.csv"]["matches"] == ["registration"]
    assert by_name[VIDEO]["matches"] == ["video"]
    # the first matching file (by name) is taken, as the old tool did
    assert st["config"]["csv_paths"] == {
        "registration": "private/Archive Registration - Form Responses.csv",
        "video": f"private/{VIDEO}", "hardware": ""}
    assert st["auto"] == {"registration": True, "video": True}

    # the organizer chooses the other registration export
    res = cert.apply(st["config"], {"type": "files", "form": "registration", "path": f"private/{REG}"})
    assert res["config"]["csv_paths"]["registration"] == f"private/{REG}"
    assert res["result"]["missing"] == ["hardware"]
    assert res["result"]["counts"]["hardware"] == 0

    # uploading the hardware export (any name) puts it into private/
    data = (FIXTURES / HARDWARE).read_bytes()
    up = c.post("/api/upload?path=" + quote("private/hardware.csv"), body=data)
    assert up.status == 201, up.text
    assert (private / "hardware.csv").read_bytes() == data
    assert stat.S_IMODE((private / "hardware.csv").stat().st_mode) == 0o600
    listed = c.get(f"{BASE}/files").json()["exports"]
    assert {"path": "private/hardware.csv", "matches": []}.items() <= next(
        e for e in listed if e["name"] == "hardware.csv").items()
    assert c.post("/api/upload?path=" + quote("private/hardware.csv"), body=data).status == 409
    assert c.post("/api/upload?path=" + quote("private/hardware.csv") + "&overwrite=1", body=data).status == 201

    res = cert.apply(res["config"], {"type": "files", "form": "hardware", "path": "private/hardware.csv"})
    assert res["result"]["missing"] == [] and res["result"]["error"] is None
    assert res["result"]["counts"]["hardware"] == 7

    # paths outside private/, or not CSV, are refused
    for bad in ("teams.json", "private/../event.json", "/etc/passwd", "private/notes.txt"):
        cert.apply(res["config"], {"type": "files", "form": "video", "path": bad}, status=400)
    cert.apply(res["config"], {"type": "files", "form": "video", "path": "private/none.csv"}, status=404)

    # the choice is remembered, relative to the event folder
    saved = cert.save(res["config"], None)
    on_disk = json.loads((private / "certification.json").read_text())
    assert on_disk["csv_paths"] == {"registration": f"private/{REG}", "video": f"private/{VIDEO}",
                                    "hardware": "private/hardware.csv"}
    assert stat.S_IMODE((private / "certification.json").stat().st_mode) == 0o600
    st = cert.state()
    assert st["auto"] == {} and st["mtime"] == saved["mtime"]
    assert st["config"]["csv_paths"] == on_disk["csv_paths"]


def test_old_absolute_paths_and_missing_files(run_manager, event):
    (event / "private" / "certification.json").write_text(json.dumps({"csv_paths": {
        "registration": str(event / "private" / REG),
        "video": "/somewhere/else/video.csv",
        "hardware": "private/gone.csv"}}))
    st = Cert(run_manager(event)).state()
    assert st["config"]["csv_paths"] == {"registration": f"private/{REG}", "video": f"private/{VIDEO}",
                                         "hardware": f"private/{HARDWARE}"}
    assert st["auto"] == {"video": True, "hardware": True}
    assert any("outside the event folder" in n for n in st["notes"])
    assert any("private/gone.csv is missing" in n for n in st["notes"])
    # the defaults of the old block are filled in
    assert st["config"]["email"]["signature"] == "RoboRacer Organizing Team"
    assert st["config"]["overrides"]["ignored_submissions"] == []


# ---------------------------------------------------------------------------
# Processing
# ---------------------------------------------------------------------------

def test_processing_matches_the_awkward_cases(run_manager, event):
    _, r, _ = Cert(run_manager(event)).start()
    assert r["error"] is None
    assert r["counts"] == {"registrations": 8, "videos": 10, "hardware": 7, "teams": 9,
                           "registered": 8, "candidates": 7, "certified": 0, "waiting": 7,
                           "not_considered": 2, "ignored": 0}
    assert [x["name"] for x in r["registrations"]] == [
        "Apex Autonomy", "Circuit Breakers", "Drift Kings", "Pit Stop Penguins", "Quantum Quokkas",
        "Team Kestrel (tentative)", "Torque Titans", "Velocity Vipers"]

    vipers = team(r, "velocity vipers")
    assert vipers["status"] == "waiting" and vipers["waiting_for"] == ["video", "hardware"]
    videos = vipers["submissions"]["video"]
    assert [s["submitter_name"] for s in videos] == ["Ben Ortiz", "Ada Quill"]   # latest first
    assert [s["counts"] for s in videos] == [True, False]
    assert videos[0]["status"] == "ok" and videos[0]["reasons"] == ["Trusted host: youtu.be"]
    assert videos[0]["raw"] == "https://youtu.be/vipers-final"
    assert sub(r, "velocity vipers", "hardware", "Cleo Park")["match"] == "exact"   # "velocity-vipers"

    kestrel = sub(r, "team kestrel", "video", "Eva Stone")
    assert kestrel["match"] == "member_email" and kestrel["team_name"] == "Kestrel"
    assert kestrel["submitter_email"] == "eva.stone@example.org"
    breakers = sub(r, "circuit breakers", "video", "Tom Becker")
    assert breakers["match"] == "fuzzy" and breakers["match_reason"].startswith("Fuzzy team name (9")
    typed = sub(r, "circuit breakers", "hardware", "Farah Nadeem")
    assert typed["status"] == "no_link" and typed["links"] == []
    assert typed["raw"].startswith("Jetson Orin Nano")
    assert sub(r, "apex autonomy", "hardware", "Jules Martin")["match"] == "member_email"
    titans = sub(r, "torque titans", "hardware", "Quinn Avery")
    assert titans["match"] == "member_name" and titans["status"] == "suspicious"
    assert "URL shortener hides the destination" in titans["reasons"]
    quokka = sub(r, "quantum quokkas", "video", "Nora Field")
    assert quokka["status"] == "blocked" and quokka["reasons"] == ["Points to an executable/script file"]

    penguins = team(r, "pit stop penguins")
    assert penguins["status"] == "not_considered" and penguins["reason"] == "No hardware submission"
    drift = team(r, "drift kings")
    assert drift["status"] == "not_considered" and drift["reason"] == "No video or hardware submission"
    dk = team(r, "dk racing")
    assert dk["registered"] is False and dk["candidate"] is True and dk["submitted_name"] == "DK Racing"
    assert dk["waiting_for"] == ["registration", "video", "hardware"]
    assert dk["leader"] == {"name": "", "email": ""}
    assert sub(r, "dk racing", "video", "Sam Taylor")["match"] == "none"

    assert vipers["leader"] == {"name": "Ada Quill", "email": "ada.quill@example.org"}
    assert [m["name"] for m in vipers["members"]] == ["Ada Quill", "Ben Ortiz", "Cleo Park"]
    assert vipers["requirements"] == {"registration": "confirmed", "video": "pending", "hardware": "pending"}
    assert vipers["email_kind"] == "remind"


def test_sixty_teams_stay_quick(run_manager, starter_copy):
    private = starter_copy / "private"
    private.mkdir()
    regs = ["Timestamp,Name,Email,Affiliation,Country,Members,Team"]
    vids = ["Timestamp,Name,Email,Team,Link"]
    hws = ["Timestamp,Name,Email,Team,Link"]
    for i in range(60):
        regs.append(f"5/1/2026 10:{i:02d}:00,Lead {i},lead{i}@example.org,University {i},X,"
                    f"Member {i} (member{i}@example.org),Team Number {i}")
        vids.append(f"6/1/2026 10:{i:02d}:00,Lead {i},lead{i}@example.org,Team Number {i},"
                    f"https://youtu.be/v{i}")
        hws.append(f"6/2/2026 10:{i:02d}:00,Member {i},member{i}@example.org,Team Number {i},"
                   f"https://github.com/example-org/hw{i}")
    for name, rows in ((REG, regs), (VIDEO, vids), (HARDWARE, hws)):
        (private / name).write_text("\n".join(rows) + "\n")
    cert = Cert(run_manager(starter_copy))
    started = time.perf_counter()
    config, result, _ = cert.start()
    assert time.perf_counter() - started < 5
    assert result["counts"]["registered"] == 60 and result["counts"]["candidates"] == 60
    started = time.perf_counter()
    cert.apply(config, {"type": "tick", "team": "team number 7", "form": "video", "value": True})
    assert time.perf_counter() - started < 5


# ---------------------------------------------------------------------------
# Decisions persist
# ---------------------------------------------------------------------------

def make_decisions(cert: Cert):
    """Every kind of decision, applied in turn. Returns (config, result)."""
    config, r, _ = cert.start()

    def do(*actions, status=200):
        nonlocal config, r
        res = cert.apply(config, *actions, status=status)
        if status == 200:
            config, r = res["config"], res["result"]
        return res

    do({"type": "tick", "team": "velocity vipers", "form": "video", "value": True},
       {"type": "tick", "team": "velocity vipers", "form": "hardware", "value": True})
    # only the latest counts, unless an older one is chosen
    ada = sub(r, "velocity vipers", "video", "Ada Quill")
    assert do({"type": "choose", "submission": ada["id"]})["select"] == "velocity vipers"
    # ignore Apex's latest video: the earlier one takes over
    jules = sub(r, "apex autonomy", "video", "Jules Martin")
    do({"type": "ignore", "submission": jules["id"]})
    # mark the shortened link malicious
    titans = sub(r, "torque titans", "hardware", "Quinn Avery")
    do({"type": "malicious", "submission": titans["id"]})
    # link both DK Racing submissions to the Drift Kings registration
    dk = team(r, "dk racing")
    res = do({"type": "link", "submission": dk["submissions"]["video"][0]["id"], "team": "drift kings"},
             {"type": "link", "submission": dk["submissions"]["hardware"][0]["id"], "team": "drift kings"})
    assert res["select"] == "drift kings"
    # members
    do({"type": "member_add", "team": "velocity vipers", "name": "Rosa Diaz", "email": "rosa.diaz@example.org"},
       {"type": "member_remove", "team": "velocity vipers", "name": "Cleo Park", "email": "cleo.park@example.org"})
    # manual teams: one added, one added and removed again
    res = do({"type": "manual_add", "name": "Garage Gurus", "affiliation": "Independent",
              "leader_name": "Uma Singh", "leader_email": "uma.singh@example.org",
              "members": "Victor Hugo (victor.hugo@example.org)\n"})
    assert res["select"] == "garage gurus"
    do({"type": "manual_add", "name": "Temp Team", "leader_name": "Temp Lead",
        "leader_email": "temp.lead@example.org"})
    do({"type": "manual_remove", "team": "temp team"})
    do({"type": "manual_add", "name": "Garage Gurus!"}, status=409)   # same key
    return config, r


def check_decisions(r: dict) -> None:
    vipers = team(r, "velocity vipers")
    assert vipers["certified"] and vipers["status"] == "certified"
    counted = [s["submitter_name"] for s in vipers["submissions"]["video"] if s["counts"]]
    assert counted == ["Ada Quill"]
    assert [m["name"] for m in vipers["members"]] == ["Ada Quill", "Ben Ortiz", "Rosa Diaz"]
    assert vipers["members"][2] == {"name": "Rosa Diaz", "email": "rosa.diaz@example.org", "added": True}

    apex = team(r, "apex autonomy")
    assert [s["submitter_name"] for s in apex["submissions"]["video"]] == ["Ivan Petrov"]
    assert [s["submitter_name"] for s in apex["ignored"]["video"]] == ["Jules Martin"]
    assert r["counts"]["ignored"] == 1

    titans = sub(r, "torque titans", "hardware", "Quinn Avery")
    assert titans["status"] == "blocked" and titans["malicious"] is True
    assert titans["reasons"] == ["Manually marked malicious"]

    keys = [t["key"] for t in r["teams"]]
    assert "dk racing" not in keys
    drift = team(r, "drift kings")
    assert drift["status"] == "waiting" and drift["waiting_for"] == ["video", "hardware"]
    linked = drift["submissions"]["video"][0]
    assert linked["match"] == "manual" and linked["manual_link"] is True

    gurus = team(r, "garage gurus")
    assert gurus["manual"] and gurus["certified"] and gurus["affiliation"] == "Independent"
    assert gurus["leader"] == {"name": "Uma Singh", "email": "uma.singh@example.org"}
    assert [(m["name"], m["email"]) for m in gurus["members"]] == [
        ("Uma Singh", "uma.singh@example.org"), ("Victor Hugo", "victor.hugo@example.org")]
    assert "temp team" not in keys
    assert r["counts"]["certified"] == 2


def test_every_decision_persists_across_a_restart(run_manager, event):
    first = run_manager(event)
    config, r = make_decisions(Cert(first))
    check_decisions(r)
    saved = Cert(first).save(config, None)

    on_disk = json.loads((event / "private" / "certification.json").read_text())
    assert set(on_disk) >= {"csv_paths", "ticks", "overrides", "member_overrides", "manual_teams", "email"}
    assert on_disk["ticks"]["velocity vipers"] == {"video_satisfied": True, "hardware_satisfied": True}
    assert on_disk["overrides"]["blocked_links"] == ["https://bit.ly/titans-hw"]
    assert len(on_disk["overrides"]["submission_links"]) == 2
    assert on_disk["member_overrides"]["velocity vipers"] == {
        "added": [["Rosa Diaz", "rosa.diaz@example.org"]], "removed": ["cleo.park@example.org"]}
    assert [m["team_key"] for m in on_disk["manual_teams"]] == ["garage gurus"]

    stop(first)
    second = Cert(run_manager(event))
    st = second.state()
    assert st["mtime"] == saved["mtime"] and st["config"] == saved["config"]
    check_decisions(second.apply(st["config"])["result"])

    # the old module builds the same certified teams from the saved block
    from event_tools import certification
    block = dict(on_disk)
    block["csv_paths"] = {k: str(event / v) for k, v in on_disk["csv_paths"].items()}
    certified = sorted(t.team_key for t in certification.teams_from_config(block) if t.certified)
    assert certified == ["garage gurus", "velocity vipers"]


def test_undoing_decisions(run_manager, event):
    cert = Cert(run_manager(event))
    config, r = make_decisions(cert)
    jules = sub(r, "apex autonomy", "video", "Jules Martin")
    titans = sub(r, "torque titans", "hardware", "Quinn Avery")
    linked = team(r, "drift kings")["submissions"]["video"][0]
    res = cert.apply(config,
                     {"type": "ignore", "submission": jules["id"], "value": False},
                     {"type": "malicious", "submission": titans["id"], "value": False},
                     {"type": "link", "submission": linked["id"], "team": None},
                     {"type": "choose", "team": "velocity vipers", "form": "video", "submission": None},
                     {"type": "tick", "team": "velocity vipers", "form": "video", "value": False})
    r = res["result"]
    assert [s["submitter_name"] for s in team(r, "apex autonomy")["submissions"]["video"]] == ["Jules Martin", "Ivan Petrov"]
    assert sub(r, "torque titans", "hardware", "Quinn Avery")["status"] == "suspicious"
    assert team(r, "dk racing")["submissions"]["video"][0]["match"] == "none"
    vipers = team(r, "velocity vipers")
    assert [s["submitter_name"] for s in vipers["submissions"]["video"] if s["counts"]] == ["Ben Ortiz"]
    assert vipers["status"] == "waiting" and vipers["waiting_for"] == ["video"]
    assert res["config"]["overrides"]["chosen_submissions"] == []


def test_bad_requests_are_refused(run_manager, event):
    cert = Cert(run_manager(event))
    config, r, _ = cert.start()
    dk = team(r, "dk racing")["submissions"]["video"][0]
    cert.apply(config, {"type": "explode"}, status=400)
    cert.apply(config, {"type": "tick", "team": "nobody", "form": "video", "value": True}, status=404)
    cert.apply(config, {"type": "tick", "team": "velocity vipers", "form": "audio", "value": True}, status=400)
    cert.apply(config, {"type": "link", "submission": dk["id"], "team": "dk racing"}, status=400)
    cert.apply(config, {"type": "manual_remove", "team": "velocity vipers"}, status=400)
    cert.apply(config, {"type": "manual_add", "name": "!!!"}, status=400)
    typed = sub(r, "circuit breakers", "hardware", "Farah Nadeem")
    cert.apply(config, {"type": "malicious", "submission": typed["id"]}, status=400)
    cert.apply({**config, "ticks": []}, status=400)
    assert cert.c.post(f"{BASE}/apply", {"actions": []}).status == 400
    assert cert.c.post(f"{BASE}/apply", {"config": config}, token=None).status == 401


# ---------------------------------------------------------------------------
# Emails
# ---------------------------------------------------------------------------

def mail_settings(config: dict) -> dict:
    config = json.loads(json.dumps(config))
    config["email"].update({
        "signature": "The IV 2027 Roboracer Team",
        "conference_registration_url": "https://conference.example.org/register",
        "conference_registration_note": "Choose the competition category.",
        "confirmation_extra": "The prize pool is announced in June.",
        "reminder_extra": "Late submissions are reviewed in order of arrival.",
    })
    return config


def test_compose_a_confirmation_and_a_reminder(run_manager, event):
    cert = Cert(run_manager(event))
    config, _, _ = cert.start()
    config = cert.apply(mail_settings(config),
                        {"type": "tick", "team": "velocity vipers", "form": "video", "value": True},
                        {"type": "tick", "team": "velocity vipers", "form": "hardware", "value": True})["config"]

    r = cert.c.post(f"{BASE}/email", {"config": config, "team": "velocity vipers"})
    assert r.status == 200, r.text
    mail = r.json()
    assert mail["kind"] == "confirm" and mail["to"] == "ada.quill@example.org"
    assert mail["subject"] == "Roboracer IV 2027 Registration - Confirmation"
    assert mail["body"].startswith("Dear Ada,")
    assert 'team "Velocity Vipers"' in mail["body"] and "IV 2027 RoboRacer Competition" in mail["body"]
    assert ("Choose the competition category. https://conference.example.org/register" in mail["body"])
    assert "The prize pool is announced in June." in mail["body"]
    assert mail["body"].endswith("Best regards,\nThe IV 2027 Roboracer Team")
    parts = urlsplit(mail["mailto"])
    assert parts.scheme == "mailto" and parts.path == "ada.quill@example.org"
    query = dict(p.split("=", 1) for p in parts.query.split("&"))
    assert unquote(query["subject"]) == mail["subject"] and unquote(query["body"]) == mail["body"]

    r = cert.c.post(f"{BASE}/email", {"config": config, "team": "pit stop penguins"})
    mail = r.json()
    assert mail["kind"] == "remind" and mail["to"] == "kara.lund@example.org"
    assert mail["subject"] == "Roboracer IV 2027 Registration - Reminder"
    assert "  - Video demonstration: received and currently under review" in mail["body"]
    assert ("  - Hardware list: not yet received - please submit it here: "
            "https://forms.example.org/hardware") in mail["body"]
    assert "Team registration" not in mail["body"]   # confirmed items are not listed
    assert "Late submissions are reviewed in order of arrival." in mail["body"]
    assert "please contact us at contact@roboracer.ai" in mail["body"]
    assert mail["mailto"].startswith("mailto:kara.lund@example.org?subject=Roboracer%20IV%202027")

    r = cert.c.post(f"{BASE}/email", {"config": config, "team": "dk racing"})
    assert r.status == 400 and "no team-leader email" in r.json()["error"]
    assert "@" not in r.json()["error"]
    assert cert.c.post(f"{BASE}/email", {"config": config, "team": "nobody"}).status == 404


def test_export_emails_writes_one_eml_per_registered_team(run_manager, event):
    emails = event / "private" / "emails"
    emails.mkdir()
    (emails / "remind_velocity_vipers.eml").write_text("from an earlier export")
    (emails / "notes.eml").write_text("kept: not written by the export")
    cert = Cert(run_manager(event))
    config, _, _ = cert.start()
    config = cert.apply(mail_settings(config),
                        {"type": "tick", "team": "velocity vipers", "form": "video", "value": True},
                        {"type": "tick", "team": "velocity vipers", "form": "hardware", "value": True},
                        {"type": "manual_add", "name": "Garage Gurus", "leader_name": "Uma Singh",
                         "leader_email": "uma.singh@example.org"})["config"]
    cert.save(config, None)

    r = cert.c.post(f"{BASE}/emails/export", {})
    assert r.status == 200, r.text
    res = r.json()
    assert res["folder"] == "private/emails" and res["path"] == str(emails.resolve())
    assert res["written"] == 9 and res["confirm"] == 2 and res["remind"] == 7 and res["removed"] == 1
    names = sorted(p.name for p in emails.iterdir())
    assert names == sorted(res["files"] + ["notes.eml"])
    assert "confirm_velocity_vipers.eml" in names and "remind_velocity_vipers.eml" not in names
    assert "confirm_garage_gurus.eml" in names and "remind_pit_stop_penguins.eml" in names
    assert not any("dk_racing" in n for n in names)   # not registered: no leader to write to
    msg = email.message_from_string((emails / "confirm_velocity_vipers.eml").read_text())
    assert msg["To"] == "ada.quill@example.org" and msg["From"] == "contact@roboracer.ai"
    assert msg["Subject"] == "Roboracer IV 2027 Registration - Confirmation"
    assert "The prize pool is announced in June." in msg.get_payload(decode=True).decode()
    for p in emails.glob("*_*.eml"):
        assert stat.S_IMODE(p.stat().st_mode) == 0o600


# ---------------------------------------------------------------------------
# Publishing teams.json
# ---------------------------------------------------------------------------

def test_publish_teams_with_and_without_member_names(run_manager, event):
    (event / "teams.json").write_text(json.dumps({"teams": [
        {"id": "old-team", "name": "Old Team", "affiliation": "", "members": ["Someone"]},
        {"id": "vipers", "name": "Velocity Vipers", "affiliation": "", "members": []},
    ]}))
    (event / "bracket.json").write_text(json.dumps({"seeds": ["old-team"]}))
    cert = Cert(run_manager(event))
    config, _, _ = cert.start()
    config = cert.apply(config,
                        {"type": "tick", "team": "velocity vipers", "form": "video", "value": True},
                        {"type": "tick", "team": "velocity vipers", "form": "hardware", "value": True},
                        {"type": "manual_add", "name": "Garage Gurus", "affiliation": "Independent",
                         "leader_name": "Uma Singh", "leader_email": "uma.singh@example.org",
                         "members": "Victor Hugo (victor.hugo@example.org)\numa.singh@example.org"})["config"]
    cert.save(config, None)

    pre = cert.c.get(f"{BASE}/publish/preview").json()
    assert [(t["id"], t["name"], t["existing"]) for t in pre["teams"]] == [
        ("vipers", "Velocity Vipers", True), ("garage gurus", "Garage Gurus", False)]
    assert pre["teams"][0]["members"] == ["Ada Quill", "Ben Ortiz", "Cleo Park"]
    assert pre["teams"][1]["members"] == ["Uma Singh", "Victor Hugo"]
    assert pre["removed"] == [{"id": "old-team", "name": "Old Team", "used_in": ["bracket.json"]}]
    assert not EMAIL_RE.search(json.dumps(pre))

    body = {"include_members": True, "keep": ["old-team"], "teams_mtime": pre["teams_mtime"],
            "private_mtime": pre["private_mtime"]}
    r = cert.c.post(f"{BASE}/publish", body)
    assert r.status == 200, r.text
    written = json.loads((event / "teams.json").read_text())["teams"]
    assert [t["id"] for t in written] == ["old-team", "vipers", "garage gurus"]
    assert written[1] == {"id": "vipers", "name": "Velocity Vipers",
                          "affiliation": "Northfield Institute of Technology",
                          "members": ["Ada Quill", "Ben Ortiz", "Cleo Park"]}
    assert written[2]["members"] == ["Uma Singh", "Victor Hugo"]
    assert not EMAIL_RE.search((event / "teams.json").read_text())
    assert not [p for p in check(event) if p.where.startswith("teams.json")]

    # a stale preview is refused
    stale = cert.c.post(f"{BASE}/publish", body)
    assert stale.status == 409 and stale.json()["file"] == "teams.json"

    # without member names; the old team is dropped this time; ids stay
    pre = cert.c.get(f"{BASE}/publish/preview").json()
    assert [t["id"] for t in pre["teams"]] == ["vipers", "garage gurus"]
    r = cert.c.post(f"{BASE}/publish", {"include_members": False, "teams_mtime": pre["teams_mtime"],
                                        "private_mtime": pre["private_mtime"]})
    assert r.status == 200, r.text
    written = json.loads((event / "teams.json").read_text())["teams"]
    assert [(t["id"], t["members"]) for t in written] == [("vipers", []), ("garage gurus", [])]

    # names of one team switched off only
    pre = cert.c.get(f"{BASE}/publish/preview").json()
    r = cert.c.post(f"{BASE}/publish", {"include_members": True, "hide_members": ["garage gurus"],
                                        "teams_mtime": pre["teams_mtime"], "private_mtime": pre["private_mtime"]})
    written = json.loads((event / "teams.json").read_text())["teams"]
    assert [(t["id"], len(t["members"])) for t in written] == [("vipers", 3), ("garage gurus", 0)]

    # a changed private state since the preview is refused too
    pre = cert.c.get(f"{BASE}/publish/preview").json()
    saved = Cert(cert.c).state()
    cert.save(cert.apply(saved["config"], {"type": "tick", "team": "team kestrel", "form": "video",
                                           "value": True})["config"], saved["mtime"])
    r = cert.c.post(f"{BASE}/publish", {"teams_mtime": pre["teams_mtime"], "private_mtime": pre["private_mtime"]})
    assert r.status == 409 and r.json()["file"] == "private/certification.json"


def test_publish_into_a_fresh_event_gives_ids_from_names(run_manager, event):
    (event / "teams.json").unlink()
    cert = Cert(run_manager(event))
    config, _, _ = cert.start()
    config = cert.apply(config, {"type": "manual_add", "name": "Garage Gurus (tentative)"})["config"]
    cert.save(config, None)
    pre = cert.c.get(f"{BASE}/publish/preview").json()
    assert pre["teams_mtime"] is None and [t["id"] for t in pre["teams"]] == ["garage gurus"]
    r = cert.c.post(f"{BASE}/publish", {"teams_mtime": None, "private_mtime": pre["private_mtime"]})
    assert r.status == 200, r.text
    assert json.loads((event / "teams.json").read_text())["teams"] == [
        {"id": "garage gurus", "name": "Garage Gurus (tentative)", "affiliation": "", "members": []}]


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------

def test_save_is_refused_when_the_file_changed_on_disk(run_manager, event):
    cert = Cert(run_manager(event))
    config, _, _ = cert.start()
    first = cert.save(config, None)
    path = event / "private" / "certification.json"

    edited = json.loads(path.read_text())
    edited["email"]["signature"] = "Edited by hand"
    path.write_text(json.dumps(edited))
    os.utime(path, (first["mtime"] + 5, first["mtime"] + 5))

    changed = cert.apply(config, {"type": "tick", "team": "team kestrel", "form": "video", "value": True})["config"]
    r = cert.c.post(f"{BASE}/save", {"config": changed, "mtime": first["mtime"]})
    assert r.status == 409 and r.json()["file"] == "private/certification.json"
    assert json.loads(path.read_text())["email"]["signature"] == "Edited by hand"
    # a save that believes there is no file yet is refused too
    assert cert.c.post(f"{BASE}/save", {"config": changed, "mtime": None}).status == 409
    # after reloading, the save goes through
    st = cert.state()
    assert st["config"]["email"]["signature"] == "Edited by hand"
    cert.save(changed, st["mtime"])
    assert "team kestrel" in json.loads(path.read_text())["ticks"]
    assert not list(path.parent.glob(".certification.json.*"))   # no temporary file left


# ---------------------------------------------------------------------------
# Privacy
# ---------------------------------------------------------------------------

def test_no_email_address_leaves_private(run_manager, event, capfd, caplog):
    caplog.set_level("DEBUG")
    known = fixture_emails() | ADDED
    assert len(known) > 20 and all(e.endswith("@example.org") for e in known)
    (event / "teams.json").write_text(json.dumps({"teams": []}))

    first = run_manager(event)
    cert = Cert(first)
    config, _ = make_decisions(cert)
    saved = cert.save(config, None)
    for key in ("velocity vipers", "pit stop penguins"):
        assert cert.c.post(f"{BASE}/email", {"config": config, "team": key}).status == 200
    assert cert.c.post(f"{BASE}/email", {"config": config, "team": "nobody"}).status == 404
    assert cert.c.post(f"{BASE}/emails/export", {}).status == 200
    pre = cert.c.get(f"{BASE}/publish/preview").json()
    assert cert.c.post(f"{BASE}/publish", {"teams_mtime": pre["teams_mtime"],
                                           "private_mtime": pre["private_mtime"]}).status == 200
    assert cert.c.post(f"{BASE}/save", {"config": config, "mtime": saved["mtime"] - 1}).status == 409
    cert.apply(config, {"type": "explode"}, status=400)
    assert cert.c.get("/files/private/certification.json").status in (403, 404)
    stop(first)
    Cert(run_manager(event)).start()

    leaks = []
    for p in sorted(event.rglob("*")):
        rel = p.relative_to(event).as_posix()
        if p.is_file() and not rel.startswith("private/"):
            text = p.read_bytes().decode("utf-8", "replace").lower()
            leaks += [(rel, e) for e in known if e in text]
    assert leaks == []
    out, err = capfd.readouterr()
    logged = (out + err + caplog.text).lower()
    assert [e for e in known if e in logged] == []
    # the published names are there, the addresses are not
    published = json.loads((event / "teams.json").read_text())["teams"]
    assert {"Velocity Vipers", "Garage Gurus"} <= {t["name"] for t in published}


def test_failures_do_not_carry_email_addresses(run_manager, event, monkeypatch):
    from event_tools import certification

    def broken(*args, **kwargs):
        raise ValueError("cannot match ada.quill@example.org")

    monkeypatch.setattr(certification, "build_teams", broken)
    cert = Cert(run_manager(event))
    st = cert.state()
    r = cert.c.post(f"{BASE}/apply", {"config": st["config"], "actions": []})
    assert r.status == 500
    assert "@" not in r.text and "[email address]" in r.json()["error"]
    assert "detail" not in r.json()


def test_an_unreadable_export_is_reported(run_manager, event):
    (event / "private" / VIDEO).write_bytes(b"\xff\xfe\x00broken")
    cert = Cert(run_manager(event))
    config, r, _ = cert.start()
    assert r["error"].startswith(f"Could not read the video submission export private/{VIDEO}")
    assert r["teams"] == []
    # the file can still be changed, and publishing says why it cannot run
    assert cert.c.get(f"{BASE}/publish/preview").status == 422
    res = cert.apply(config, {"type": "files", "form": "video", "path": ""})
    assert res["result"]["error"] is None and res["result"]["missing"] == ["video"]


# ---------------------------------------------------------------------------
# The browser
# ---------------------------------------------------------------------------

def test_section_renders_the_team_list_in_chrome(run_manager, event, chrome):
    c = run_manager(event)
    soup = BeautifulSoup(chrome(f"{c.server.url}#certification"), "html.parser")
    pane = soup.select_one("#pane-certification")
    assert pane is not None, "the Certification section did not open"
    names = [el.get_text(strip=True) for el in pane.select(".cert-team-name")]
    assert names[:7] == ["Apex Autonomy", "Circuit Breakers", "DK Racing", "Quantum Quokkas",
                         "Team Kestrel (tentative)", "Torque Titans", "Velocity Vipers"]
    assert set(names[7:]) == {"Drift Kings", "Pit Stop Penguins"}
    summary = pane.select_one(".cert-summary-line").get_text(" ", strip=True)
    assert "8 registered" in summary and "7 candidates" in summary and "0 certified" in summary
    assert [b.get_text(" ", strip=True) for b in pane.select(".cert-filter")] == [
        "All 9", "Waiting 7", "Certified 0", "Not considered 2"]
    assert pane.select_one(f'#cert-file-registration option[value="private/{REG}"]') is not None
