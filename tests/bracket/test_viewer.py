"""The viewer drawn in headless Chrome: the IROS example, the Results page block, edit mode."""

from __future__ import annotations

import csv
import io
import json
import re

import pytest
from bs4 import BeautifulSoup

from event_tools.bracket import render
from event_tools.event.load import load_event


def _names(cells) -> list[str]:
    return [c.get_text(" ", strip=True) for c in cells]


@pytest.fixture(scope="module")
def iros_page(h, tmp_path_factory):
    path = tmp_path_factory.mktemp("viewer") / "bracket.html"
    path.write_text(render.standalone_page(load_event(h.EXAMPLE)), encoding="utf-8")
    return path


def test_bracket_view(browser, iros_page):
    soup = BeautifulSoup(browser.dump_dom(iros_page.as_uri()), "html.parser")
    root = soup.select_one("#rrb-page.rrb.rrb-page")
    assert root is not None and root["data-rrb-tab"] == "bracket"
    assert soup.select_one(".rrb-h1").get_text(strip=True) == "RoboRacer IROS 2026"
    assert soup.select_one(".rrb-champ .rrb-strong").get_text(strip=True) == "CarBonara"
    races = {mt["data-race"]: mt for mt in soup.select(".rrb-mt[data-race]")}
    assert sorted(races) == list("ABCDEFGHIJ")
    gf = races["J"]
    assert _names(gf.select(".rrb-row .rrb-nm")) == ["CarBonara", "Fireball", "Mountaineers 1", "Team 3"]
    assert _names(gf.select(".rrb-row .rrb-sc")) == ["10", "8", "3", "3"]
    assert "rrb-win" in gf.select(".rrb-row")[0]["class"]
    assert races["J"].select_one(".rrb-no").get_text() == "13–16"
    assert _names(races["A"].select(".rrb-row.rrb-win .rrb-nm")) == ["CarBonara"]
    assert races["I"].select_one(".rrb-cap").get_text() == "Losers final"
    # the wires were drawn
    assert all(p.get("d") for p in soup.select("svg.rrb-wires path"))
    assert len(soup.select("svg.rrb-wires path")) == 2


def test_standings_view(browser, iros_page, h):
    soup = BeautifulSoup(browser.dump_dom(iros_page.as_uri() + "#standings"), "html.parser")
    rows = soup.select(".rrb-standings tbody tr")
    assert len(rows) == 9
    assert _names(r.select_one(".rrb-team") for r in rows) == h.IROS_ORDER
    assert _names(r.select_one(".rrb-place") for r in rows)[:4] == [
        "\U0001F947 1st", "\U0001F948 2nd", "\U0001F949 3rd", "4th"]
    assert [r.select_one(".rrb-team strong") is not None for r in rows] == [True] * 3 + [False] * 6
    members = {t["name"]: ", ".join(t["members"])
               for t in h.load_json(h.EXAMPLE / "teams.json")["teams"]}
    assert [r.select_one(".rrb-members").get_text() for r in rows] == [members[n] for n in h.IROS_ORDER]
    assert rows[0].select("td")[-1].get_text() == "Grand final · 10 pts"
    assert rows[8].select("td")[-1].get_text() == "Out in race 5"


def test_schedule_view(browser, iros_page):
    soup = BeautifulSoup(browser.dump_dom(iros_page.as_uri() + "#schedule"), "html.parser")
    rows = soup.select(".rrb-table tbody tr")
    assert len(rows) == 16
    assert rows[0].select("td")[1].get_text() == "10:00"
    assert rows[15].select("td")[1].get_text() == "13:45"
    assert all("rrb-done" in r["class"] for r in rows)


def _host_page(folder, block: str, css_href: str | None = None) -> str:
    link = f'<link rel="stylesheet" href="{css_href}">' if css_href else ""
    page = folder / "results.html"
    page.write_text("<!DOCTYPE html>\n<html><head><meta charset='utf-8'><title>Results</title>"
                    f"{link}</head><body><div id='main'><section class='post'>"
                    "<h3>Final Standings</h3><p>Intro text.</p>\n" + block +
                    "</section></div></body></html>\n", encoding="utf-8")
    return page.as_uri()


