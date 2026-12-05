"""The Bracket section through the API of a running manager: setup round trips through
bracket.json, the server's own checks, the results sheet (.xlsx, link, check, freeze),
results entered by hand, and a folder that holds only a bracket."""

from __future__ import annotations

import base64
import copy
import importlib
import io
import json
import os
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from event_tools.bracket.structure import parse_text, structure_code, to_text

BASE = "/api/sections/bracket"
SECTION = importlib.import_module("event_tools.manager.sections.bracket")


def bracket_json(folder):
    return json.loads((folder / "bracket.json").read_text())


def setup_of(b: dict) -> dict:
    return {k: copy.deepcopy(b.get(k)) for k in ("title", "format", "seeds", "scores", "structure", "order", "timing")}


def post_setup(c, setup, *, mtime="current", clear=False):
    if mtime == "current":
        mtime = c.get(f"{BASE}/state").json()["mtime"]
    return c.post(f"{BASE}/setup", {"setup": setup, "mtime": mtime, "clear_results": clear})


# ---------------------------------------------------------------------------
# State and setup
# ---------------------------------------------------------------------------

def test_state_of_the_example(client, example_copy):
    st = client.get(f"{BASE}/state").json()
    b = bracket_json(example_copy)
    assert st["exists"] and st["has_event"] and st["bracket"] == b
    assert st["mtime"] == (example_copy / "bracket.json").stat().st_mtime
    assert st["code"] == structure_code(b["structure"], b["seeds"])
    assert st["structure_errors"] == []
    assert st["title"] == "RoboRacer IROS 2026"
    assert len(st["teams"]) == 9 and st["teams"][0]["members"]


def test_format_timing_scores_title_and_order_round_trip(client, example_copy, hashes):
    before_files = hashes(example_copy)
    b = bracket_json(example_copy)
    setup = setup_of(b)
    setup.update(title="IROS finals",
                 format={"cars": 4, "uneven": "bye", "lfHeats": 3, "gfHeats": 2, "points": [5, 3, 1, 0]},
                 scores={"team 3": "18.5", "carbonara": 15, "unics": ""},
                 order=["A", "B", "C", "D", "G", "E", "H", "F", "I", "J"],
                 timing={"date": "Wednesday", "start": "9:30", "raceMin": 12, "heatMin": "8", "clock": "12",
                         "breaks": [{"after": 4, "min": 30, "label": "Lunch"}, {"after": "8", "min": "10", "label": ""}]})
    r = post_setup(client, setup)
    assert r.status == 200, r.text
    saved = bracket_json(example_copy)
    assert saved["title"] == "IROS finals"
    assert saved["format"] == {"cars": 4, "uneven": "bye", "lfHeats": 3, "gfHeats": 2, "points": [5, 3, 1, 0]}
    assert saved["scores"] == {"team 3": 18.5, "carbonara": 15}
    assert saved["order"] == ["A", "B", "C", "D", "G", "E", "H", "F", "I", "J"]
    assert saved["timing"] == {"date": "Wednesday", "start": "9:30", "raceMin": 12, "heatMin": 8, "clock": "12",
                               "breaks": [{"after": 4, "min": 30, "label": "Lunch"}, {"after": 8, "min": 10, "label": "Break"}]}
    # structure and seeds unchanged: the results and the sheet settings stay
    assert saved["results"] == b["results"] and saved["results_source"] == b["results_source"]
    assert saved["structure"] == b["structure"] and saved["seeds"] == b["seeds"]
    assert r.json()["bracket"] == saved and r.json()["mtime"] == (example_copy / "bracket.json").stat().st_mtime
    after = hashes(example_copy)
    assert {k for k in after if after[k] != before_files.get(k)} == {"bracket.json"}

    # what the page reads back is what it saved; an empty title is removed again
    st = client.get(f"{BASE}/state").json()
    assert setup_of(st["bracket"])["timing"] == saved["timing"]
    setup2 = setup_of(st["bracket"])
    setup2["title"] = "  "
    setup2["order"] = None
    assert post_setup(client, setup2).status == 200
    saved2 = bracket_json(example_copy)
    assert "title" not in saved2 and saved2["order"] is None


