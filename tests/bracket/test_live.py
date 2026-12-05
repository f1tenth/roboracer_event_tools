"""Live results: the viewer re-reads a CSV (standing in for the Google Sheet) and updates
the page without a reload; bad rows, a wrong structure code and failed reads are handled.

The CSV comes from a local http.server thread on 127.0.0.1. The page is the real
standalone page, with a short poll interval (the `pollMs` test option) instead of the
15-second minimum.
"""

from __future__ import annotations

import json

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


# ---------------------------------------------------------------------------
# Review fixes
# ---------------------------------------------------------------------------

def _inject(page, script: str) -> None:
    html = page.read_text(encoding="utf-8").replace("<body>\n", "<body>\n<script>\n" + script + "\n</script>\n", 1)
    page.write_text(html, encoding="utf-8")


def _gf_text(soup):
    gf = soup.select_one('.rrb-mt[data-race="J"]')
    return [r.get_text("|", strip=True) for r in gf.select(".rrb-row")]


def test_refresh_seconds_has_an_upper_limit(browser, h, example_copy, csv_server):
    """5. A huge refresh_seconds would overflow the timer and poll without pause."""
    url = csv_server.url("/sheet.csv")
    h.edit_bracket(example_copy, lambda b: b.update(
        results={}, results_source={"csv_url": url, "refresh_seconds": 1e12, "frozen": False}))
    event = load_event(example_copy)
    code = structure.structure_code(event.bracket["structure"], event.bracket["seeds"])
    csv_server.csv("/sheet.csv", HEADER.format(code=code) + ROW_A)
    page = example_copy / "huge.html"
    page.write_text(render.standalone_page(event), encoding="utf-8")
    browser.dump_dom(page.as_uri(), budget=5000)
    assert csv_server.hits["/sheet.csv"] == 1


def test_a_read_that_never_answers_times_out(browser, h, example_copy, csv_server):
    """7. A request with no answer within 20 seconds is aborted and counts as a failed read."""
    page, code = _live_page(h, example_copy, csv_server.url("/sheet.csv"), poll_ms=1000)
    _inject(page, "var calls = 0;\n"
                  "window.fetch = function (url, opts) { calls++; document.documentElement.setAttribute('data-calls', calls);\n"
                  "  return new Promise(function (resolve, reject) {\n"
                  "    if (opts && opts.signal) opts.signal.addEventListener('abort', function () {\n"
                  "      document.documentElement.setAttribute('data-aborted', calls);\n"
                  "      reject(new DOMException('aborted', 'AbortError')); });\n"
                  "  }); };")
    soup = BeautifulSoup(browser.dump_dom(page.as_uri() + "?check", budget=25000), "html.parser")
    assert soup.html["data-calls"] == "2" and soup.html["data-aborted"] == "1"
    assert "did not answer within 20 seconds" in soup.select_one('[data-rrb-check="error"]').get_text()


def test_pause_and_resume_mid_session(browser, h, example_copy, csv_server):
    """13. Reads stop while the tab is hidden and start again when it is shown. The sheet is
    answered from memory here: a real request can stay open across seconds of virtual time,
    which would blur the timings."""
    url = csv_server.url("/sheet.csv")
    page, code = _live_page(h, example_copy, url, poll_ms=1000)
    csv = json.dumps(HEADER.format(code=code) + ROW_A)
    _inject(page, f"var hidden = false, times = [], csv = {csv};\n"
                  "Object.defineProperty(document, 'hidden', {get: function () { return hidden; }});\n"
                  "Object.defineProperty(document, 'visibilityState', {get: function () { return hidden ? 'hidden' : 'visible'; }});\n"
                  "window.fetch = function () { times.push(performance.now());\n"
                  "  return Promise.resolve(new Response(csv, {status: 200, headers: {'Content-Type': 'text/csv'}})); };\n"
                  "var marks = {};\n"
                  "function vis(h) { marks[h ? 'hide' : 'show'] = performance.now(); hidden = h;\n"
                  "  document.dispatchEvent(new Event('visibilitychange')); }\n"
                  "setTimeout(function () { vis(true); }, 3500);\n"
                  "setTimeout(function () { vis(false); }, 8500);\n"
                  "setTimeout(function () { document.body.setAttribute('data-times', JSON.stringify({times: times, marks: marks})); }, 11000);")
    soup = BeautifulSoup(browser.dump_dom(page.as_uri(), budget=12000), "html.parser")
    got = json.loads(soup.body["data-times"])
    times, hide, show = got["times"], got["marks"]["hide"], got["marks"]["show"]
    assert len([t for t in times if t < hide]) >= 3
    assert [t for t in times if hide <= t < show] == []
    resumed = [t for t in times if t >= show]
    assert resumed and resumed[0] < show + 100 and len(resumed) >= 2
    assert _winner(soup, "A") == "CarBonara"


