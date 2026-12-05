"""The results sheet (.xlsx) and `freeze`, against a local CSV server."""

from __future__ import annotations

import json
import re

import openpyxl
import pytest
from openpyxl.worksheet.cell_range import MultiCellRange

from event_tools import cli
from event_tools.bracket import sheet, structure
from event_tools.event.load import load_event

# The engine's bracket for 5 teams (test_structure checks it is generate(5)'s text): its
# losers final has two cars.
FIVE = "A W1: #2 #3 #4 #5\nB W2: #1 A1 A2 A3\nC LF x4: A4 B4\nD GF x4: B1 B2 B3 C1"


def _validated(ws) -> MultiCellRange:
    cells = MultiCellRange()
    for dv in ws.data_validations.dataValidation:
        assert dv.type == "list"
        assert dv.formula1 == "'Teams'!$A$2:$A$" + str(ws.parent["Teams"].max_row)
        for rng in dv.sqref.ranges:
            cells.add(rng.coord)
    return cells


def test_sheet_lists_every_heat_with_dropdowns(h, example_copy):
    path = sheet.write_sheet(example_copy)
    assert path == (example_copy / "results_sheet.xlsx").resolve()
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["Results", "Teams"]
    ws = wb["Results"]
    bracket = h.load_json(example_copy / "bracket.json")
    code = structure.structure_code(bracket["structure"], bracket["seeds"])
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0] == ("Race", "Shown as", "Heat", "1st", "2nd", "3rd", "4th", f"bracket:{code}")
    assert [(r[0], r[2]) for r in rows[1:]] == (
        [(x, 1) for x in "ABCDGEHF"] + [("I", n) for n in range(1, 5)] + [("J", n) for n in range(1, 5)])
    assert rows[1][1] == "Race 1, Winners round 1"
    assert rows[5][1] == "Race 5, Losers"
    assert rows[9][1] == "Race 9, Losers final" and rows[16][1] == "Race 16, Grand final"
    assert all(v is None for r in rows[1:] for v in r[3:])
    assert ws.freeze_panes == "A2"
    assert ws.column_dimensions["D"].width >= 16 and ws.column_dimensions["B"].width >= 20
    validated = _validated(ws)
    used = [f"{col}{row}" for row in range(2, ws.max_row + 1) for col in "DEFG"]
    assert all(c in validated for c in used)
    assert "H2" not in validated and "C2" not in validated
    teams = [r[0] for r in wb["Teams"].iter_rows(values_only=True)]
    assert teams[0] == "Team" and sorted(teams[1:]) == sorted(h.IROS_ORDER)


def test_unused_place_cells_are_greyed(tmp_path):
    folder = tmp_path / "class"
    folder.mkdir()
    teams = [{"id": f"t{i}", "name": f"Team {i}", "affiliation": "", "members": []} for i in range(1, 6)]
    (folder / "teams.json").write_text(json.dumps({"teams": teams}))
    (folder / "bracket.json").write_text(json.dumps({
        "format": {"cars": 4, "uneven": "topup", "lfHeats": 4, "gfHeats": 4, "points": [3, 2, 1, 0]},
        "seeds": [t["id"] for t in teams], "structure": FIVE}))
    out = sheet.write_sheet(folder, tmp_path / "out" / "sheet.xlsx")
    ws = openpyxl.load_workbook(out)["Results"]
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    lf = [r for r in rows if r[0] == "C"]
    assert len(lf) == 4 and all(r[5:7] == ("—", "—") for r in lf)
    validated = _validated(ws)
    for row in range(2, ws.max_row + 1):
        race_cars = 2 if ws.cell(row, 1).value == "C" else 4
        for p in range(1, 5):
            cell = ws.cell(row, 3 + p)
            if p <= race_cars:
                assert cell.coordinate in validated and cell.value is None
            else:
                assert cell.coordinate not in validated
                assert cell.fill.fgColor.rgb.endswith("E6E6E6")


