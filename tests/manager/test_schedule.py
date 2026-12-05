"""The Schedule section: practice groups, days from the timeline, booking grids, the
schedule sheet and the preview, through the API of a running manager."""

from __future__ import annotations

import json
import os
import re
from datetime import date

import pytest
from bs4 import BeautifulSoup

from event_tools import schedule as sched
from event_tools.site import build as site_build

BASE = "/api/sections/schedule"

# teams.json of the IROS example, sorted by name as auto-assign takes them
BY_NAME = ["boiler autonomy", "carbonara", "fireball", "mountaineers 1", "mountaineers 2",
           "slip stream", "tartan racing", "team 3", "unics"]


def event_json(folder):
    return json.loads((folder / "event.json").read_text())


# ---------------------------------------------------------------------------
# Practice groups
# ---------------------------------------------------------------------------

def test_teams_come_from_teams_json_sorted_by_name(client):
    teams = client.get(f"{BASE}/teams").json()["teams"]
    assert [t["id"] for t in teams] == BY_NAME
    assert teams[1] == {"id": "carbonara", "name": "CarBonara", "affiliation": ""}


def test_groups_auto_assigned_overridden_and_saved_in_event_json_only(client, example_copy, hashes):
    before = hashes(example_copy)
    r = client.post(f"{BASE}/groups/auto", {"size": 4})
    assert r.status == 200, r.text
    groups = r.json()["groups"]
    assert groups == sched.auto_assign_groups(BY_NAME, 4)
    assert [groups[t] for t in BY_NAME] == ["1"] * 4 + ["2"] * 4 + ["3"]
    assert hashes(example_copy) == before, "auto-assign must not write anything"

    groups["unics"] = "2"          # one team's group overridden
    r = client.save({"schedule.group_size": 4, "schedule.groups": groups})
    assert r.status == 200, r.text
    saved = event_json(example_copy)["schedule"]
    assert saved["groups"]["unics"] == "2" and saved["groups"]["carbonara"] == "1"
    assert saved["group_size"] == 4
    after = hashes(example_copy)
    changed = {k for k in after if after[k] != before.get(k)} | (set(before) - set(after))
    assert changed == {"event.json"}

    # the preview shows the rosters by name
    html = client.post(f"{BASE}/preview", {}).json()["html"]
    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    assert "Group 2" in text and "UNICS" in text and "Group 3" not in text


def test_auto_assign_refuses_a_bad_size(client):
    for size in (0, -1, "4", 2.5, True, None):
        assert client.post(f"{BASE}/groups/auto", {"size": size}).status == 400


def test_saving_groups_needs_the_loaded_mtime(client, example_copy):
    mtime = client.state()["mtimes"]["event.json"]
    os.utime(example_copy / "event.json", (mtime + 5, mtime + 5))
    r = client.save({"schedule.groups": {"carbonara": "1"}}, expected_mtime=mtime)
    assert r.status == 409
    assert "groups" not in event_json(example_copy).get("schedule", {}) or \
        event_json(example_copy)["schedule"]["groups"] == {}


def test_starter_without_teams(run_manager, starter_copy):
    c = run_manager(starter_copy)
    assert c.get(f"{BASE}/teams").json() == {"teams": []}
    assert c.post(f"{BASE}/groups/auto", {"size": 4}).json()["groups"] == {}
    sheet = c.get(f"{BASE}/sheet").json()
    assert sheet["exists"] and sheet["readable"] and sheet["rows"] == [] and sheet["problems"] == []


# ---------------------------------------------------------------------------
# Days from the timeline
# ---------------------------------------------------------------------------

