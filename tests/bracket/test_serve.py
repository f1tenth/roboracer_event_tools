"""`event-tools bracket serve` and the message a page opened as a file shows."""

from __future__ import annotations

import http.client
import shutil
import threading

import pytest
from bs4 import BeautifulSoup

from event_tools import cli
from event_tools.bracket import render, serve, structure
from event_tools.event.load import load_event

HEADER = "Race,Shown as,Heat,1st,2nd,3rd,4th,bracket:{code}\n"
ROW_A = "A,,1,CarBonara,Fireball,Mountaineers 2,UNICS\n"
FILE_TEXT = ("Live results cannot be read by a page opened as a file. Run event-tools bracket "
             "serve and open the address it prints.")


@pytest.fixture
def class_race(tmp_path, h):
    """A race with no website: only teams.json and bracket.json."""
    folder = tmp_path / "class"
    folder.mkdir()
    for name in ("teams.json", "bracket.json"):
        shutil.copy(h.EXAMPLE / name, folder / name)
    return folder


@pytest.fixture
def served():
    """served(folder) -> (host, port) of a running bracket server; stopped afterwards."""
    servers = []

    def start(folder, **kw):
        httpd = serve.make_server(folder, port=0, **kw)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        return httpd.server_address[:2]

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def _request(addr, method="GET", path="/"):
    conn = http.client.HTTPConnection(addr[0], addr[1], timeout=10)
    conn.request(method, path)
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    return resp, body


def test_defaults_bind_this_computer_only(class_race, served):
    args = cli.build_parser().parse_args(["bracket", "serve", str(class_race)])
    assert (args.host, args.port, args.no_browser) == ("127.0.0.1", 8000, False)
    addr = served(class_race)
    assert addr[0] == "127.0.0.1"
    for path in ("/", "/bracket.html", "/?check", "/bracket.html#standings"):
        resp, body = _request(addr, path=path)
        assert resp.status == 200 and resp.getheader("Content-Type") == "text/html; charset=utf-8"
        assert b'<div id="rrb-page"' in body and resp.getheader("Cache-Control") == "no-store"
    resp, body = _request(addr, "HEAD")
    assert resp.status == 200 and body == b"" and int(resp.getheader("Content-Length")) > 1000
    assert sorted(p.name for p in class_race.iterdir()) == ["bracket.json", "teams.json"]


def test_a_change_shows_on_the_next_request(class_race, served, h):
    addr = served(class_race)
    assert b"ESE 6150 Race 3" not in _request(addr)[1]
    h.edit_bracket(class_race, lambda b: b.update(title="ESE 6150 Race 3"))
    assert b"<title>Bracket \xc2\xb7 ESE 6150 Race 3</title>" in _request(addr)[1]


def test_nothing_else_is_served(class_race, served):
    addr = served(class_race)
    for path in ("/teams.json", "/bracket.json", "/../bracket.json", "/favicon.ico", "/index.html", "//etc/passwd"):
        assert _request(addr, path=path)[0].status == 404, path
    for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
        resp, _ = _request(addr, method)
        assert resp.status == 405 and resp.getheader("Allow") == "GET, HEAD", method


def test_banner_and_a_folder_without_bracket(tmp_path, h):
    assert serve.banner("127.0.0.1", 8131)[0] == "The bracket is at http://127.0.0.1:8131/ (Ctrl+C stops the server)."
    assert not any("Anyone" in line for line in serve.banner("127.0.0.1", 8131))
    lines = serve.banner("0.0.0.0", 8131)
    assert lines[0].startswith("The bracket is at http://127.0.0.1:8131/")
    assert "Anyone on this network can view the page." in lines
    folder = tmp_path / "event"
    shutil.copytree(h.EXAMPLE, folder)
    (folder / "bracket.json").unlink()
    with pytest.raises(ValueError, match="no bracket.json"):
        serve.run(folder, port=0, open_browser=False)


def test_run_prints_the_address_and_stops(class_race, capsys):
    def ready(httpd):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    serve.run(class_race, port=0, open_browser=False, ready=ready)
    out = capsys.readouterr().out
    assert out.startswith("The bracket is at http://127.0.0.1:") and "?check" in out


def test_served_page_reads_the_sheet(browser, h, class_race, served, csv_server):
    """In Chrome: the served page reads a CSV from another local server."""
    url = csv_server.url("/sheet.csv")
    h.edit_bracket(class_race, lambda b: b.update(
        results={}, results_source={"csv_url": url, "refresh_seconds": 60, "frozen": False}))
    bracket = h.load_json(class_race / "bracket.json")
    code = structure.structure_code(bracket["structure"], bracket["seeds"])
    csv_server.csv("/sheet.csv", HEADER.format(code=code) + ROW_A)
    host, port = served(class_race)
    soup = BeautifulSoup(browser.dump_dom(f"http://{host}:{port}/?check"), "html.parser")
    assert csv_server.hits["/sheet.csv"] >= 1
    win = soup.select_one('.rrb-mt[data-race="A"] .rrb-row.rrb-win .rrb-nm')
    assert win is not None and win.get_text() == "CarBonara"
    assert soup.select_one('[data-rrb-live="ok"]') is not None
    assert soup.select_one('[data-rrb-live="file"]') is None


def test_a_page_opened_as_a_file_says_to_serve_it(browser, h, class_race, tmp_path):
    """Opened from disk, the page cannot read Google's sheet: it says so plainly, in the
    public view and in the check view, instead of blaming sharing."""
    h.edit_bracket(class_race, lambda b: b.update(results_source={
        "csv_url": "https://docs.google.com/spreadsheets/d/1AbC-dEf_g/edit?usp=sharing",
        "refresh_seconds": 60, "frozen": False}))
    page = tmp_path / "bracket.html"
    page.write_text(render.standalone_page(load_event(class_race)), encoding="utf-8")
    public = BeautifulSoup(browser.dump_dom(page.as_uri()), "html.parser")
    assert public.select_one('[data-rrb-live="file"]').get_text() == FILE_TEXT
    check = BeautifulSoup(browser.dump_dom(page.as_uri() + "?check"), "html.parser")
    error = check.select_one('[data-rrb-check="error"]').get_text()
    assert FILE_TEXT in error and "shared" not in error