def test_changing_seeds_with_results_needs_confirmation(client, example_copy):
    b = bracket_json(example_copy)
    setup = setup_of(b)
    setup["seeds"] = [b["seeds"][1], b["seeds"][0]] + b["seeds"][2:]
    r = post_setup(client, setup)
    assert r.status == 428
    data = r.json()
    assert data["needs_confirm"] is True and data["results"] == 10 and data["sheet"] is False
    assert data["old_code"] == structure_code(b["structure"], b["seeds"])
    assert data["new_code"] == structure_code(b["structure"], setup["seeds"])
    assert bracket_json(example_copy) == b, "nothing is written before the confirmation"

    r = post_setup(client, setup, clear=True)
    assert r.status == 200, r.text
    saved = bracket_json(example_copy)
    assert saved["seeds"] == setup["seeds"] and saved["results"] == {}
    assert saved["results_source"]["frozen"] is False, "cleared results are no longer frozen"


def test_changing_the_structure_round_trips_and_warns_about_a_sheet(client, example_copy):
    b = bracket_json(example_copy)
    # results cleared first, a sheet link set: a structure change still asks first
    assert client.post(f"{BASE}/results", {"results": {}, "mtime": client.get(f"{BASE}/state").json()["mtime"]}).status == 200
    assert client.post(f"{BASE}/source", {"link": "https://example.org/sheet.csv", "refresh_seconds": 60,
                                          "mtime": client.get(f"{BASE}/state").json()["mtime"]}).status == 200
    races, _ = parse_text(b["structure"])
    races[0].slots.reverse()                    # A W1: #9 #6 #5 #2
    text = to_text(races) + "\n// seeds 2, 5, 6 and 9 race first\n"
    setup = dict(setup_of(b), structure=text, order=["B", "A", "C", "D", "G", "E", "H", "F", "I", "J"])
    r = post_setup(client, setup)
    assert r.status == 428 and r.json()["results"] == 0 and r.json()["sheet"] is True
    r = post_setup(client, setup, clear=True)
    assert r.status == 200, r.text
    saved = bracket_json(example_copy)
    assert saved["structure"] == text.strip(), "the text is stored as typed, comments included"
    assert saved["structure"].startswith("A W1: #9 #6 #5 #2\n")
    assert saved["order"] == setup["order"]
    assert r.json()["code"] == structure_code(text, b["seeds"])


@pytest.mark.parametrize("change, key, words", [
    ({"structure": b"A W1: #1 #2 #3 #4\nB GF: A1 A2 #10"}, "structure", "seed 10"),
    ({"structure": b"A W1: #1 #2\nB GF x2: A1 Z2"}, "structure", "race Z"),
    ({"structure": b"this is not a bracket"}, "structure", "expected \"ID SIDE: slots\""),
    ({"structure": b""}, "structure", "empty"),
    ({"order": ["A", "B"]}, "order", "running order"),
    ({"order": ["J", "A", "B", "C", "D", "E", "F", "G", "H", "I"]}, "order", "running order"),
    ({"seeds": ["team 3", "nobody"]}, "seeds[1]", "not a team"),
    ({"seeds": ["team 3"]}, "seeds", "at least two"),
    ({"format": {"cars": 9}}, "format.cars", "from 2 to 8"),
    ({"format": {"uneven": "random"}}, "format.uneven", "topup or bye"),
    ({"format": {"points": "3 2 1"}}, "format.points", "list of numbers"),
    ({"timing": {"start": "25:00"}}, "timing.start", "time such as"),
    ({"timing": {"raceMin": 0}}, "timing.raceMin", "above 0"),
    ({"timing": {"clock": "13"}}, "timing.clock", "12 or 24"),
    ({"timing": {"breaks": [{"after": 0, "min": 10}]}}, "timing.breaks[0].after", "race number"),
])
def test_invalid_setups_are_refused_by_the_server(client, example_copy, change, key, words):
    b = bracket_json(example_copy)
    setup = setup_of(b)
    for k, v in change.items():
        if isinstance(v, bytes):
            v = v.decode()
        if isinstance(v, dict) and isinstance(setup.get(k), dict):
            setup[k] = dict(setup[k], **v)
        else:
            setup[k] = v
    r = post_setup(client, setup)
    assert r.status == 422, r.text
    problems = r.json()["problems"]
    assert any(p["key"] == key and words in p["message"] for p in problems), problems
    assert bracket_json(example_copy) == b


