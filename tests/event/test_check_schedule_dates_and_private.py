"""`event-tools check` reports the dates of schedule.csv as the Schedule section does,
and warns about a private/ folder that others can read."""

from __future__ import annotations

import json
import os

import pytest

from event_tools import schedule
from event_tools.event import load

SHEET = (
    "Date,Start,End,Session,Group,Team,Notes\n"
    ",09:00,10:00,Orphan row,,,\n"              # line 2: no date, none above
    "2026-09-28,09:00,10:00,Practice,1,,\n"     # line 3: an event day
    ",,,,,,\n"                                  # line 4: a spacer row, skipped
    "05/10/2026,09:00,10:00,Practice,2,,\n"     # line 5: day or month first?
    "28 Sept,09:00,10:00,Practice,3,,\n"        # line 6: not a date
    "2026-12-25,All day,,Holiday,,,\n"          # line 7: readable, not an event day
    "2026-12-25,09:00,10:00,Again,,,\n"         # line 8: the same date: reported once
)


def test_schedule_dates_are_reported_like_the_schedule_section(example_copy):
    (example_copy / "schedule.csv").write_text(SHEET)
    settings = load.load_event(example_copy).settings
    expected = schedule.date_problems(schedule.load_schedule_csv(example_copy / "schedule.csv"), settings)
    assert [p["kind"] for p in expected] == ["missing", "ambiguous", "unreadable", "not_event_day"]

    found = [p for p in load.check(example_copy) if p.where.startswith("schedule.csv")]
    assert [(p.level, p.where, p.message) for p in found] == [
        ("error", "schedule.csv: line 2", expected[0]["message"]),
        ("error", "schedule.csv: line 5", expected[1]["message"]),
        ("error", "schedule.csv: line 6", expected[2]["message"]),
        ("warning", "schedule.csv: line 7", expected[3]["message"]),
    ]


def test_good_schedule_dates_raise_nothing(example_copy):
    assert not [p for p in load.check(example_copy) if p.where.startswith("schedule.csv")]


def test_an_unreadable_schedule_is_one_error(example_copy):
    (example_copy / "schedule.csv").write_bytes(b"Date,Start\n\xff\xfe broken\n")
    found = [p for p in load.check(example_copy) if p.where.startswith("schedule.csv")]
    assert found and all(p.level == "error" for p in found)


@pytest.mark.skipif(os.name != "posix", reason="file modes are POSIX only")
def test_a_private_folder_others_can_read_is_a_warning(starter_copy):
    private = starter_copy / "private"
    private.mkdir()
    (private / "certification.json").write_text(json.dumps({"ticks": {}}))
    private.chmod(0o755)
    found = [p for p in load.check(starter_copy) if p.where == "private/"]
    assert len(found) == 1 and found[0].level == "warning"
    assert "chmod 700" in found[0].message
    private.chmod(0o750)
    assert [p.where for p in load.check(starter_copy) if p.where == "private/"] == ["private/"]
    private.chmod(0o700)
    assert not [p for p in load.check(starter_copy) if p.where == "private/"]


def test_no_private_folder_no_warning(starter_copy):
    assert not [p for p in load.check(starter_copy) if p.where == "private/"]


@pytest.mark.skipif(os.name != "posix", reason="file modes are POSIX only")
def test_save_private_makes_the_folder_owner_only(starter_copy):
    load.save_private(starter_copy, {"ticks": {}})
    assert (starter_copy / "private").stat().st_mode & 0o777 == 0o700
    assert not [p for p in load.check(starter_copy) if p.where == "private/"]