def test_days_imported_from_the_timeline(client, example_copy):
    r = client.get(f"{BASE}/days/timeline").json()
    assert r["days"] == [
        {"date": "2026-09-27", "label": "Track Setup"},
        {"date": "2026-09-28", "label": "Team Training"},
        {"date": "2026-09-29", "label": "Qualification / Time Trials"},
        {"date": "2026-09-30", "label": "Race Day"},
    ]
    assert r["notes"] == []

    # a disabled day is left out; an override that reads as a date is used (as the old
    # manager did), one that does not is pointed out and the computed date is used
    assert client.save({"competition_days.team_training.enabled": False,
                        "competition_days.race.date_override": "October 1st",
                        "competition_days.track_setup.date_override": "TBD"}).status == 200
    r = client.get(f"{BASE}/days/timeline").json()
    assert [d["label"] for d in r["days"]] == ["Track Setup", "Qualification / Time Trials", "Race Day"]
    assert r["days"][0]["date"] == "2026-09-27" and r["days"][-1]["date"] == "2026-10-01"
    assert len(r["notes"]) == 1 and "TBD" in r["notes"][0] and "2026-09-27" in r["notes"][0]

    # stored in event.json through the settings API, nowhere else
    assert client.save({"schedule.days": r["days"]}).status == 200
    assert event_json(example_copy)["schedule"]["days"] == r["days"]
    html = client.post(f"{BASE}/preview", {}).json()["html"]
    assert "Race Day - Thursday, October 1" in html


@pytest.mark.parametrize("override, date, noted", [
    ("October 1st", "2026-10-01", False),
    ("Oct 1", "2026-10-01", False),
    ("1 October 2026", "2026-10-01", False),
    ("Thursday, October 1st", "2026-10-01", False),
    ("2026-10-02", "2026-10-02", False),
    ("13/10/2026", "2026-10-13", False),
    ("10/13/2026", "2026-10-13", False),
    ("05/10/2026", "2026-09-30", True),     # day or month first? never guessed
    ("February 30th", "2026-09-30", True),
    ("TBD", "2026-09-30", True),
])
def test_import_uses_an_override_that_reads_as_a_date(client, override, date, noted):
    assert client.save({"competition_days.race.date_override": override}).status == 200
    r = client.get(f"{BASE}/days/timeline").json()
    assert r["days"][-1] == {"date": date, "label": "Race Day"}
    assert bool(r["notes"]) == noted, r["notes"]
    if noted:
        assert override in r["notes"][0]
def test_days_without_a_race_day(client):
    assert client.save({"dates.race_day": ""}).status in (200, 422)
    r = client.get(f"{BASE}/days/timeline").json()
    if client.state()["computed_dates"]:
        return  # the save was refused: the race day stays valid
    assert all(d["date"] == "" for d in r["days"]) and r["notes"]


# ---------------------------------------------------------------------------
# Booking grid
# ---------------------------------------------------------------------------

def test_booking_grid_csv(client, example_copy, hashes):
    before = hashes(example_copy)
    body = {"session": "Regulated Practice", "date": "2026-09-28", "start": "11:00", "end": "13:00",
            "slot": "10", "count": "", "switch": "5", "group": "2"}
    r = client.post(f"{BASE}/grid", body)
    assert r.status == 200, r.text
    res = r.json()
    rows = sched.generate_slot_grid("2026-09-28", "11:00", "13:00", 10, "Regulated Practice",
                                    count=None, switch_minutes=5, group="2")
    assert res["csv"] == sched.rows_to_csv(rows)
    assert res["count"] == len(rows) == 8
    lines = res["csv"].splitlines()
    assert lines[0] == "Date,Start,End,Session,Group,Team,Notes"
    assert lines[1] == "2026-09-28,11:00,11:10,Regulated Practice,2,,"
    assert lines[-1] == "2026-09-28,12:45,12:55,Regulated Practice,2,,"
    assert hashes(example_copy) == before, "the grid is offered, never written"

    by_count = client.post(f"{BASE}/grid", dict(body, end="", count="3", switch="0")).json()
    assert [r["start"] for r in by_count["rows"]] == ["11:00", "11:10", "11:20"]


def test_booking_grid_refusals(client):
    good = {"session": "Practice", "date": "2026-09-28", "start": "11:00", "end": "12:00", "slot": "10"}
    for change, words in (({"start": ""}, "start time"), ({"end": "", "count": ""}, "end time"),
                          ({"slot": "ten"}, "whole number"), ({"session": " "}, "name"),
                          ({"end": "11:05"}, "no slots"), ({"count": "0"}, "at least 1")):
        r = client.post(f"{BASE}/grid", dict(good, **change))
        assert r.status == 400, (change, r.text)
        assert words in r.json()["error"], (change, r.json())