def test_sheet_refuses_a_bracket_without_structure(h, example_copy, capsys):
    h.edit_bracket(example_copy, lambda b: b.update(structure=None))
    with pytest.raises(structure.StructureError, match="no stored structure"):
        sheet.write_sheet(example_copy)
    assert cli.main(["bracket", "sheet", str(example_copy)]) == 1
    assert "no stored structure" in capsys.readouterr().err
    assert not (example_copy / "results_sheet.xlsx").exists()


# ---------------------------------------------------------------------------
# freeze
# ---------------------------------------------------------------------------

def _all_heats_csv(h, code: str, extra: str = "", before: str = "", names: dict | None = None) -> str:
    bracket = h.load_json(h.EXAMPLE / "bracket.json")
    if names is None:
        names = {t["id"]: t["name"] for t in h.load_json(h.EXAMPLE / "teams.json")["teams"]}
    out = f"Race,Shown as,Heat,1st,2nd,3rd,4th,bracket:{code}\n" + before
    for rid, heats in bracket["results"].items():
        for n, heat in enumerate(heats, start=1):
            out += f'{rid},"Race ?, shown",{n},' + ",".join(names[t] for t in heat) + "\n"
            if rid == "C":
                out += ",,,,,,,\n" + extra
    return out


def _sheet_source(h, folder, url):
    """Clear the stored results and point results_source at url (other keys stay)."""
    original = h.load_json(folder / "bracket.json")

    def change(b):
        b["results"] = {}
        b.setdefault("results_source", {}).update(csv_url=url, refresh_seconds=60, frozen=False)

    h.edit_bracket(folder, change)
    return original, structure.structure_code(original["structure"], original["seeds"])


def test_freeze_stores_the_sheet_results(h, example_copy, csv_server):
    url = csv_server.url("/sheet.csv")
    original, code = _sheet_source(h, example_copy, url)
    bad = ("B,,1,Slip Stream,Nobody,Tartan Racing,Boiler Autonomy\n"
           "J,,5,CarBonara,Fireball,Team 3,Mountaineers 1\n"
           "Q,,1,CarBonara,Fireball,Team 3,Mountaineers 1\n"
           "J,,1,CarBonara,Fireball,,\n"
           "A,,1,CarBonara,CarBonara,Fireball,UNICS\n"
           "D,,1,,,,\n")
    # a first, wrong copy of race A: the official row typed below it replaces it
    wrong_a = "A,,1,Fireball,CarBonara,Mountaineers 2,UNICS\n"
    csv_server.csv("/sheet.csv", _all_heats_csv(h, code, bad, before=wrong_a))
    summary = sheet.freeze(example_copy)
    assert summary["races"] == 10 and summary["heats"] == 16 and summary["code"] == code
    reasons = [(s["race"], s["reason"]) for s in summary["skipped"]]
    assert [r for r, _ in reasons] == ["A", "B", "J", "Q", "J", "A"]
    assert reasons[0][1] == "Replaced by row 3."
    text = " | ".join(reason for _, reason in reasons)
    for words in ('"Nobody" (2nd) is not a team', "heats 1 to 4", "no race Q", "Not complete",
                  "named twice"):
        assert words in text
    stored = h.load_json(example_copy / "bracket.json")
    assert stored["results"] == original["results"]
    assert list(stored["results"]) == list(original["results"])
    assert stored["results_source"] == {"csv_url": url, "refresh_seconds": 60, "frozen": True}
    assert load_event(example_copy).bracket["results"] == original["results"]


def test_freeze_keeps_heats_not_run_as_empty_lists(h, example_copy, csv_server):
    url = csv_server.url("/sheet.csv")
    _, code = _sheet_source(h, example_copy, url)
    csv_server.csv("/sheet.csv", f"Race,Heat,1st,2nd,3rd,4th,bracket:{code}\n"
                                 "I,2,Team 3,Tartan Racing,Slip Stream,Mountaineers 2\n"
                                 "I,3,,,,\n")
    summary = sheet.freeze(example_copy)
    assert summary["results"] == {"I": [[], ["team 3", "tartan racing", "slip stream", "mountaineers 2"], [], []]}


