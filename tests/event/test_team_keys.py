"""Team keys of every script, ids with such keys in an event folder, a broken private
file, create-only saves, and the header check of the form exports."""

from __future__ import annotations

import csv
import json
import re
import shutil
import unicodedata
from pathlib import Path

import pytest

from event_tools import certification as cert
from event_tools.event import load
from event_tools.manager.files import ABSENT

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "manager" / "fixtures" / "certification"


def old_key(name: str) -> str:
    """normalize_team_name as it was before it learnt other scripts (ASCII only)."""
    s = str(name).strip().lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def fixture_team_names() -> list[str]:
    names = []
    for path, column in ((FIXTURES / "Roboracer Registration - Form Responses.csv", 6),
                         (FIXTURES / "Roboracer VideoSubmission - Form Responses.csv", 3),
                         (FIXTURES / "Roboracer HardwareList - Form Responses.csv", 3)):
        with open(path, newline="", encoding="utf-8") as f:
            names += [row[column] for row in list(csv.reader(f))[1:]]
    teams = json.loads((REPO / "examples" / "iros2026" / "teams.json").read_text())["teams"]
    names += [t["name"] for t in teams] + [t["id"] for t in teams]
    return names


@pytest.mark.parametrize("name", fixture_team_names() + [
    "AIR UOP (tentative)", "air-uop", "  Team_3 ", "Mountaineers #1", "C++ Bots", "f1/10 UPenn",
    "Team   Kestrel\t(tentative)", "DK-Racing!!", "Fireball (UNC) 2"])
def test_ascii_names_keep_their_keys(name):
    assert cert.normalize_team_name(name) == old_key(name)


@pytest.mark.parametrize("name, key", [
    ("清华 Racing", "清华 racing"),
    ("北大 Racing", "北大 racing"),
    ("東京ロボ", "東京ロボ"),
    ("Équipe Rapide (provisoire)", "équipe rapide"),
    ("ＴＥＡＭ　Ｘ（仮）", "team x"),          # full-width forms fold to ASCII
    ("Straße-Flitzer", "strasse flitzer"),
    ("Команда Скорость", "команда скорость"),
    ("टीम गति", "टीम गति"),                    # combining vowel signs stay with their letters
    ("فريق السرعة", "فريق السرعة"),
])
def test_names_of_every_script_get_their_own_key(name, key):
    assert cert.normalize_team_name(name) == unicodedata.normalize("NFC", key)


def test_different_scripts_never_collapse_to_one_key():
    keys = {cert.normalize_team_name(n) for n in ("清华 Racing", "北大 Racing", "Racing")}
    assert len(keys) == 3


def test_a_name_without_letters_or_digits_gets_a_hash_key():
    rocket = cert.normalize_team_name("🚀🚀")
    assert rocket and rocket == cert.normalize_team_name("🚀🚀")
    assert re.fullmatch(r"team [0-9a-f]{8}", rocket)
    assert cert.normalize_team_name("!!!") != cert.normalize_team_name("???")
    assert cert.normalize_team_name("(tentative)").startswith("team ")
    assert cert.normalize_team_name("") == "" and cert.normalize_team_name("   ") == ""
    assert cert.normalize_team_name(None) == ""


def test_ids_of_every_script_pass_check(starter_copy):
    ids = ["清华 racing", "東京ロボ", cert.normalize_team_name("🚀🚀"), "команда"]
    (starter_copy / "teams.json").write_text(json.dumps({"teams": [
        {"id": i, "name": i.title(), "affiliation": "", "members": []} for i in ids]}, ensure_ascii=False))
    (starter_copy / "bracket.json").write_text(json.dumps({"seeds": ids}, ensure_ascii=False))
    problems = [p for p in load.check(starter_copy) if p.level == "error"]
    assert problems == []


# ---------------------------------------------------------------------------
# A broken private file never stops the public data from loading
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("content, message", [
    ('{"ticks": {', "not valid JSON"),
    ("[]", "must hold one JSON object"),
    ('{"x": NaN}', "NaN"),
])
def test_a_broken_private_file_does_not_stop_loading(starter_copy, content, message):
    (starter_copy / "private").mkdir()
    (starter_copy / "private" / "certification.json").write_text(content)
    event = load.load_event(starter_copy)
    assert event.private is None
    assert event.private_error and message in event.private_error
    assert event.private_error.startswith("private/certification.json")
    assert event.settings["event"]["conference_name"]
    errors = [p for p in load.check(starter_copy) if p.where == "private/certification.json"]
    assert errors and errors[0].level == "error"


def test_a_good_private_file_has_no_error(starter_copy):
    load.save_private(starter_copy, {"ticks": {}})
    event = load.load_event(starter_copy)
    assert event.private == {"ticks": {}} and event.private_error is None


def test_save_teams_can_insist_on_creating(starter_copy):
    with pytest.raises(load.ChangedOnDisk):
        load.save_teams(starter_copy, [], expected_mtime=ABSENT)
    (starter_copy / "teams.json").unlink()
    load.save_teams(starter_copy, [{"id": "a", "name": "A", "affiliation": "", "members": []}],
                    expected_mtime=ABSENT)
    assert json.loads((starter_copy / "teams.json").read_text())["teams"][0]["id"] == "a"
    assert not list(starter_copy.glob(".teams.json.*"))


# ---------------------------------------------------------------------------
# Header check of the form exports
# ---------------------------------------------------------------------------

def with_google_email_column(src: Path, dst: Path) -> Path:
    """The export as Google writes it once a form collects email addresses: an
    "Email Address" column right after the timestamp."""
    with open(src, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    out = [[rows[0][0], "Email Address", *rows[0][1:]]]
    out += [[r[0], r[2], *r[1:]] for r in rows[1:]]
    with open(dst, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(out)
    return dst


@pytest.mark.parametrize("name, loader", [
    ("Roboracer Registration - Form Responses.csv", cert.load_registrations),
    ("Roboracer VideoSubmission - Form Responses.csv", cert.load_video_submissions),
    ("Roboracer HardwareList - Form Responses.csv", cert.load_hardware_submissions),
])
def test_googles_email_address_column_is_skipped(tmp_path, name, loader):
    plain = loader(FIXTURES / name)
    shifted = loader(with_google_email_column(FIXTURES / name, tmp_path / name))
    assert [vars(x) for x in shifted] == [vars(x) for x in plain]


def test_an_unexpected_column_stops_the_export_with_both_headers(tmp_path):
    src = FIXTURES / "Roboracer VideoSubmission - Form Responses.csv"
    with open(src, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    bad = tmp_path / "video.csv"
    with open(bad, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([[r[0], "x", *r[1:]] for r in rows])   # an extra column
    with pytest.raises(cert.ExportHeaderError) as e:
        cert.load_video_submissions(bad)
    text = str(e.value)
    assert "Expected" in text and "Found" in text
    assert "Timestamp | x | Full name | Email address | Team name" in text
    assert "@" not in text


def test_a_header_only_export_is_accepted(tmp_path):
    p = tmp_path / "hardware.csv"
    shutil.copy(FIXTURES / "Roboracer HardwareList - Form Responses.csv", p)
    p.write_text(p.read_text().splitlines()[0] + "\n")
    assert cert.load_hardware_submissions(p) == []