def test_results_block(browser, h, tmp_path):
    block = render.results_block(load_event(h.EXAMPLE))
    soup = BeautifulSoup(browser.dump_dom(_host_page(tmp_path, block)), "html.parser")
    root = soup.select_one('.rrb-block[data-compare="skip"]')
    assert root is not None
    view = root.select_one("#rrb-results.rrb.rrb-embed")
    assert _names(r.select_one(".rrb-team") for r in view.select(".rrb-standings tbody tr")) == h.IROS_ORDER
    assert view.select_one(".rrb-subhead .rrb-h").get_text() == "Bracket"
    assert view.select_one(".rrb-subhead .rrb-h").name == "h3"
    assert view.select_one("a.rrb-link")["href"] == "bracket.html"
    assert len(view.select(".rrb-mt[data-race]")) == 10
    assert view.select_one(".rrb-champ .rrb-strong").get_text() == "CarBonara"
    # the host page's heading is the only "Final Standings"
    assert len(soup.find_all(string=re.compile("Final Standings"))) == 1
    # frozen results: nothing is fetched, no live note
    assert view.select_one(".rrb-livebar") is None


def test_open_places_and_generated_structure(browser, h, example_copy, tmp_path):
    """No results yet and no stored structure: the viewer generates a bracket in the
    browser and every place shows as open."""
    h.edit_bracket(example_copy, lambda b: b.update(results={}, structure=None))
    page = tmp_path / "open.html"
    page.write_text(render.standalone_page(load_event(example_copy)), encoding="utf-8")
    soup = BeautifulSoup(browser.dump_dom(page.as_uri() + "#standings"), "html.parser")
    rows = soup.select(".rrb-standings tbody tr")
    assert len(rows) == 9
    assert _names(r.select_one(".rrb-team") for r in rows) == ["Open"] * 9
    soup = BeautifulSoup(browser.dump_dom(page.as_uri()), "html.parser")
    assert len(soup.select(".rrb-mt[data-race]")) == 10
    assert soup.select_one(".rrb-champ") is None
    first = soup.select_one('.rrb-mt[data-race="A"]')
    assert _names(first.select(".rrb-nm")) == ["CarBonara", "Mountaineers 2", "Fireball", "UNICS"]


def test_edit_mode(browser, h, example_copy, tmp_path):
    """editable: true opens the result-entry dialog; each place click calls onChange with
    the results in bracket.json form."""
    h.edit_bracket(example_copy, lambda b: b.update(results={}))
    data = render.view_data(load_event(example_copy))
    page = tmp_path / "edit.html"
    page.write_text(
        "<!DOCTYPE html>\n<html><head><meta charset='utf-8'><title>edit</title>"
        f"<style>{(h.STATIC / 'bracket.css').read_text()}</style></head><body>"
        "<div id='v'></div><pre id='out'>[]</pre>\n"
        + h.script_tag(h.STATIC / "engine.js") + h.script_tag(h.STATIC / "view.js") +
        "<script>\n"
        f"var calls = [];\nvar data = {h.json_for_script(data)};\n"
        "var view = RRBracket.mount(document.getElementById('v'), {data: data, editable: true,\n"
        "  onChange: function (results) { calls.push(results); }});\n"
        "function click(sel) { var el = document.querySelector(sel); if (!el) throw new Error('no ' + sel); el.click(); }\n"
        "var order = ['carbonara', 'fireball', 'mountaineers 2'];\n"
        "setTimeout(function () {\n"
        "  click('.rrb-box[data-id=\"A\"]');\n"
        "  var i = 0;\n"
        "  (function next() {\n"
        "    setTimeout(function () {\n"
        "      if (i < order.length) { click('.rrb-pbtn[data-heat=\"0\"][data-team=\"' + order[i] + '\"][data-p=\"' + (i + 1) + '\"]'); i++; next(); return; }\n"
        "      var dialog = !!document.querySelector('.rrb-dialog');\n"
        "      document.getElementById('out').textContent = JSON.stringify({calls: calls, dialog: dialog, results: view.results()});\n"
        "    }, 10);\n"
        "  })();\n"
        "}, 10);\n"
        "</script></body></html>\n", encoding="utf-8")
    dom = browser.dump_dom(page.as_uri())
    out = json.loads(BeautifulSoup(dom, "html.parser").select_one("#out").get_text())
    assert out["dialog"] is True
    assert len(out["calls"]) == 3
    assert out["calls"][0] == {} and out["calls"][1] == {}
    # the third click leaves one car and one place: the dialog fills it in
    expected = {"A": [["carbonara", "fireball", "mountaineers 2", "unics"]]}
    assert out["calls"][2] == expected
    assert out["results"] == expected


def test_read_only_by_default(browser, iros_page):
    """Without editable, the dialog shows places but has no place buttons."""
    soup = BeautifulSoup(browser.dump_dom(iros_page.as_uri()), "html.parser")
    assert soup.select(".rrb-pbtn") == []
    assert soup.select('[data-act="place"]') == []


