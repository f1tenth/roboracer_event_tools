"""structure.py against the engine: text form, checks, running order, structure code."""

from __future__ import annotations

import pytest

from event_tools.bracket import sheet, structure

FIVE = "A W1: #2 #3 #4 #5\nB W2: #1 A1 A2 A3\nC LF x4: A4 B4\nD GF x4: B1 B2 B3 C1"


def test_parser_matches_engine_output(engine_run):
    """Every bracket the engine generated (2 to 24 teams, several car counts) reads back
    in Python to the same text, passes the same checks and gets the same running order."""
    checked = 0
    for s in engine_run["structures"]:
        races, errors = structure.parse_text(s["text"])
        assert errors == [], s["label"]
        assert structure.to_text(races) == s["text"], s["label"]
        assert structure.validate(races, len(s["seeds"])) == [], s["label"]
        if "order" in s:
            assert structure.default_order(races) == s["order"], s["label"]
            assert structure.valid_order(s["order"], races)
        checked += 1
    assert checked > 100


def test_structure_code_matches_engine(engine_run):
    for s in engine_run["structures"]:
        assert structure.structure_code(s["text"], s["seeds"]) == s["code"], s["label"]
        if "codeFromText" in s:
            assert s["codeFromText"] == s["code"]


def test_csv_url_matches_engine(engine_run):
    assert len(engine_run["csvUrls"]) >= 8
    for link, expected in engine_run["csvUrls"]:
        assert sheet.csv_url(link) == expected, link


def test_iros_structure(h):
    bracket = h.load_json(h.EXAMPLE / "bracket.json")
    races = structure.bracket_races(bracket)
    assert [r.id for r in races] == list("ABCDEFGHIJ")
    assert structure.default_order(races) == list("ABCDGEHFIJ")
    assert [r.heats for r in races if r.side in ("LF", "GF")] == [4, 4]
    assert all(r.cars == 4 for r in races)
    numbers = structure.race_numbers(races, structure.default_order(races))
    assert numbers["G"] == 5 and numbers["I"] == 9 and numbers["J"] == 13


def test_parse_text_like_the_engine():
    races, errors = structure.parse_text("// comment\n a w1: #2, #5 #6 #9  // note\n\nC lf X2 : A2 A3\nd GF: A1 #1")
    assert errors == []
    assert structure.to_text(races) == "A W1: #2 #5 #6 #9\nC LF x2: A2 A3\nD GF: A1 #1"
    races, errors = structure.parse_text("A W1 #1 #2\nB W1: #1 X")
    assert len(errors) == 2 and errors[0].startswith("Line 1:") and 'slot "X"' in errors[1]


@pytest.mark.parametrize("text, problem", [
    ("A W1: #1 #2\nB GF: A1 A2", None),
    ("A W1: #1 #2\nA GF: A1 A2", "defined twice"),
    ("A W1: #1 #2 #3\nB GF: A1 A2", "uses seed 3"),
    ("A W1: #1 #2\nB GF: A1 C2", "does not exist"),
    ("A W1: #1 #2\nB GF: A1 A1", "feeds two races"),
    ("A W1: #1 #2\nB GF: A1 A3", "takes place 3"),
    ("A W1: #1\nB GF: A1 #2", "at least two cars"),
    ("A W1: #1 #2", "exactly one GF"),
    ("A W1: B1 #1\nB GF: A1 #2", "loop"),
])
def test_validate(text, problem):
    races, errors = structure.parse_text(text)
    assert errors == []
    found = structure.validate(races, 2)
    if problem is None:
        assert found == []
    else:
        assert any(problem in e for e in found), found


def test_bracket_races_refuses_missing_structure():
    with pytest.raises(structure.StructureError, match="no stored structure"):
        structure.bracket_races({"seeds": ["a", "b"], "structure": None})
    with pytest.raises(structure.StructureError, match="Seed 3 never enters"):
        structure.bracket_races({"seeds": ["a", "b", "c"], "structure": "A GF: #1 #2"})


def test_code_changes_with_seeds_and_structure_only():
    text = "A W1: #1 #2 #3 #4\nB GF x2: A1 A2 A3 #5"
    seeds = ["a", "b", "c", "d", "e"]
    code = structure.structure_code(text, seeds)
    assert len(code) == 8 and int(code, 16) >= 0
    assert structure.structure_code(text.lower().replace(" ", "  "), seeds) == code
    assert structure.structure_code(text, seeds[::-1]) != code
    assert structure.structure_code(text.replace("x2", "x3"), seeds) != code
    assert structure.fnv1a("") == "811c9dc5" and structure.fnv1a("a") == "e40c292c"


def test_five_team_text_is_the_engines(engine_run):
    """test_sheet.py's 5-team bracket (a losers final of two cars) is generate(5)'s text."""
    five = next(s for s in engine_run["structures"] if s["label"] == "5 teams topup")
    assert five["text"] == FIVE


def test_parsers_agree_on_awkward_text(engine_run, h):
    """Hand-edited text (non-ASCII digits and letters, control characters, U+2028, a
    byte-order mark, bare carriage returns, lone surrogates): both parsers read the same
    races, report the same errors and compute the same code."""
    data = h.load_json(h.HERE / "awkward_structures.json")
    assert len(engine_run["awkward"]) == len(data["texts"])
    for text, js in zip(data["texts"], engine_run["awkward"]):
        races, errors = structure.parse_text(text)
        assert errors == js["errors"], repr(text)
        assert structure.to_text(races) == js["canonical"], repr(text)
        assert structure.structure_code(text, data["seeds"]) == js["code"], repr(text)


@pytest.mark.parametrize("link, expected", [
    ("https://docs.google.com/spreadsheets/u/1/d/AbC_12-x/edit#gid=8",
     "https://docs.google.com/spreadsheets/d/AbC_12-x/export?format=csv&gid=8"),
    # no gid in the link: none in the address, so Google gives the first tab (a sheet converted
    # from .xlsx numbers its tabs otherwise, and answers 400 to gid=0)
    ("https://docs.google.com/spreadsheets/d/AbC_12-x/pubhtml",
     "https://docs.google.com/spreadsheets/d/AbC_12-x/pub?output=csv"),
    ("https://docs.google.com/spreadsheets/d/AbC_12-x/edit?usp=sharing",
     "https://docs.google.com/spreadsheets/d/AbC_12-x/export?format=csv"),
    ("https://docs.google.com/spreadsheets/d/AbC_12-x/pubhtml?gid=3&single=true",
     "https://docs.google.com/spreadsheets/d/AbC_12-x/pub?output=csv&gid=3&single=true"),
    ("https://docs.google.com/spreadsheets/d/AbC_12-x/pub?output=csv&gid=3",
     "https://docs.google.com/spreadsheets/d/AbC_12-x/pub?output=csv&gid=3"),
])
def test_google_links(link, expected):
    assert sheet.csv_url(link) == expected
