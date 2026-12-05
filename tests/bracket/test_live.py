"""Live results: the viewer re-reads a CSV (standing in for the Google Sheet) and updates
the page without a reload; bad rows, a wrong structure code and failed reads are handled.

The CSV comes from a local http.server thread on 127.0.0.1. The page is the real
standalone page, with a short poll interval (the `pollMs` test option) instead of the
15-second minimum.
"""

from __future__ import annotations

from bs4 import BeautifulSoup

from event_tools.bracket import render, structure
from event_tools.event.load import load_event

HEADER = "Race,Shown as,Heat,1st,2nd,3rd,4th,bracket:{code}\n"
ROW_A = "A,\"Race 1, Winners round 1\",1,CarBonara,Fireball,Mountaineers 2,UNICS\n"
ROW_B_BAD = "B,\"Race 2, Winners round 1\",1,Slip Stream,Nobody,Tartan Racing,Boiler Autonomy\n"
ROW_B = "B,\"Race 2, Winners round 1\",1,Slip Stream,Mountaineers 1,Tartan Racing,Boiler Autonomy\n"


def _live_page(h, folder, url: str, poll_ms: int = 300):
    h.edit_bracket(folder, lambda b: b.update(
        results={}, results_source={"csv_url": url, "refresh_seconds": 60, "frozen": False}))
    event = load_event(folder)
    code = structure.structure_code(event.bracket["structure"], event.bracket["seeds"])
    page = folder / "live.html"
    page.write_text(render._page(event, {"pollMs": poll_ms}), encoding="utf-8")
    return page, code


def _winner(soup, race: str):
    win = soup.select_one(f'.rrb-mt[data-race="{race}"] .rrb-row.rrb-win .rrb-nm')
    return win.get_text() if win else None


def test_page_updates_without_reload(browser, h, example_copy, csv_server):
    url = csv_server.url("/sheet.csv")
    page, code = _live_page(h, example_copy, url)
    first = HEADER.format(code=code) + ROW_A + ROW_B_BAD
    second = first + ROW_B
    csv_server.csv("/sheet.csv", first, second)

    soup = BeautifulSoup(browser.dump_dom(page.as_uri() + "?check"), "html.parser")
    root = soup.select_one("#rrb-page")
    assert csv_server.hits["/sheet.csv"] >= 2
    assert int(root["data-rrb-updates"]) >= 2          # several reads, one page load
    assert _winner(soup, "A") == "CarBonara"           # from the first read
    assert _winner(soup, "B") == "Slip Stream"         # only in the second read
    assert _winner(soup, "C") is None
    dropped = soup.select("[data-rrb-dropped]")
    assert [d["data-rrb-dropped"] for d in dropped] == ["3"]
    assert '"Nobody" (2nd) is not a team of this bracket.' in dropped[0].get_text()
    assert soup.select_one('[data-rrb-live="ok"]').get_text().startswith("Live · updated ")

    # the public view: no check panel, the same results
    csv_server.hits.clear()
    soup = BeautifulSoup(browser.dump_dom(page.as_uri()), "html.parser")
    assert soup.select_one(".rrb-check") is None
    assert _winner(soup, "B") == "Slip Stream"


def test_wrong_structure_code_is_ignored(browser, h, example_copy, csv_server):
    url = csv_server.url("/sheet.csv")
    page, code = _live_page(h, example_copy, url)
    assert code != "deadbeef"
    csv_server.csv("/sheet.csv", HEADER.format(code="deadbeef") + ROW_A + ROW_B)

    soup = BeautifulSoup(browser.dump_dom(page.as_uri() + "?check"), "html.parser")
    assert csv_server.hits["/sheet.csv"] >= 1
    assert _winner(soup, "A") is None and _winner(soup, "B") is None
    error = soup.select_one('[data-rrb-check="error"]').get_text()
    assert "Code mismatch" in error and "bracket:deadbeef" in error and f"bracket:{code}" in error

    soup = BeautifulSoup(browser.dump_dom(page.as_uri()), "html.parser")
    assert soup.select_one(".rrb-check") is None
    assert soup.select_one('[data-rrb-live="failed"]').get_text() == "Could not update"
    assert "deadbeef" not in soup.select_one("#rrb-page").get_text()