# ---------------------------------------------------------------------------
# Review fixes
# ---------------------------------------------------------------------------

def _page_for(folder, name="page.html") -> str:
    page = folder / name
    page.write_text(render.standalone_page(load_event(folder)), encoding="utf-8")
    return page.as_uri()


def test_break_inside_a_series(browser, h, example_copy):
    """6. A lunch after race 10 (heat 2 of the losers final) sits after race 10, and races
    11 and 12 start after it."""
    h.edit_bracket(example_copy, lambda b: b["timing"].update(breaks=[{"after": 10, "min": 60, "label": "Lunch"}]))
    soup = BeautifulSoup(browser.dump_dom(_page_for(example_copy) + "#schedule"), "html.parser")
    rows = [[td.get_text(" ", strip=True) for td in tr.select("td")][:3] for tr in soup.select(".rrb-table tbody tr")]
    assert rows[9][:2] == ["10", "12:15"]
    assert rows[10] == ["", "12:30", "Lunch"]
    assert rows[11][:2] == ["11", "13:30"] and rows[12][:2] == ["12", "13:45"]
    assert rows[13][:2] == ["13", "14:00"]


def test_frozen_heat_that_names_another_team(browser, h, example_copy):
    """2. A stored heat naming a team that is not in the race is ignored on its own: the
    grand final keeps heats 1 to 3, everything before it stays, and ?check lists it."""
    h.edit_bracket(example_copy, lambda b: b["results"]["J"].__setitem__(
        3, ["carbonara", "fireball", "mountaineers 1", "slip stream"]))
    uri = _page_for(example_copy)
    soup = BeautifulSoup(browser.dump_dom(uri + "?check"), "html.parser")
    gf = soup.select_one('.rrb-mt[data-race="J"]')
    assert _names(gf.select(".rrb-nm")) == ["CarBonara", "Fireball", "Team 3", "Mountaineers 1"]
    assert _names(gf.select(".rrb-sc")) == ["7", "6", "3", "2"]
    assert soup.select_one(".rrb-champ") is None
    assert _names(soup.select('.rrb-mt[data-race="I"] .rrb-row.rrb-win .rrb-nm')) == ["Team 3"]
    ignored = soup.select("[data-rrb-ignored]")
    assert [i["data-rrb-ignored"] for i in ignored] == ["J-4"]
    assert '"Slip Stream" is not in race J.' in ignored[0].get_text()
    soup = BeautifulSoup(browser.dump_dom(uri + "#standings"), "html.parser")
    teams = _names(r.select_one(".rrb-team") for r in soup.select(".rrb-standings tbody tr"))
    assert teams == ["Open"] * 4 + h.IROS_ORDER[4:]


def test_partly_run_series(browser, h, example_copy):
    """A grand final with two of four heats run: points so far, no champion, open places."""
    h.edit_bracket(example_copy, lambda b: b["results"]["J"].__setitem__(slice(2, 4), [[], []]))
    uri = _page_for(example_copy)
    soup = BeautifulSoup(browser.dump_dom(uri), "html.parser")
    gf = soup.select_one('.rrb-mt[data-race="J"]')
    assert "rrb-next" in gf["class"]
    assert _names(gf.select(".rrb-nm")) == ["CarBonara", "Fireball", "Team 3", "Mountaineers 1"]
    assert _names(gf.select(".rrb-sc")) == ["4", "4", "3", "1"]
    assert gf.select(".rrb-row.rrb-win") == [] and soup.select_one(".rrb-champ") is None
    soup = BeautifulSoup(browser.dump_dom(uri + "#schedule"), "html.parser")
    rows = soup.select(".rrb-table tbody tr")
    assert ["rrb-done" in r["class"] for r in rows[12:16]] == [True, True, False, False]
    assert "rrb-next" in rows[14]["class"]


def test_markup_in_names_is_text(browser, h, example_copy):
    """13. A name holding markup is drawn as text, not as elements."""
    name = '<b>Bold</b> & "q" <img src=x onerror="document.title=\'pwned\'">'
    teams = h.load_json(example_copy / "teams.json")
    for t in teams["teams"]:
        if t["id"] == "carbonara":
            t["name"] = name
            t["members"] = ["<i>member</i>"]
    (example_copy / "teams.json").write_text(json.dumps(teams))
    uri = _page_for(example_copy)
    soup = BeautifulSoup(browser.dump_dom(uri + "#standings"), "html.parser")
    assert soup.title.get_text() != "pwned"
    first = soup.select(".rrb-standings tbody tr")[0]
    assert first.select_one(".rrb-team").get_text() == name
    assert first.select_one(".rrb-members").get_text() == "<i>member</i>"
    root = soup.select_one("#rrb-page")
    assert root.select("b, img, i:not(.rrb-dot):not(.rrb-i)") == []
    soup = BeautifulSoup(browser.dump_dom(uri), "html.parser")
    assert soup.select_one(".rrb-champ .rrb-strong").get_text() == name
    assert soup.select_one("#rrb-page").select("b, img") == []