def test_freeze_refuses_another_bracket(h, example_copy, csv_server):
    url = csv_server.url("/sheet.csv")
    _, code = _sheet_source(h, example_copy, url)
    csv_server.csv("/sheet.csv", _all_heats_csv(h, "0badc0de"))
    before = (example_copy / "bracket.json").read_text()
    with pytest.raises(sheet.SheetMismatch, match="made for another bracket"):
        sheet.freeze(example_copy)
    assert (example_copy / "bracket.json").read_text() == before


def test_freeze_reports_fetch_errors(h, example_copy, csv_server):
    _sheet_source(h, example_copy, csv_server.url("/missing.csv"))
    with pytest.raises(ValueError, match="HTTP 404"):
        sheet.freeze(example_copy)
    h.edit_bracket(example_copy, lambda b: b["results_source"].update(csv_url=""))
    with pytest.raises(ValueError, match="no results_source.csv_url"):
        sheet.freeze(example_copy)


def test_freeze_accepts_a_google_share_link(h, example_copy, monkeypatch):
    link = "https://docs.google.com/spreadsheets/d/1AbC-dEf_g/edit?usp=sharing#gid=42"
    _, code = _sheet_source(h, example_copy, link)
    fetched = []

    def fake_download(url):
        fetched.append(url)
        return _all_heats_csv(h, code)

    monkeypatch.setattr(sheet, "download", fake_download)
    assert sheet.freeze(example_copy)["heats"] == 16
    assert fetched == ["https://docs.google.com/spreadsheets/d/1AbC-dEf_g/export?format=csv&gid=42"]


def test_cli_freeze(h, example_copy, csv_server, capsys):
    url = csv_server.url("/sheet.csv")
    _, code = _sheet_source(h, example_copy, url)
    csv_server.csv("/sheet.csv", _all_heats_csv(h, code))
    assert cli.main(["bracket", "freeze", str(example_copy)]) == 0
    assert "Saved the results of 10 race(s)" in capsys.readouterr().out


def test_cli_freeze_prints_the_whole_summary(h, example_copy, csv_server, capsys):
    """Like the Event Manager: the counts, every skipped row with its reason, the note."""
    url = csv_server.url("/sheet.csv")
    _, code = _sheet_source(h, example_copy, url)
    bad = ("Q,,1,CarBonara,Fireball,Team 3,Mountaineers 1\n"
           "J,,1,CarBonara,Fireball,,\n")
    csv_server.csv("/sheet.csv", _all_heats_csv(h, code, bad))
    assert cli.main(["bracket", "freeze", str(example_copy)]) == 0
    out = capsys.readouterr().out
    assert "Saved the results of 10 race(s), 16 heat(s), into bracket.json." in out
    assert "2 rows of the sheet were skipped:" in out
    assert re.search(r"^  row \d+, race Q, heat 1: There is no race Q in this bracket\.$", out, re.M)
    assert re.search(r"^  row \d+, race J, heat 1: Not complete: 3rd, 4th are empty\.$", out, re.M)
    assert sheet.FREEZE_NOTE in out


# ---------------------------------------------------------------------------
# Review fixes
# ---------------------------------------------------------------------------

def test_sheet_records_the_names_it_used(h, example_copy):
    """1. The names in a sheet are bound when it is written: bracket.json keeps them."""
    h.edit_bracket(example_copy, lambda b: b["results_source"].update(csv_url="https://x.test/s.csv"))
    sheet.write_sheet(example_copy, example_copy / "out.xlsx")
    source = h.load_json(example_copy / "bracket.json")["results_source"]
    teams = h.load_json(example_copy / "teams.json")["teams"]
    assert source["sheet_names"] == {t["name"]: t["id"] for t in teams}
    assert source["csv_url"] == "https://x.test/s.csv" and source["frozen"] is True