def test_renamed_team_counts_live(browser, h, example_copy, csv_server):
    """1. After a rename, the sheet's old name still maps to the team; the page shows the
    new name."""
    url = csv_server.url("/sheet.csv")
    page, code = _live_page(h, example_copy, url)
    h.edit_bracket(example_copy, lambda b: b["results_source"].update(
        sheet_names={"CarBonara": "carbonara", "Fireball": "fireball", "Mountaineers 2": "mountaineers 2",
                     "UNICS": "unics"}))
    teams = h.load_json(example_copy / "teams.json")
    for t in teams["teams"]:
        if t["id"] == "fireball":
            t["name"] = "Fireball Racing"
    (example_copy / "teams.json").write_text(json.dumps(teams))
    page.write_text(render._page(load_event(example_copy), {"pollMs": 300}), encoding="utf-8")
    csv_server.csv("/sheet.csv", HEADER.format(code=code) + ROW_A)
    soup = BeautifulSoup(browser.dump_dom(page.as_uri() + "?check"), "html.parser")
    assert soup.select("[data-rrb-dropped]") == []
    a = soup.select_one('.rrb-mt[data-race="A"]')
    assert [r.get_text("|", strip=True) for r in a.select(".rrb-row")][2] == "6|Fireball Racing|2"


def test_live_and_frozen_look_the_same(browser, h, example_copy, csv_server, tmp_path):
    """2. The same rows give the same page whether read live or frozen into bracket.json:
    a grand-final heat naming a team that is not in the final is left out in both."""
    bracket = h.load_json(example_copy / "bracket.json")
    names = {t["id"]: t["name"] for t in h.load_json(example_copy / "teams.json")["teams"]}
    bracket["results"]["J"][3] = ["carbonara", "fireball", "mountaineers 1", "slip stream"]
    url = csv_server.url("/sheet.csv")
    page, code = _live_page(h, example_copy, url)
    rows = "".join(f"{rid},,{n},{','.join(names[t] for t in heat)}\n"
                   for rid, heats in bracket["results"].items() for n, heat in enumerate(heats, 1))
    csv_server.csv("/sheet.csv", HEADER.format(code=code) + rows)
    live = BeautifulSoup(browser.dump_dom(page.as_uri() + "?check"), "html.parser")
    assert [d["data-rrb-dropped"] for d in live.select("[data-rrb-dropped]")] == ["17"]

    from event_tools.bracket import sheet
    summary = sheet.freeze(example_copy)
    assert summary["heats"] == 16
    page.write_text(render.standalone_page(load_event(example_copy)), encoding="utf-8")
    frozen = BeautifulSoup(browser.dump_dom(page.as_uri() + "?check"), "html.parser")
    assert [i["data-rrb-ignored"] for i in frozen.select("[data-rrb-ignored]")] == ["J-4"]
    assert _gf_text(live) == _gf_text(frozen) == ["2|CarBonara|7", "6|Fireball|6", "1|Team 3|3", "3|Mountaineers 1|2"]
    for race in "ABCDEFGHI":
        sel = f'.rrb-mt[data-race="{race}"]'
        assert live.select_one(sel).get_text("|") == frozen.select_one(sel).get_text("|")