def test_edit_mode_with_prototype_named_ids(browser, h, tmp_path):
    """10. Team ids that are names of built-in object properties work in result entry."""
    ids = ["constructor", "__proto__", "toString", "valueOf"]
    data = {"title": "T", "teams": [{"id": i, "name": "Team " + i, "members": []} for i in ids],
            "bracket": {"seeds": ids, "structure": "A GF x2: #1 #2 #3 #4", "results": {}}}
    page = tmp_path / "proto.html"
    page.write_text(
        "<!DOCTYPE html>\n<html><head><meta charset='utf-8'><title>proto</title></head><body>"
        "<div id='v'></div><pre id='out'>[]</pre>\n"
        + h.script_tag(h.STATIC / "engine.js") + h.script_tag(h.STATIC / "view.js") +
        "<script>\n"
        f"var calls = [];\nvar data = {h.json_for_script(data)};\n"
        "var view = RRBracket.mount(document.getElementById('v'), {data: data, editable: true,\n"
        "  onChange: function (results) { calls.push(results); }});\n"
        "function click(sel) { var el = document.querySelector(sel); if (!el) throw new Error('no ' + sel); el.click(); }\n"
        "var steps = [['__proto__', 1], ['constructor', 2], ['toString', 3]], i = 0;\n"
        "setTimeout(function () {\n"
        "  click('.rrb-box[data-id=\"A\"]');\n"
        "  (function next() {\n"
        "    setTimeout(function () {\n"
        "      if (i < steps.length) { click('.rrb-pbtn[data-heat=\"0\"][data-team=\"' + steps[i][0] + '\"][data-p=\"' + steps[i][1] + '\"]'); i++; next(); return; }\n"
        "      document.getElementById('out').textContent = JSON.stringify({calls: calls, results: view.results()});\n"
        "    }, 10);\n"
        "  })();\n"
        "}, 10);\n"
        "</script></body></html>\n", encoding="utf-8")
    out = json.loads(BeautifulSoup(browser.dump_dom(page.as_uri()), "html.parser").select_one("#out").get_text())
    expected = {"A": [["__proto__", "constructor", "toString", "valueOf"], []]}
    assert len(out["calls"]) == 3 and out["calls"][2] == expected
    assert out["results"] == expected


def test_csv_exports_do_not_run_formulas(browser, h, example_copy, tmp_path):
    """Item 3, second round. Team names that a spreadsheet would run as a formula are
    written with a leading ' in both CSV exports; numbers are left alone."""
    odd = {"carbonara": "=1+1", "fireball": "+44", "mountaineers 1": "-x", "team 3": "@me",
           "mountaineers 2": "\tTab", "tartan racing": "\rCR"}
    teams = h.load_json(example_copy / "teams.json")
    for t in teams["teams"]:
        t["name"] = odd.get(t["id"], t["name"])
    (example_copy / "teams.json").write_text(json.dumps(teams))
    data = render.view_data(load_event(example_copy))
    page = tmp_path / "csv.html"
    page.write_text(
        "<!DOCTYPE html>\n<html><head><meta charset='utf-8'><title>csv</title></head><body>"
        "<div id='v'></div><pre id='out'></pre>\n"
        + h.script_tag(h.STATIC / "engine.js") + h.script_tag(h.STATIC / "view.js") +
        f"<script>var view = RRBracket.mount(document.getElementById('v'), {{data: {h.json_for_script(data)}}});\n"
        "document.getElementById('out').textContent = JSON.stringify([view.scheduleCsv(), view.standingsCsv()]);"
        "</script></body></html>\n", encoding="utf-8")
    out = BeautifulSoup(browser.dump_dom(page.as_uri()), "html.parser").select_one("#out").get_text()
    schedule, standings = (list(csv.reader(io.StringIO(text))) for text in json.loads(out))
    cells = {c for row in schedule + standings for c in row}
    for name in odd.values():
        assert name not in cells and "'" + name in cells
    assert not any(c[:1] in ("=", "+", "-", "@", "\t", "\r") for c in cells)
    assert standings[1][:3] == ["1", "'=1+1", "2"] and standings[1][4] == "10"
    assert schedule[1][0] == "1" and schedule[1][1] == "10:00"