# ---------------------------------------------------------------------------
# The schedule sheet
# ---------------------------------------------------------------------------

def test_sheet_rows_as_load_schedule_csv_reads_them(client, example_copy):
    st = client.get(f"{BASE}/sheet").json()
    rows = sched.load_schedule_csv(example_copy / "schedule.csv")
    assert st["exists"] and st["readable"]
    assert [(r["date"], r["start"], r["session"]) for r in st["rows"]] == [(r.date, r.start, r.session) for r in rows]
    assert [r["line"] for r in st["rows"]] == list(range(2, 2 + len(rows)))
    assert st["mtime"] == (example_copy / "schedule.csv").stat().st_mtime
    # the example's 12-hour times are pointed out once, as a warning
    warnings = [p for p in st["problems"] if p["level"] == "warning"]
    assert len(warnings) == 1 and "8:00 AM" in warnings[0]["message"] and warnings[0]["line"] == 2


SHEET = (
    "Date,Start,End,Session,Group,Team,Notes,Room\n"
    ",09:00,10:00,No date yet,,,,\n"
    "2026-09-28,9:40,10:30,Open practice,1,,,A\n"
    ",,,,,,,\n"
    ",11:00,11:10,Regulated Practice,,carbonara,,\n"
    ",14:00,13:00,Backwards,,,,\n"
    "28 Sept,,,Lunch,,,,\n"
    '"2026-09-29","10:00","Close","Time trials, heat 1",,"Team ""X""",,\n'
)


def test_sheet_problems_are_pointed_out(client, example_copy):
    (example_copy / "schedule.csv").write_text(SHEET)
    st = client.get(f"{BASE}/sheet").json()
    assert st["readable"] and st["skipped"] == 1
    by_line = {}
    for p in st["problems"]:
        by_line.setdefault(p["line"], []).append(p)
    assert any("not used" in p["message"] and "Room" in p["message"] for p in by_line[1])
    assert by_line[2][0]["level"] == "error" and "no date" in by_line[2][0]["message"]
    assert by_line[6][0]["column"] == "End" and "before it starts" in by_line[6][0]["message"]
    assert "28 Sept" in by_line[7][0]["message"]
    rows = {r["line"]: r for r in st["rows"]}
    assert rows[3]["start"] == "09:40" and rows[3]["kind"] == "block"
    assert rows[5]["kind"] == "slot" and rows[5]["team_name"] == "CarBonara"
    assert rows[7]["kind"] == "all day"
    assert rows[8]["session"] == "Time trials, heat 1" and rows[8]["team"] == 'Team "X"' and rows[8]["end"] == "Close"


def test_replacing_the_sheet(client, example_copy, hashes):
    st = client.get(f"{BASE}/sheet").json()
    new = "Date,Start,End,Session,Group,Team,Notes\r\n2026-09-28,09:00,12:00,Open practice,1,,\r\n"
    before = hashes(example_copy)
    r = client.post(f"{BASE}/sheet", {"text": new, "mtime": st["mtime"]})
    assert r.status == 200, r.text
    assert (example_copy / "schedule.csv").read_bytes() == new.encode()
    res = r.json()
    assert [row["session"] for row in res["rows"]] == ["Open practice"]
    assert res["mtime"] == (example_copy / "schedule.csv").stat().st_mtime
    after = hashes(example_copy)
    assert {k for k in after if after[k] != before.get(k)} == {"schedule.csv"}
    assert not [p for p in example_copy.iterdir() if p.name.startswith(".schedule")], "no temporary file left"

    # downloaded as an attachment, byte for byte
    d = client.get(f"{BASE}/sheet/download")
    assert d.status == 200 and d.body == new.encode()
    assert d.headers["content-disposition"] == 'attachment; filename="schedule.csv"'
    assert d.headers["content-type"].startswith("text/csv")


