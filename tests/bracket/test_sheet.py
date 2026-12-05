"""The results sheet (.xlsx) and `freeze`, against a local CSV server."""

from __future__ import annotations

import json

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

def _all_heats_csv(h, code: str, extra: str = "") -> str:
    bracket = h.load_json(h.EXAMPLE / "bracket.json")
    names = {t["id"]: t["name"] for t in h.load_json(h.EXAMPLE / "teams.json")["teams"]}
    out = f"Race,Shown as,Heat,1st,2nd,3rd,4th,bracket:{code}\n"
    for rid, heats in bracket["results"].items():
        for n, heat in enumerate(heats, start=1):
            out += f'{rid},"Race ?, shown",{n},' + ",".join(names[t] for t in heat) + "\n"
            if rid == "C":
                out += ",,,,,,,\n" + extra
    return out


def _sheet_source(h, folder, url):
    original = h.load_json(folder / "bracket.json")
    h.edit_bracket(folder, lambda b: b.update(
        results={}, results_source={"csv_url": url, "refresh_seconds": 60, "frozen": False}))
    return original, structure.structure_code(original["structure"], original["seeds"])


def test_freeze_stores_the_sheet_results(h, example_copy, csv_server):
    url = csv_server.url("/sheet.csv")
    original, code = _sheet_source(h, example_copy, url)
    bad = ("B,,1,Slip Stream,Nobody,Tartan Racing,Boiler Autonomy\n"
           "J,,5,CarBonara,Fireball,Team 3,Mountaineers 1\n"
           "Q,,1,CarBonara,Fireball,Team 3,Mountaineers 1\n"
           "J,,1,CarBonara,Fireball,,\n"
           "A,,1,CarBonara,CarBonara,Fireball,UNICS\n"
           "A,,1,Fireball,CarBonara,Mountaineers 2,UNICS\n"
           "D,,1,,,,\n")
    csv_server.csv("/sheet.csv", _all_heats_csv(h, code, bad))
    summary = sheet.freeze(example_copy)
    assert summary["races"] == 10 and summary["heats"] == 16 and summary["code"] == code
    reasons = [(s["race"], s["reason"]) for s in summary["skipped"]]
    assert [r for r, _ in reasons] == ["B", "J", "Q", "J", "A", "A"]
    text = " | ".join(reason for _, reason in reasons)
    for words in ('"Nobody" (2nd) is not a team', "heats 1 to 4", "no race Q", "Not complete",
                  "named twice", "already on row"):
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
