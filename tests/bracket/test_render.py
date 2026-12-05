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
    assert data["title"] == "RoboRacer IROS 2026"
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
    assert render.bracket_title(load_event(folder)) == "RoboRacer bracket"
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
    # nothing is fetched, locally or from another host: the brand's tokens and fonts
    # are inlined, the favicon is a data address
    assert soup.select("[src]") == []
    assert [(link["rel"], link["href"][:5]) for link in soup.select("link")] == [(["icon"], "data:")]
    assert "//" not in re.sub(r"data:[^\")]+|http://www\.w3\.org/2000/svg", "", "".join(
        str(el) for el in soup.select("style, link")))
    assert html.count("data:font/woff2;base64,") == 3 and "--rr-ink-950" in html
    dom = BeautifulSoup(browser.dump_dom(out.as_uri()), "html.parser")
    assert dom.select_one(".rrb-h1").get_text() == "RoboRacer bracket"
    # the ink bar: the wordmark, and "Bracket" for a folder with no event
    bar = dom.select_one("header.rrb.rrb-pagebar")
    assert bar.select_one("svg")["aria-label"] == "RoboRacer" and bar.select_one("a") is None
    assert bar.select_one(".rrb-pagebar-event").get_text() == "Bracket"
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


# ---------------------------------------------------------------------------
# The brand
# ---------------------------------------------------------------------------

def test_stylesheet_takes_everything_from_the_brand_tokens(h):
    from event_tools import brand
    css = re.sub(r"/\*.*?\*/", "", (h.STATIC / "bracket.css").read_text(encoding="utf-8"), flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css)
    assert not re.search(r"\b(?:rgba?|hsla?|oklch|color-mix)\(", css)
    assert not re.search(r"font-family:(?!\s*(?:var\(|inherit))", css)
    assert not re.search(r"border-radius:(?!\s*(?:var\(|0;))", css)
    names = set(re.findall(r"var\(--(rr-[\w-]+)\)", css))
    assert {"rr-paper-50", "rr-text-strong", "rr-cyan", "rr-violet", "rr-font-display"} <= names
    for name in names:
        brand.token(name)


def test_standalone_page_inlines_the_brand_and_has_the_ink_bar(h):
    from event_tools import brand
    page = render.standalone_page(load_event(h.EXAMPLE))
    soup = BeautifulSoup(page, "html.parser")
    assert brand.tokens_css() in page and page.count("data:font/woff2;base64,") == 3
    assert soup.select("link[rel=stylesheet]") == [] and soup.select("[src]") == []
    assert "fonts.googleapis" not in page and "fonts.gstatic" not in page
    bar = soup.select_one("body > header.rrb.rrb-pagebar")
    assert bar.select_one("svg")["aria-label"] == "RoboRacer"
    assert bar.select_one(".rrb-pagebar-event").get_text() == "IROS 2026"
    assert bar.select_one("a") is None          # no site to go back to


def test_site_copy_links_the_sites_brand_files(h):
    page = render.standalone_page(load_event(h.EXAMPLE), brand_href="assets/brand", home_href="index.html")
    soup = BeautifulSoup(page, "html.parser")
    assert [link["href"] for link in soup.select("link[rel=stylesheet]")] == [
        "assets/brand/fonts/fonts.css", "assets/brand/tokens.css"]
    assert soup.select_one('link[rel="icon"]')["href"] == "assets/brand/logo/favicon.svg"
    assert "data:font/woff2" not in page and "--rr-ink-950:" not in page
    assert soup.select_one("header.rrb-pagebar a.rrb-pagebar-mark")["href"] == "index.html"


def test_results_block_carries_no_fonts(h):
    block = render.results_block(load_event(h.EXAMPLE))
    assert "@font-face" not in block and "data:font" not in block and "--rr-ink-950:" not in block