def test_a_bracket_changed_on_disk_is_not_overwritten(client, example_copy):
    st = client.get(f"{BASE}/state").json()
    path = example_copy / "bracket.json"
    os.utime(path, (st["mtime"] + 9, st["mtime"] + 9))
    b = bracket_json(example_copy)
    for route, body in (("setup", {"setup": setup_of(b), "clear_results": False}),
                        ("results", {"results": {}}), ("source", {"link": "", "refresh_seconds": 60}),
                        ("sheet/xlsx", {}), ("freeze", {})):
        r = client.post(f"{BASE}/{route}", dict(body, mtime=st["mtime"]))
        assert r.status == 409, (route, r.text)
        assert r.json()["file"] == "bracket.json"
    assert bracket_json(example_copy) == b


def test_set_up_a_bracket_where_there_is_none(client, example_copy):
    b = bracket_json(example_copy)
    (example_copy / "bracket.json").unlink()
    st = client.get(f"{BASE}/state").json()
    assert st["exists"] is False and st["bracket"] is None and st["mtime"] is None and st["code"] is None
    for route in ("results", "source", "sheet/xlsx", "freeze"):
        assert client.post(f"{BASE}/{route}", {"mtime": None, "results": {}}).status in (404, 409), route
    r = post_setup(client, setup_of(b), mtime=None)
    assert r.status == 200, r.text
    created = bracket_json(example_copy)
    assert created["results"] == {} and created["results_source"] == {"csv_url": "", "refresh_seconds": 60, "frozen": False}
    assert created["structure"] == b["structure"] and created["seeds"] == b["seeds"]
    # a second "create" does not overwrite the file that now exists
    assert post_setup(client, setup_of(b), mtime=None).status == 409


def test_starter_has_no_bracket_and_too_few_teams(run_manager, starter_copy):
    c = run_manager(starter_copy)
    st = c.get(f"{BASE}/state").json()
    assert st["exists"] is False and st["teams"] == []
    r = post_setup(c, {"seeds": [], "structure": "", "format": {}, "timing": {}}, mtime=None)
    assert r.status == 422
    assert {p["key"] for p in r.json()["problems"]} >= {"seeds", "structure"}
    assert not (starter_copy / "bracket.json").exists()


def test_a_null_structure_with_results_keeps_them_when_it_does_not_change(client, example_copy):
    """bracket.json may store "structure": null (the bracket is then generated from the seeds).
    A save that keeps the effective structure and the seeds never asks to clear results: the
    page sends the text it generated for the stored null, and the server compares codes."""
    path = example_copy / "bracket.json"
    b = bracket_json(example_copy)
    generated = b["structure"]                      # what the engine generates for 9 teams
    b["structure"] = None
    path.write_text(json.dumps(b))
    st = client.get(f"{BASE}/state").json()
    assert st["code"] is None and st["bracket"]["results"]

    setup = dict(setup_of(b), structure=generated)
    setup["timing"] = dict(b["timing"], start="11:00")
    body = {"setup": setup, "mtime": st["mtime"], "clear_results": False, "effective_structure": generated}
    r = client.post(f"{BASE}/setup", body)
    assert r.status == 200, r.text
    saved = bracket_json(example_copy)
    assert saved["timing"]["start"] == "11:00" and saved["structure"] == generated
    assert saved["results"] == b["results"], "the results stay"

    # a real change of the effective structure still asks first
    b2 = dict(saved, structure=None)
    path.write_text(json.dumps(b2))
    st = client.get(f"{BASE}/state").json()
    races, _ = parse_text(generated)
    races[0].slots.reverse()
    changed = dict(setup, structure=to_text(races))
    r = client.post(f"{BASE}/setup", {"setup": changed, "mtime": st["mtime"], "effective_structure": generated})
    assert r.status == 428 and r.json()["results"] == 10
    # an effective structure that does not fit the stored seeds is not trusted
    r = client.post(f"{BASE}/setup", {"setup": setup, "mtime": st["mtime"], "effective_structure": "A GF: #1 #2"})
    assert r.status == 428