def test_replacing_a_sheet_changed_on_disk_is_refused(client, example_copy):
    st = client.get(f"{BASE}/sheet").json()
    path = example_copy / "schedule.csv"
    original = path.read_bytes()
    os.utime(path, (st["mtime"] + 7, st["mtime"] + 7))
    r = client.post(f"{BASE}/sheet", {"text": "Date,Start,End,Session,Group,Team,Notes\n", "mtime": st["mtime"]})
    assert r.status == 409 and r.json()["file"] == "schedule.csv"
    assert path.read_bytes() == original

    # a file that appeared after the page saw none is not overwritten either
    r = client.post(f"{BASE}/sheet", {"text": "Date,Start,End,Session,Group,Team,Notes\n", "mtime": None})
    assert r.status == 409
    assert path.read_bytes() == original


def test_a_malformed_sheet_is_refused(client, example_copy):
    st = client.get(f"{BASE}/sheet").json()
    path = example_copy / "schedule.csv"
    original = path.read_bytes()
    for text, words in (("Day,From,To,What\n2026-09-28,9,10,x\n", "lacks the columns"),
                        ("", "empty"),
                        ("Date,Start,End,Session,Group,Team,Notes\n2026-09-28,\x00,10,x,,,\n", "not a readable CSV"),
                        ("ÿþ" + "\x00" * 4, "")):
        r = client.post(f"{BASE}/sheet", {"text": text, "mtime": st["mtime"]})
        assert r.status == 422, (text, r.text)
        problems = r.json()["problems"]
        assert problems and any(words in p["message"] for p in problems), problems
        assert path.read_bytes() == original
    assert client.post(f"{BASE}/sheet", {"text": 5, "mtime": st["mtime"]}).status == 400
    assert client.post(f"{BASE}/sheet", {"text": "x" * (3 * 1024 * 1024), "mtime": st["mtime"]}).status == 413


def test_no_sheet_yet(client, example_copy):
    (example_copy / "schedule.csv").unlink()
    st = client.get(f"{BASE}/sheet").json()
    assert st == {"exists": False, "mtime": None, "size": 0, "columns": [], "rows": [], "problems": [],
                  "skipped": 0, "readable": False}
    assert client.get(f"{BASE}/sheet/download").status == 404
    text = "Date,Start,End,Session,Group,Team,Notes\n2026-09-28,09:00,10:00,Practice,,,\n"
    assert client.post(f"{BASE}/sheet", {"text": text, "mtime": None}).status == 200
    assert (example_copy / "schedule.csv").read_text() == text


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------

def built_schedule_page(event_dir, tmp_path) -> str:
    out = tmp_path / "built"
    site_build.build(event_dir, out)
    return (out / "race_schedule.html").read_text(encoding="utf-8")


def test_preview_equals_the_built_schedule_page(client, example_copy, tmp_path):
    groups = sched.auto_assign_groups(BY_NAME, 3)
    days = client.get(f"{BASE}/days/timeline").json()["days"]
    assert client.save({"schedule.groups": groups, "schedule.days": days,
                        "schedule.timezone_label": "CEST"}).status == 200
    (example_copy / "schedule.csv").write_text(
        "Date,Start,End,Session,Group,Team,Notes\n"
        "2026-09-28,09:00,10:00,Group practice,1,,Bring spares & tools\n"
        ",11:00,11:10,Regulated Practice,,carbonara,\n"
        ",11:10,11:20,Regulated Practice,,,\n"
        ",,,Pit area open,,,\n")
    res = client.post(f"{BASE}/preview", {}).json()
    html = res["html"]
    assert res["warnings"] == []
    page = built_schedule_page(example_copy, tmp_path)
    assert html.strip() and html in page
    for words in ("Practice Groups", "Group 3", "Time (CEST)", "Regulated Practice booking", "CarBonara",
                  "Race Day - Wednesday, September 30", "Bring spares &amp; tools"):
        assert words in html, words


