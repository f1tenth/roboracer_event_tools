"""render.py: the Results page block, the standalone page and the export."""

from __future__ import annotations

import json
import re
import shutil

import pytest
from bs4 import BeautifulSoup

from event_tools import cli
from event_tools.bracket import render
from event_tools.event.load import load_event


def test_no_bracket_no_block(tmp_path, h):
    folder = tmp_path / "event"
    shutil.copytree(h.EXAMPLE, folder)
    (folder / "bracket.json").unlink()
    event = load_event(folder)
    assert render.results_block(event) == ""
    assert render.standalone_page(event) is None


def test_block_is_self_contained(h):
    block = render.results_block(load_event(h.EXAMPLE))
    soup = BeautifulSoup(block, "html.parser")
    root = soup.contents[0]
    assert root.name == "div" and root["data-compare"] == "skip"
    assert soup.select("link") == [] and soup.select("[src]") == [] and soup.select("[href]") == []
    assert "fonts.googleapis" not in block and "@import" not in block
    assert soup.select_one("style") is not None
    data = json.loads(soup.select_one('script[type="application/json"]').string)
    assert data["title"] == "Roboracer IROS 2026"
    assert data["bracket"]["seeds"][0] == "team 3"
    assert set(data["teams"][0]) == {"id", "name", "members"}
    assert "Final Standings" not in block
    # every rule of the stylesheet is scoped under .rrb
    css = soup.select_one("style").string
    selectors = re.findall(r"([^{}]+)\{", re.sub(r"/\*.*?\*/", "", css, flags=re.S))
    assert len(selectors) > 100
    for group in (g.strip() for g in selectors if not g.strip().startswith("@")):
        for sel in re.split(r",(?![^()]*\))", group):
            sel = sel.strip()
            if sel and not re.match(r"^(from|to|\d+%)$", sel):
                assert sel.startswith(".rrb"), sel


def test_data_cannot_end_the_script(h, tmp_path):
    folder = tmp_path / "event"
    shutil.copytree(h.EXAMPLE, folder)
    teams = h.load_json(folder / "teams.json")
    teams["teams"][0]["name"] = "</script><script>alert(1)</script> & <b>"
    (folder / "teams.json").write_text(json.dumps(teams))
    for html in (render.results_block(load_event(folder)), render.standalone_page(load_event(folder))):
        assert "<script>alert(1)" not in html
        assert "\\u003c/script\\u003e\\u003cscript\\u003ealert(1)" in html


def test_page_title_falls_back(h, tmp_path):
    folder = tmp_path / "bare"
    folder.mkdir()
    for name in ("teams.json", "bracket.json"):
        shutil.copy(h.EXAMPLE / name, folder / name)
    assert render.bracket_title(load_event(folder)) == "Roboracer bracket"
    h.edit_bracket(folder, lambda b: b.update(title="ESE 6150 Race 3"))
    assert render.bracket_title(load_event(folder)) == "ESE 6150 Race 3"
    assert "<title>Bracket \u00b7 ESE 6150 Race 3</title>" in render.standalone_page(load_event(folder))


def test_export_from_a_folder_with_only_the_two_json_files(browser, h, tmp_path, capsys):
    folder = tmp_path / "class_race"
    folder.mkdir()
    for name in ("teams.json", "bracket.json"):
        shutil.copy(h.EXAMPLE / name, folder / name)
    out = tmp_path / "out" / "bracket.html"
    assert cli.main(["bracket", "export", str(folder), "--out", str(out)]) == 0
    assert f"Wrote {out.resolve()}." in capsys.readouterr().out
    assert sorted(p.name for p in out.parent.iterdir()) == ["bracket.html"]
    html = out.read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")
    # nothing local is fetched: no src attributes, only the Google Fonts links
    assert soup.select("[src]") == []
    assert {link["href"].split("/")[2] for link in soup.select("link")} == {
        "fonts.googleapis.com", "fonts.gstatic.com"}
    dom = BeautifulSoup(browser.dump_dom(out.as_uri()), "html.parser")
    assert dom.select_one(".rrb-h1").get_text() == "Roboracer bracket"
    assert dom.select_one(".rrb-champ .rrb-strong").get_text() == "CarBonara"
    assert sorted(p.name for p in folder.iterdir()) == ["bracket.json", "teams.json"]


def test_static_files_have_no_hosted_or_stored_state(h):
    for name in ("engine.js", "view.js"):
        text = (h.STATIC / name).read_text(encoding="utf-8").lower()
        for word in ("claude", "localstorage", "sessionstorage", "indexeddb"):
            assert word not in text, f"{name}: {word}"
        assert "</script" not in text
    view = (h.STATIC / "view.js").read_text(encoding="utf-8")
    assert view.count("fetch(") == 1 and "cache: 'no-store'" in view


def test_non_finite_numbers_fail_clearly(h):
    """12. NaN or Infinity would make the page's JSON unreadable: refuse, naming the value.
    (The event loader also refuses them in files; this guards data built in memory.)"""
    event = load_event(h.EXAMPLE)
    event.bracket["format"]["points"][1] = float("nan")
    with pytest.raises(ValueError, match=r"bracket\.format\.points\[1\] is NaN"):
        render.results_block(event)
    with pytest.raises(ValueError, match="NaN"):
        render.standalone_page(event)
    event = load_event(h.EXAMPLE)
    event.bracket["scores"]["team 3"] = float("-inf")
    with pytest.raises(ValueError, match=r"bracket\.scores\.team 3 is -Infinity"):
        render.results_block(event)