def test_a_create_never_overwrites_a_bracket_that_appeared(client, example_copy, monkeypatch):
    """The page saw no bracket.json; one appears between the check and the write."""
    from event_tools.manager.files import EventFiles
    b = bracket_json(example_copy)
    path = example_copy / "bracket.json"
    original = path.read_bytes()
    real = EventFiles.mtime
    monkeypatch.setattr(EventFiles, "mtime", lambda self, rel, **kw: None if rel == "bracket.json" else real(self, rel, **kw))
    r = client.post(f"{BASE}/setup", {"setup": setup_of(b), "mtime": None, "clear_results": False})
    assert r.status == 409
    assert path.read_bytes() == original


# ---------------------------------------------------------------------------
# Results entered by hand
# ---------------------------------------------------------------------------

def test_results_round_trip(client, example_copy):
    st = client.get(f"{BASE}/state").json()
    results = {"A": [["fireball", "carbonara", "mountaineers 2", "unics"]]}
    r = client.post(f"{BASE}/results", {"results": results, "mtime": st["mtime"]})
    assert r.status == 200, r.text
    assert bracket_json(example_copy)["results"] == results
    st = r.json()
    for bad in ({"Z": [["fireball", "carbonara", "mountaineers 2", "unics"]]},
                {"A": [["fireball", "carbonara", "mountaineers 2"]]},
                {"A": [["fireball", "fireball", "mountaineers 2", "unics"]]},
                {"A": [["fireball", "nobody", "mountaineers 2", "unics"]]},
                {"A": [[], []]},
                {"A": "fireball"}):
        assert client.post(f"{BASE}/results", {"results": bad, "mtime": st["mtime"]}).status == 422, bad
    # a series with some heats run, and races with nothing are left out
    i = [["team 3", "mountaineers 2", "tartan racing", "slip stream"], [], []]
    r = client.post(f"{BASE}/results", {"results": {"A": results["A"], "I": i, "B": [[]]}, "mtime": st["mtime"]})
    assert r.status == 200, r.text
    assert bracket_json(example_copy)["results"] == {"A": results["A"], "I": i}
    assert client.post(f"{BASE}/results", {"results": [], "mtime": st["mtime"]}).status == 400


# ---------------------------------------------------------------------------
# The results sheet
# ---------------------------------------------------------------------------

def test_xlsx_download(client, example_copy):
    from openpyxl import load_workbook
    st = client.get(f"{BASE}/state").json()
    r = client.post(f"{BASE}/sheet/xlsx", {"mtime": st["mtime"]})
    assert r.status == 200, r.text
    res = r.json()
    assert res["name"] == "results_sheet.xlsx"
    data = base64.b64decode(res["data"])
    assert len(data) == res["bytes"] and data[:2] == b"PK"
    ws = load_workbook(io.BytesIO(data))["Results"]
    header = [c.value for c in ws[1]]
    assert header[:4] == ["Race", "Shown as", "Heat", "1st"]
    assert header[-1] == f"bracket:{st['code']}"
    assert ws.max_row == 1 + 16                       # one row per heat
    # nothing is left in the event folder, and the answer carries the file's time now
    assert not (example_copy / "results_sheet.xlsx").exists()
    assert res["state"]["mtime"] == (example_copy / "bracket.json").stat().st_mtime
    assert res["state"]["bracket"] == bracket_json(example_copy)