def test_preview_of_the_example_as_it_is(client, example_copy, tmp_path):
    html = client.post(f"{BASE}/preview", {}).json()["html"]
    assert html in built_schedule_page(example_copy, tmp_path)
    assert "Sunday, September 27" in html


def test_preview_with_unsaved_values_writes_nothing(client, example_copy, hashes):
    before = hashes(example_copy)
    res = client.post(f"{BASE}/preview", {"overrides": {
        "groups": {"carbonara": "A", "fireball": "A", "unics": ""},
        "days": [{"date": "2026-09-26", "label": "Arrival"}],
        "timezone_label": "PT"}}).json()
    assert "Group A" in res["html"] and "Fireball" in res["html"] and "UNICS" not in res["html"]
    assert "Arrival - Saturday, September 26" in res["html"] and "Time (PT)" in res["html"]
    assert hashes(example_copy) == before


def test_preview_without_a_sheet(client, example_copy):
    (example_copy / "schedule.csv").unlink()
    html = client.post(f"{BASE}/preview", {}).json()["html"]
    assert "The schedule will be posted here." in html


# ---------------------------------------------------------------------------
# In the browser
# ---------------------------------------------------------------------------

def test_schedule_section_in_chrome(client, chrome):
    assert client.save({"schedule.groups": {"carbonara": "1", "fireball": "2"}}).status == 200
    soup = BeautifulSoup(chrome(f"{client.server.url}#schedule"), "html.parser")
    pane = soup.select_one("#pane-schedule")
    inputs = pane.select("input.sched-group-input")
    assert len(inputs) == 9
    values = {i["data-team"]: i.get("value", "") for i in inputs}
    assert values["carbonara"] == "1" and values["fireball"] == "2" and values["unics"] == ""
    assert "9 teams. Group 1: 1 · Group 2: 1 · 7 without a group" in pane.get_text(" ")
    rows = pane.select(".sched-sheet tbody tr")
    assert len(rows) == 12 and "Sign in / Track Set Up" in rows[0].get_text()
    frame = pane.select_one("iframe.sched-preview-frame")
    assert frame.has_attr("sandbox") and frame["sandbox"] in ("", []), "the frame keeps every sandbox restriction"
    assert "Sunday, September 27" in frame["srcdoc"] and "Practice Groups" in frame["srcdoc"]
    assert re.search(r"<style>[^<]*--border", frame["srcdoc"]), "the frame carries its styles inline"
    assert pane.select_one('[data-key="schedule.timezone_label"] input')["value"] == "ET"


# ---------------------------------------------------------------------------
# Dates in the sheet: never guessed
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("2026-10-05", date(2026, 10, 5)),
    (" 2026-10-05 ", date(2026, 10, 5)),
    ("13/10/2026", date(2026, 10, 13)),      # day first: 13 cannot be a month
    ("10/13/2026", date(2026, 10, 13)),      # month first
    ("5/10/2026", None),                     # 5 October or 10 May: not guessed
    ("05/10/2026", None),
    ("10/10/2026", date(2026, 10, 10)),      # both readings agree
    ("13/10/26", None),                      # two-digit year
    ("2026-02-30", None),
    ("31/02/2026", None),
    ("28 Sept", None),
    ("", None),
])
def test_parse_date_never_guesses(text, expected):
    assert sched.parse_date(text) == expected


def test_headings_show_an_ambiguous_date_as_written():
    rows = [sched.ScheduleRow("05/10/2026", "09:00", "10:00", "Practice"),
            sched.ScheduleRow("13/10/2026", "09:00", "10:00", "Practice"),
            sched.ScheduleRow("2026-10-14", "09:00", "10:00", "Practice")]
    md = sched.render_schedule_markdown(rows)
    assert "### 05/10/2026" in md
    assert "### Tuesday, October 13" in md and "### Wednesday, October 14" in md


EVENT_SETTINGS = {
    "dates": {"race_day": "2026-09-30", "offsets": {"qualification": -1, "team_training": -2, "track_setup": -3}},
    "competition_days": {"race": {"enabled": True, "date_override": "October 1st"},
                         "team_training": {"enabled": False}},
    "schedule": {"days": [{"date": "2026-09-26", "label": "Arrival"}]},
}


