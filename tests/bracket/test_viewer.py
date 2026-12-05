"""The viewer drawn in headless Chrome: the IROS example, the Results page block, edit mode."""

from __future__ import annotations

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
    assert soup.select_one(".rrb-h1").get_text(strip=True) == "Roboracer IROS 2026"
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