def test_xlsx_needs_a_valid_stored_structure(client, example_copy):
    b = bracket_json(example_copy)
    b["structure"] = None
    (example_copy / "bracket.json").write_text(json.dumps(b))
    st = client.get(f"{BASE}/state").json()
    assert st["code"] is None and st["structure_errors"]
    r = client.post(f"{BASE}/sheet/xlsx", {"mtime": st["mtime"]})
    assert r.status == 400 and "no stored structure" in r.json()["error"]


def test_sheet_link_conversion_and_refresh(client, example_copy):
    path = example_copy / "bracket.json"
    b = bracket_json(example_copy)
    b["results_source"]["sheet_names"] = {"CarBonara": "carbonara"}   # kept by a link save
    path.write_text(json.dumps(b))
    st = client.get(f"{BASE}/state").json()
    link = "https://docs.google.com/spreadsheets/d/1AbC_dEf-123/edit#gid=5"
    r = client.post(f"{BASE}/source", {"link": f"  {link} ", "refresh_seconds": 30, "mtime": st["mtime"]})
    assert r.status == 200, r.text
    src = bracket_json(example_copy)["results_source"]
    assert src == {"csv_url": "https://docs.google.com/spreadsheets/d/1AbC_dEf-123/export?format=csv&gid=5",
                   "refresh_seconds": 30, "frozen": True, "sheet_names": {"CarBonara": "carbonara"}}
    st = r.json()
    plain = "https://example.org/results.csv"
    st = client.post(f"{BASE}/source", {"link": plain, "refresh_seconds": 60, "frozen": False, "mtime": st["mtime"]}).json()
    assert bracket_json(example_copy)["results_source"]["csv_url"] == plain
    assert bracket_json(example_copy)["results_source"]["frozen"] is False
    for body in ({"link": plain, "refresh_seconds": 14}, {"link": plain, "refresh_seconds": 3601},
                 {"link": plain, "refresh_seconds": "soon"}, {"link": "docs/sheet.csv", "refresh_seconds": 60},
                 {"link": 5, "refresh_seconds": 60}, {"link": plain, "refresh_seconds": 60, "frozen": "yes"}):
        assert client.post(f"{BASE}/source", dict(body, mtime=st["mtime"])).status == 422, body
    assert client.post(f"{BASE}/source", {"link": "", "refresh_seconds": 3600, "mtime": st["mtime"]}).status == 200
    assert bracket_json(example_copy)["results_source"]["csv_url"] == ""


# ---- a local server standing in for Google ------------------------------------

def sheet_csv(folder, *, extra_rows=()) -> str:
    """A results sheet for the example's bracket, filled with its published results."""
    b = bracket_json(folder)
    names = {t["id"]: t["name"] for t in json.loads((folder / "teams.json").read_text())["teams"]}
    code = structure_code(b["structure"], b["seeds"])
    lines = [f"Race,Shown as,Heat,1st,2nd,3rd,4th,bracket:{code}"]
    for rid, heats in b["results"].items():
        for h, heat in enumerate(heats, start=1):
            lines.append(",".join([rid, f"Race {rid}", str(h)] + [names[t] for t in heat]))
    lines += list(extra_rows)
    return "\n".join(lines) + "\n"


class Pages:
    """Answers of the stand-in server: path -> (status, bytes, delay in seconds)."""

    def __init__(self):
        self.pages: dict[str, tuple[int, bytes, float]] = {}