def test_what_freeze_stores_draws_without_clearing(browser, h, example_copy, csv_server):
    """13. Every IROS heat frozen from a sheet, then drawn: nothing ignored, nine places."""
    names = {t["id"]: t["name"] for t in h.load_json(example_copy / "teams.json")["teams"]}
    bracket = h.load_json(example_copy / "bracket.json")
    url = csv_server.url("/sheet.csv")
    page, code = _live_page(h, example_copy, url)
    rows = "".join(f"{rid},,{n},{','.join(names[t] for t in heat)}\n"
                   for rid, heats in bracket["results"].items() for n, heat in enumerate(heats, 1))
    csv_server.csv("/sheet.csv", HEADER.format(code=code) + rows)
    from event_tools.bracket import sheet
    assert sheet.freeze(example_copy)["skipped"] == []
    page.write_text(render.standalone_page(load_event(example_copy)), encoding="utf-8")
    soup = BeautifulSoup(browser.dump_dom(page.as_uri() + "?check#standings"), "html.parser")
    assert soup.select("[data-rrb-ignored]") == []
    teams = [r.select_one(".rrb-team").get_text() for r in soup.select(".rrb-standings tbody tr")]
    assert teams == h.IROS_ORDER


def test_a_later_wrong_row_holds_the_heat_live_and_frozen(browser, h, example_copy, csv_server):
    """Item 1, second round. After the correct row for race A heat 1, a later complete row
    names Tartan Racing, which is not in race A. That later row is the one that counts, so
    race A has no result and the races after it wait, live and after freeze alike; the check
    view names the row and the team, and the public sees a quiet note."""
    bracket = h.load_json(example_copy / "bracket.json")
    names = {t["id"]: t["name"] for t in h.load_json(example_copy / "teams.json")["teams"]}
    url = csv_server.url("/sheet.csv")
    page, code = _live_page(h, example_copy, url)
    rows = "".join(f"{rid},,{n},{','.join(names[t] for t in heat)}\n"
                   for rid, heats in bracket["results"].items() for n, heat in enumerate(heats, 1))
    wrong = "A,,1,CarBonara,Fireball,Mountaineers 2,Tartan Racing\n"      # row 18
    csv_server.csv("/sheet.csv", HEADER.format(code=code) + rows + wrong)

    live = BeautifulSoup(browser.dump_dom(page.as_uri() + "?check"), "html.parser")
    why = {d["data-rrb-dropped"]: d.get_text("|") for d in live.select("[data-rrb-dropped]")}
    assert '"Tartan Racing" is not in race A.' in why["18"]
    assert "Replaced by row 18." in why["2"]
    public = BeautifulSoup(browser.dump_dom(page.as_uri()), "html.parser")
    assert public.select_one(".rrb-check") is None
    assert "held back" in public.select_one("[data-rrb-held]").get_text()

    from event_tools.bracket import sheet
    summary = sheet.freeze(example_copy)          # Python cannot see that Tartan Racing is not in A
    assert summary["results"]["A"] == [["carbonara", "fireball", "mountaineers 2", "tartan racing"]]
    assert [s["row"] for s in summary["skipped"]] == [2]
    page.write_text(render.standalone_page(load_event(example_copy)), encoding="utf-8")
    frozen = BeautifulSoup(browser.dump_dom(page.as_uri() + "?check"), "html.parser")
    ignored = {i["data-rrb-ignored"]: i.get_text("|") for i in frozen.select("[data-rrb-ignored]")}
    assert '"Tartan Racing" is not in race A.' in ignored["A-1"]
    frozen_public = BeautifulSoup(browser.dump_dom(page.as_uri()), "html.parser")
    assert "held back" in frozen_public.select_one("[data-rrb-held]").get_text()

    for soup in (live, frozen):
        assert soup.select('.rrb-mt[data-race="A"] .rrb-row.rrb-win') == []
        assert soup.select_one(".rrb-champ") is None
        assert _winner(soup, "B") == "Slip Stream"
    for race in "ABCDEFGHIJ":
        sel = f'.rrb-mt[data-race="{race}"]'
        assert live.select_one(sel).get_text("|") == frozen.select_one(sel).get_text("|")
    assert public.select_one("[data-rrb-held]").get_text() == frozen_public.select_one("[data-rrb-held]").get_text()
