"""Dates: race day + offsets, display strings."""

from __future__ import annotations

from datetime import datetime

import pytest

from event_tools.event import dates, load

IROS_OFFSETS = {
    "qualification": -1, "team_training": -2, "track_setup": -3, "orientation_2": -14,
    "registration_closes": -18, "orientation_1": -35, "registration_open": -113,
}

# The IROS 2026 dates, as the published timeline shows them.
IROS_EXPECTED = {
    "race": ("2026-09-30", "September 30th"),
    "qualification": ("2026-09-29", "September 29th"),
    "team_training": ("2026-09-28", "September 28th"),
    "track_setup": ("2026-09-27", "September 27th"),
    "orientation_2": ("2026-09-16", "September 16th"),
    "registration_closes": ("2026-09-12", "September 12th"),
    "orientation_1": ("2026-08-26", "August 26th"),
    "registration_open": ("2026-06-09", "June 9th"),
}


def test_calculate_dates_iros():
    result = dates.calculate_dates("2026-09-30", IROS_OFFSETS)
    assert set(result) == set(IROS_EXPECTED)
    for name, (iso, display) in IROS_EXPECTED.items():
        assert isinstance(result[name], datetime)
        assert result[name].strftime("%Y-%m-%d") == iso, name
        assert dates.format_date_display(result[name]) == display, name


def test_example_settings_give_the_iros_dates(example_dir):
    settings = load.load_event(example_dir).settings
    assert settings["dates"]["offsets"] == IROS_OFFSETS
    computed = dates.computed_dates(settings)
    assert computed == {name: {"date": iso, "display": display}
                        for name, (iso, display) in IROS_EXPECTED.items()}


def test_dates_appear_in_the_published_timeline(reference_dir):
    text = (reference_dir / "timeline.html").read_text(encoding="utf-8")
    for _, display in IROS_EXPECTED.values():
        assert display in text


@pytest.mark.parametrize("day, expected", [
    (1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (10, "10th"), (11, "11th"), (12, "12th"),
    (13, "13th"), (20, "20th"), (21, "21st"), (22, "22nd"), (23, "23rd"), (24, "24th"),
    (30, "30th"), (31, "31st"),
])
def test_ordinals(day, expected):
    assert dates.format_date_display(datetime(2026, 1, day)) == f"January {expected}"


def test_without_ordinal_and_with_a_date():
    assert dates.format_date_display(datetime(2026, 5, 22), include_ordinal=False) == "May 22"
    assert dates.format_date_display(datetime(2026, 5, 22).date()) == "May 22nd"


def test_offsets_cross_year_boundaries():
    result = dates.calculate_dates("2027-01-10", {"registration_open": -113, "after": 30})
    assert result["registration_open"].strftime("%Y-%m-%d") == "2026-09-19"
    assert result["after"].strftime("%Y-%m-%d") == "2027-02-09"


def test_bad_race_day():
    with pytest.raises(ValueError):
        dates.calculate_dates("", IROS_OFFSETS)
    assert dates.computed_dates({"dates": {"race_day": "", "offsets": IROS_OFFSETS}}) == {}
    assert dates.computed_dates({}) == {}
    # Offsets that are not whole numbers are skipped, not fatal.
    out = dates.computed_dates({"dates": {"race_day": "2026-09-30",
                                          "offsets": {"qualification": "x", "track_setup": -3}}})
    assert set(out) == {"race", "track_setup"}


def test_parse_date():
    assert dates.parse_date("2026-09-30").isoformat() == "2026-09-30"
    assert dates.parse_date("30/09/2026") is None