def test_date_problems_of_a_list_of_rows():
    rows = [sched.ScheduleRow("", "08:00", "09:00", "Before any date"),
            sched.ScheduleRow("2026-09-27", "09:00", "10:00", "Track setup"),
            sched.ScheduleRow("2026-09-27", "10:00", "11:00", "Inherited date"),
            sched.ScheduleRow("05/10/2026", "09:00", "10:00", "Ambiguous"),
            sched.ScheduleRow("05/10/2026", "10:00", "11:00", "Inherited ambiguous"),
            sched.ScheduleRow("13/10/2026", "09:00", "10:00", "Read, but no event day"),
            sched.ScheduleRow("2026-09-28", "09:00", "10:00", "Team training is off"),
            sched.ScheduleRow("2026-09-26", "09:00", "10:00", "Arrival (a day of the page)"),
            sched.ScheduleRow("2026-10-01", "09:00", "10:00", "Race day, overridden"),
            sched.ScheduleRow("28 Sept", "09:00", "10:00", "Words"),
            sched.ScheduleRow("2026-02-30", "09:00", "10:00", "No such day")]
    problems = sched.date_problems(rows, EVENT_SETTINGS)
    by_row = {}
    for p in problems:
        by_row.setdefault(p["index"], []).append(p)
    assert set(by_row) == {0, 3, 5, 6, 9, 10}, problems
    assert by_row[0][0]["level"] == "error" and "no date" in by_row[0][0]["message"]
    amb = by_row[3][0]
    assert amb["level"] == "error" and amb["date"] == "05/10/2026"
    assert "2026-10-05" in amb["message"] and "2026-05-10" in amb["message"]
    assert [p["kind"] for p in by_row[5]] == ["not_event_day"] and by_row[5][0]["level"] == "warning"
    assert "2026-10-13" in by_row[5][0]["message"]
    assert [p["kind"] for p in by_row[6]] == ["not_event_day"]
    assert by_row[9][0]["kind"] == "unreadable" and by_row[10][0]["kind"] == "unreadable"
    assert all(set(p) >= {"index", "level", "kind", "date", "message"} for p in problems)
    # without the event's settings only the dates themselves are checked
    assert {p["index"] for p in sched.date_problems(rows)} == {0, 3, 9, 10}


def test_the_section_points_out_date_problems(client, example_copy):
    (example_copy / "schedule.csv").write_text(
        "Date,Start,End,Session,Group,Team,Notes\n"
        "2026-09-28,09:00,10:00,Practice,,,\n"
        "05/10/2026,09:00,10:00,Ambiguous,,,\n"
        ",10:00,11:00,Same day,,,\n"
        "13/10/2026,09:00,10:00,Not an event day,,,\n")
    st = client.get(f"{BASE}/sheet").json()
    problems = {(p["line"], p["level"]): p["message"] for p in st["problems"] if p["column"] == "Date"}
    assert set(problems) == {(3, "error"), (5, "warning")}, st["problems"]
    assert "2026-10-05" in problems[(3, "error")]
    assert "not one of the event's days" in problems[(5, "warning")]
    # the page shows the ambiguous date exactly as written
    html = client.post(f"{BASE}/preview", {}).json()["html"]
    assert "05/10/2026" in html and "October 5" not in html and "May 10" not in html


def test_a_create_never_overwrites_a_sheet_that_appeared(client, example_copy, monkeypatch):
    """The page saw no schedule.csv; one appears between the check and the write."""
    from event_tools.manager.files import EventFiles
    path = example_copy / "schedule.csv"
    original = path.read_bytes()
    real = EventFiles.mtime
    monkeypatch.setattr(EventFiles, "mtime", lambda self, rel, **kw: None if rel == "schedule.csv" else real(self, rel, **kw))
    r = client.post(f"{BASE}/sheet", {"text": "Date,Start,End,Session,Group,Team,Notes\n", "mtime": None})
    assert r.status == 409
    assert path.read_bytes() == original