@pytest.fixture
def web():
    pages = Pages()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            status, body, delay = pages.pages.get(self.path, (404, b"not here", 0))
            if delay:
                time.sleep(delay)
            if status in (301, 302):
                self.send_response(status)
                self.send_header("Location", body.decode())
                self.end_headers()
                return
            self.send_response(status)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    pages.base = f"http://127.0.0.1:{server.server_port}"
    yield pages
    server.shutdown()
    server.server_close()


def test_check_route_fetches_the_sheet(client, example_copy, web, monkeypatch):
    from event_tools.bracket.sheet import bracket_teams, read_sheet
    from event_tools.bracket.structure import bracket_races
    from event_tools.event.load import load_event
    text = sheet_csv(example_copy)
    web.pages["/sheet.csv"] = (200, text.encode(), 0)
    web.pages["/slow.csv"] = (200, text.encode(), 2.0)
    web.pages["/big.csv"] = (200, b"x" * 5000, 0)
    web.pages["/moved"] = (302, b"/sheet.csv", 0)

    # only https is ever fetched by the manager itself
    r = check(client, f"{web.base}/sheet.csv")
    assert r.status == 400 and r.json()["reason"] == "scheme"
    for bad in ("ftp://example.org/x.csv", "file:///etc/passwd", "sheet.csv"):
        r = check(client, bad)
        assert r.status == 400 and r.json()["reason"] == "scheme", bad
    r = client.get(f"{BASE}/sheet/check")
    assert r.status == 400 and r.json()["reason"] == "missing"   # no address stored either

    # the local stand-in speaks http: allow it for the test, with small limits
    monkeypatch.setattr(SECTION, "ALLOW_HTTP", True)
    monkeypatch.setattr(SECTION, "CHECK_TIMEOUT", 0.5)
    monkeypatch.setattr(SECTION, "CHECK_LIMIT", 4096)
    r = check(client, f"{web.base}/sheet.csv")
    assert r.status == 200, r.text
    res = r.json()
    assert res["text"] == text and res["url"] == f"{web.base}/sheet.csv" and res["bytes"] == len(text)
    # the text is the sheet: Python's reading of it counts every published heat
    event = load_event(example_copy)
    rep = read_sheet(res["text"], bracket_races(event.bracket), bracket_teams(event), client.get(f"{BASE}/state").json()["code"])
    assert rep["counted"] == 16 and rep["skipped"] == []

    assert check(client, f"{web.base}/moved").json()["text"] == text
    started = time.monotonic()
    r = check(client, f"{web.base}/slow.csv")
    assert r.status == 504 and r.json()["reason"] == "timeout"
    assert time.monotonic() - started < 1.9
    r = check(client, f"{web.base}/big.csv")
    assert r.status == 502 and r.json()["reason"] == "too_large"
    r = check(client, f"{web.base}/missing.csv")
    assert r.status == 502 and r.json()["reason"] == "http" and r.json()["http_status"] == 404

    # without a ?url the stored address is checked
    st = client.get(f"{BASE}/state").json()
    assert client.post(f"{BASE}/source", {"link": f"{web.base}/sheet.csv", "refresh_seconds": 60, "mtime": st["mtime"]}).status == 200
    assert client.get(f"{BASE}/sheet/check").json()["text"] == text


def test_check_refuses_a_redirect_to_http(client, web, monkeypatch):
    # a https address is not available locally; check the redirect rule directly
    handler = SECTION._HttpsOnly()
    with pytest.raises(SECTION.ApiError) as e:
        handler.redirect_request(None, None, 302, "Found", {}, f"{web.base}/sheet.csv")
    assert e.value.extra["reason"] == "scheme"


def check(client, url):
    from urllib.parse import quote
    return client.get(f"{BASE}/sheet/check?url={quote(url, safe='')}")