def test_freeze_after_a_rename(h, example_copy, csv_server):
    """1. A team renamed after the sheet was made still counts under its old name."""
    sheet.write_sheet(example_copy, example_copy / "out.xlsx")
    teams = h.load_json(example_copy / "teams.json")
    old = {t["id"]: t["name"] for t in teams["teams"]}
    for t in teams["teams"]:
        if t["id"] == "fireball":
            t["name"] = "Fireball Racing"
    (example_copy / "teams.json").write_text(json.dumps(teams))
    url = csv_server.url("/sheet.csv")
    original, code = _sheet_source(h, example_copy, url)
    csv_server.csv("/sheet.csv", _all_heats_csv(h, code, names=old))
    summary = sheet.freeze(example_copy)
    assert summary["skipped"] == [] and summary["heats"] == 16
    assert h.load_json(example_copy / "bracket.json")["results"] == original["results"]


def test_sheet_cells_are_text(tmp_path, csv_server):
    """4. Names that look like formulas or numbers are written, and read, as text."""
    folder = tmp_path / "odd"
    folder.mkdir()
    names = ["=1+1", "+44", "-x", "@me", "0042"]
    teams = [{"id": f"t{i}", "name": n, "affiliation": "", "members": []} for i, n in enumerate(names, 1)]
    (folder / "teams.json").write_text(json.dumps({"teams": teams}))
    (folder / "bracket.json").write_text(json.dumps({
        "format": {"cars": 4, "uneven": "topup", "lfHeats": 4, "gfHeats": 4, "points": [3, 2, 1, 0]},
        "seeds": [t["id"] for t in teams], "structure": FIVE,
        "results_source": {"csv_url": csv_server.url("/s.csv"), "refresh_seconds": 60, "frozen": False}}))
    out = sheet.write_sheet(folder, tmp_path / "odd.xlsx")
    wb = openpyxl.load_workbook(out)
    cells = [c for (c,) in wb["Teams"].iter_rows(min_row=2)]
    assert sorted(c.value for c in cells) == sorted(names)
    assert {c.data_type for c in cells} == {"s"}
    ws = wb["Results"]
    assert {ws.cell(r, c).data_type for r in range(1, ws.max_row + 1) for c in (1, 2)} == {"s"}
    assert ws["D2"].number_format == "@"
    code = structure.structure_code(FIVE, [t["id"] for t in teams])
    csv_server.csv("/s.csv", f"Race,Shown as,Heat,1st,2nd,3rd,4th,bracket:{code}\n"
                             "A,,1,=1+1,+44,-x,@me\n")
    summary = sheet.freeze(folder)
    assert summary["results"] == {"A": [["t1", "t2", "t3", "t4"]]}


def test_sheet_refuses_teams_with_the_same_name(tmp_path):
    folder = tmp_path / "same"
    folder.mkdir()
    teams = [{"id": f"t{i}", "name": "Team" if i < 3 else f"Team {i}", "affiliation": "", "members": []}
             for i in range(1, 6)]
    (folder / "teams.json").write_text(json.dumps({"teams": teams}))
    (folder / "bracket.json").write_text(json.dumps({"seeds": [t["id"] for t in teams], "structure": FIVE}))
    with pytest.raises(ValueError, match="both named"):
        sheet.write_sheet(folder, tmp_path / "x.xlsx")


def test_freeze_takes_the_last_complete_row(h, example_copy, csv_server):
    """3. Among rows for the same heat, the last complete one is stored."""
    url = csv_server.url("/sheet.csv")
    _, code = _sheet_source(h, example_copy, url)
    csv_server.csv("/sheet.csv", f"Race,Heat,1st,2nd,3rd,4th,bracket:{code}\n"
                                 "A,1,Fireball,CarBonara,Mountaineers 2,UNICS\n"
                                 "A,1,CarBonara,Nobody,Mountaineers 2,UNICS\n"
                                 "A,1,CarBonara,Fireball,Mountaineers 2,UNICS\n")
    summary = sheet.freeze(example_copy)
    assert summary["results"] == {"A": [["carbonara", "fireball", "mountaineers 2", "unics"]]}
    assert [(s["row"], s["reason"]) for s in summary["skipped"]] == [
        (2, "Replaced by row 4."), (3, '"Nobody" (2nd) is not a team of this bracket.')]