def test_failed_read_keeps_last_good_results(browser, h, example_copy, csv_server):
    url = csv_server.url("/sheet.csv")
    page, code = _live_page(h, example_copy, url)
    csv_server.csv("/sheet.csv", HEADER.format(code=code) + ROW_A + ROW_B, 500)

    soup = BeautifulSoup(browser.dump_dom(page.as_uri() + "?check"), "html.parser")
    assert csv_server.hits["/sheet.csv"] >= 2
    assert _winner(soup, "A") == "CarBonara" and _winner(soup, "B") == "Slip Stream"
    assert "HTTP 500" in soup.select_one('[data-rrb-check="error"]').get_text()
    note = soup.select_one('[data-rrb-live="failed"]').get_text()
    assert note.startswith("Could not update · last update ")


def test_frozen_results_are_not_fetched(browser, h, example_copy, csv_server):
    url = csv_server.csv("/sheet.csv", "Race\n")
    h.edit_bracket(example_copy, lambda b: b["results_source"].update(csv_url=url, frozen=True))
    page = example_copy / "frozen.html"
    page.write_text(render._page(load_event(example_copy), {"pollMs": 300}), encoding="utf-8")
    soup = BeautifulSoup(browser.dump_dom(page.as_uri()), "html.parser")
    assert csv_server.hits.get("/sheet.csv", 0) == 0
    assert soup.select_one(".rrb-champ .rrb-strong").get_text() == "CarBonara"
    assert soup.select_one("[data-rrb-live]") is None


def test_poll_interval_never_below_15_seconds(browser, h, example_copy, csv_server):
    """refresh_seconds 1 is read as 15: within 10 s of virtual time the sheet is read once."""
    url = csv_server.url("/sheet.csv")
    h.edit_bracket(example_copy, lambda b: b.update(
        results={}, results_source={"csv_url": url, "refresh_seconds": 1, "frozen": False}))
    event = load_event(example_copy)
    code = structure.structure_code(event.bracket["structure"], event.bracket["seeds"])
    csv_server.csv("/sheet.csv", HEADER.format(code=code) + ROW_A)
    page = example_copy / "slow.html"
    page.write_text(render.standalone_page(event), encoding="utf-8")
    soup = BeautifulSoup(browser.dump_dom(page.as_uri(), budget=10000), "html.parser")
    assert csv_server.hits["/sheet.csv"] == 1
    assert _winner(soup, "A") == "CarBonara"


def test_no_reads_while_the_tab_is_hidden(browser, h, example_copy, csv_server):
    """The page starts hidden and becomes visible after 5 s: the first read waits for it."""
    url = csv_server.url("/sheet.csv")
    page, code = _live_page(h, example_copy, url)
    csv_server.csv("/sheet.csv", HEADER.format(code=code) + ROW_A)
    probe = (
        "<script>\n"
        "var hidden = true, firstFetch = null, realFetch = window.fetch;\n"
        "Object.defineProperty(document, 'hidden', {get: function () { return hidden; }});\n"
        "Object.defineProperty(document, 'visibilityState', {get: function () { return hidden ? 'hidden' : 'visible'; }});\n"
        "window.fetch = function () { if (firstFetch === null) firstFetch = performance.now(); return realFetch.apply(this, arguments); };\n"
        "setTimeout(function () { hidden = false; document.dispatchEvent(new Event('visibilitychange')); }, 5000);\n"
        "setTimeout(function () { document.body.setAttribute('data-first-fetch', String(firstFetch)); }, 9000);\n"
        "</script>\n")
    html = page.read_text(encoding="utf-8").replace("<body>\n", "<body>\n" + probe, 1)
    page.write_text(html, encoding="utf-8")
    soup = BeautifulSoup(browser.dump_dom(page.as_uri(), budget=10000), "html.parser")
    first = float(soup.body["data-first-fetch"])
    assert first >= 5000
    assert _winner(soup, "A") == "CarBonara"