def test_freeze_against_a_local_csv(client, example_copy, web):
    expected = bracket_json(example_copy)["results"]
    bad_row = "A,Race 1,1,CarBonara,CarBonara,Fireball,UNICS"
    web.pages["/sheet.csv"] = (200, sheet_csv(example_copy, extra_rows=[bad_row]).encode(), 0)
    st = client.get(f"{BASE}/state").json()
    st = client.post(f"{BASE}/results", {"results": {}, "mtime": st["mtime"]}).json()
    st = client.post(f"{BASE}/source", {"link": f"{web.base}/sheet.csv", "refresh_seconds": 60, "frozen": False,
                                        "mtime": st["mtime"]}).json()
    assert bracket_json(example_copy)["results"] == {}

    assert client.post(f"{BASE}/freeze", {"mtime": st["mtime"] - 1}).status == 409
    r = client.post(f"{BASE}/freeze", {"mtime": st["mtime"]})
    assert r.status == 200, r.text
    res = r.json()
    summary = res["summary"]
    assert summary["races"] == 10 and summary["heats"] == 16
    assert [s["row"] for s in summary["skipped"]] == [18]
    saved = bracket_json(example_copy)
    assert saved["results"] == {rid: expected[rid] for rid in saved["results"]} and set(saved["results"]) == set(expected)
    assert saved["results_source"]["frozen"] is True
    assert res["state"]["mtime"] == (example_copy / "bracket.json").stat().st_mtime


def test_freeze_refusals(client, example_copy, web):
    st = client.get(f"{BASE}/state").json()
    r = client.post(f"{BASE}/freeze", {"mtime": st["mtime"]})
    assert r.status == 400 and "no results_source.csv_url" in r.json()["error"]
    web.pages["/other.csv"] = (200, b"Race,Heat,1st,2nd,3rd,4th,bracket:00000000\n", 0)
    st = client.post(f"{BASE}/source", {"link": f"{web.base}/other.csv", "refresh_seconds": 60, "mtime": st["mtime"]}).json()
    before = bracket_json(example_copy)
    r = client.post(f"{BASE}/freeze", {"mtime": st["mtime"]})
    assert r.status == 409 and r.json()["reason"] == "mismatch"
    st = client.post(f"{BASE}/source", {"link": f"{web.base}/gone.csv", "refresh_seconds": 60, "mtime": st["mtime"]}).json()
    r = client.post(f"{BASE}/freeze", {"mtime": st["mtime"]})
    assert r.status == 502 and "HTTP 404" in r.json()["error"]
    assert bracket_json(example_copy)["results"] == before["results"]


# ---------------------------------------------------------------------------
# A folder that holds only a bracket
# ---------------------------------------------------------------------------

def test_a_bracket_only_folder(run_manager, example_copy, tmp_path):
    folder = tmp_path / "class-race"
    folder.mkdir()
    shutil.copy(example_copy / "teams.json", folder / "teams.json")
    b = bracket_json(example_copy)
    b["title"] = "Class race"
    (folder / "bracket.json").write_text(json.dumps(b))
    c = run_manager(folder)
    assert c.state()["sections"]
    st = c.get(f"{BASE}/state").json()
    assert st["exists"] and st["has_event"] is False and st["title"] == "Class race"
    setup = setup_of(st["bracket"])
    setup["timing"]["start"] = "13:00"
    r = post_setup(c, setup)
    assert r.status == 200, r.text
    st = r.json()
    r = c.post(f"{BASE}/results", {"results": {"A": [b["results"]["A"][0]]}, "mtime": st["mtime"]})
    assert r.status == 200, r.text
    saved = bracket_json(folder)
    assert saved["timing"]["start"] == "13:00" and saved["results"] == {"A": b["results"]["A"]}
    r = c.post(f"{BASE}/sheet/xlsx", {"mtime": r.json()["mtime"]})
    assert r.status == 200, r.text
    assert not (folder / "event.json").exists()
    assert sorted(p.name for p in folder.iterdir()) == ["bracket.json", "teams.json"]

    # without a title the stand-alone bracket has a generic name
    setup["title"] = ""
    assert post_setup(c, setup).json()["title"] == "RoboRacer bracket"