def test_freeze_header_rules(h, example_copy, csv_server):
    """8. The header is the first row with Race, Heat and 1st; a missing place column, or
    filled-in rows of which none counts, stop the freeze; an empty sheet is normal."""
    url = csv_server.url("/sheet.csv")
    _, code = _sheet_source(h, example_copy, url)
    head = f"Race,Shown as,Heat,1st,2nd,3rd,4th,bracket:{code}\n"
    csv_server.csv("/sheet.csv", "Race\n" + head + "A,,1,CarBonara,Fireball,Mountaineers 2,UNICS\n")
    assert sheet.freeze(example_copy)["heats"] == 1
    _sheet_source(h, example_copy, url)
    csv_server.csv("/sheet.csv", head.replace("4th", "Fourth") + "A,,1,CarBonara,Fireball,Mountaineers 2,UNICS\n")
    with pytest.raises(ValueError, match='"4th"'):
        sheet.freeze(example_copy)
    csv_server.csv("/sheet.csv", head + "A,,1,Nobody,Fireball,Mountaineers 2,UNICS\nB,,1,Slip Stream,,,\n")
    before = (example_copy / "bracket.json").read_text()
    with pytest.raises(ValueError, match="none of the 2 filled-in rows"):
        sheet.freeze(example_copy)
    assert (example_copy / "bracket.json").read_text() == before
    csv_server.csv("/sheet.csv", head + 'A,"Race 1, Winners round 1",1,,,,\n')
    assert sheet.freeze(example_copy)["results"] == {}


def test_freeze_names_an_html_answer(h, example_copy, csv_server):
    """11. A web page instead of CSV is called a web page."""
    url = csv_server.html("/sheet.csv", "<!DOCTYPE html><html><body>Race Heat 1st</body></html>")
    _sheet_source(h, example_copy, url)
    with pytest.raises(sheet.SheetMismatch, match="HTML"):
        sheet.freeze(example_copy)


def test_freeze_summary_names_the_check_view(h, example_copy, csv_server):
    """2. freeze cannot check the cars of a race; its summary says the page does."""
    url = csv_server.url("/sheet.csv")
    _, code = _sheet_source(h, example_copy, url)
    csv_server.csv("/sheet.csv", _all_heats_csv(h, code))
    note = sheet.freeze(example_copy)["note"]
    assert "?check" in note and "cars" in note


# ---------------------------------------------------------------------------
# Downloading the sheet: size, scheme and redirects
# ---------------------------------------------------------------------------

def test_download_accepts_https_and_loopback_http_only(csv_server):
    url = csv_server.csv("/s.csv", "Race\n")
    assert sheet.download(url) == "Race\n"
    port = url.split(":")[2].split("/")[0]
    assert sheet.download(f"http://localhost:{port}/s.csv") == "Race\n"
    for bad in ("http://example.org/results.csv", "http://10.0.0.5/s.csv", "http://127.0.0.2/s.csv",
                "ftp://127.0.0.1/s.csv", "file:///etc/hostname", "javascript:alert(1)"):
        with pytest.raises(ValueError, match="https"):
            sheet.download(bad)
    assert csv_server.hits["/s.csv"] == 2


def test_download_refuses_a_large_answer(csv_server):
    big = "Race,Heat,1st\n" + "A,1,x\n" * 400_000          # about 2.4 MB
    with pytest.raises(ValueError, match="larger than 2 MB"):
        sheet.download(csv_server.csv("/big.csv", big))
    with pytest.raises(ValueError, match="larger than 2 MB"):
        sheet.download(csv_server.csv("/unsized.csv", ("unsized", big)))
    small = "Race,Heat,1st\n" + "A,1,x\n" * 1000
    assert sheet.download(csv_server.csv("/small.csv", ("unsized", small))) == small


def test_download_follows_only_safe_redirects(csv_server):
    target = csv_server.csv("/target.csv", "Race\n")
    assert sheet.download(csv_server.csv("/same.csv", ("redirect", target))) == "Race\n"
    with pytest.raises(ValueError, match="redirected"):
        sheet.download(csv_server.csv("/away.csv", ("redirect", "http://example.org/s.csv")))
    with pytest.raises(ValueError, match="redirected from http to https"):
        sheet.download(csv_server.csv("/scheme.csv", ("redirect", "https://127.0.0.1:1/s.csv")))
    assert csv_server.hits["/target.csv"] == 1


def test_freeze_refuses_plain_http_elsewhere(h, example_copy):
    _sheet_source(h, example_copy, "http://docs.example.org/sheet.csv")
    with pytest.raises(ValueError, match="https"):
        sheet.freeze(example_copy)


# ---------------------------------------------------------------------------
# Second round: the stored names are merged while the structure code is unchanged
# ---------------------------------------------------------------------------

def _rename(folder, renames: dict) -> None:
    teams = json.loads((folder / "teams.json").read_text())
    for t in teams["teams"]:
        t["name"] = renames.get(t["id"], t["name"])
    (folder / "teams.json").write_text(json.dumps(teams))


def test_second_download_after_a_rename_keeps_the_old_names(h, example_copy, csv_server):
    """Item 2. The uploaded sheet still offers "Fireball": a second .xlsx made after the
    rename must not drop it, live or in freeze."""
    sheet.write_sheet(example_copy, example_copy / "first.xlsx")
    old = {t["id"]: t["name"] for t in h.load_json(example_copy / "teams.json")["teams"]}
    _rename(example_copy, {"fireball": "Fireball Racing"})
    sheet.write_sheet(example_copy, example_copy / "second.xlsx")
    source = h.load_json(example_copy / "bracket.json")["results_source"]
    assert source["sheet_names"]["Fireball"] == "fireball"
    assert source["sheet_names"]["Fireball Racing"] == "fireball"
    assert len(source["sheet_names"]) == 10
    teams = [r[0] for r in openpyxl.load_workbook(example_copy / "second.xlsx")["Teams"].iter_rows(values_only=True)]
    assert "Fireball Racing" in teams and "Fireball" not in teams
    url = csv_server.url("/sheet.csv")
    original, code = _sheet_source(h, example_copy, url)
    csv_server.csv("/sheet.csv", _all_heats_csv(h, code, names=old))
    summary = sheet.freeze(example_copy)
    assert summary["skipped"] == [] and summary["heats"] == 16
    assert h.load_json(example_copy / "bracket.json")["results"] == original["results"]


def test_a_name_that_would_stand_for_two_teams_is_refused(h, example_copy):
    sheet.write_sheet(example_copy, example_copy / "first.xlsx")
    _rename(example_copy, {"fireball": "Fireball Racing", "carbonara": "Fireball"})
    before = (example_copy / "bracket.json").read_text()
    with pytest.raises(ValueError, match=r"'Fireball'.*'fireball'.*'carbonara'|'Fireball'.*'carbonara'.*'fireball'"):
        sheet.write_sheet(example_copy, example_copy / "second.xlsx")
    assert (example_copy / "bracket.json").read_text() == before
    assert not (example_copy / "second.xlsx").exists()


def test_a_new_structure_code_starts_a_fresh_mapping(h, example_copy):
    sheet.write_sheet(example_copy, example_copy / "first.xlsx")
    _rename(example_copy, {"fireball": "Fireball Racing", "carbonara": "Fireball"})
    h.edit_bracket(example_copy, lambda b: b.update(seeds=b["seeds"][1:] + b["seeds"][:1], results={}))
    sheet.write_sheet(example_copy, example_copy / "second.xlsx")
    source = h.load_json(example_copy / "bracket.json")["results_source"]
    teams = h.load_json(example_copy / "teams.json")["teams"]
    assert source["sheet_names"] == {t["name"]: t["id"] for t in teams}
    bracket = h.load_json(example_copy / "bracket.json")
    assert source["sheet_code"] == structure.structure_code(bracket["structure"], bracket["seeds"])
