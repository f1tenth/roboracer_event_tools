"""Shared helpers for the bracket tests: headless Chrome, a local CSV server, event copies.

The JavaScript (engine and viewer) is tested in headless Chrome, since Node is not
installed: a page is written to a temporary folder, Chrome dumps its DOM after a budget of
virtual time, and the tests read what the page wrote. Chrome runs with every host name
except 127.0.0.1 unresolvable, so no test reaches the internet (the standalone page links
Google Fonts; that request simply fails and the system fonts are used).
"""

from __future__ import annotations

import html
import http.server
import json
import re
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "iros2026"
STATIC = REPO / "event_tools" / "bracket" / "static"
HERE = Path(__file__).resolve().parent

IROS_ORDER = ["CarBonara", "Fireball", "Mountaineers 1", "Team 3", "Mountaineers 2",
              "Tartan Racing", "Slip Stream", "UNICS", "Boiler Autonomy"]


def _find_chrome() -> str | None:
    if os.access("/usr/bin/google-chrome", os.X_OK):
        return "/usr/bin/google-chrome"
    return shutil.which("google-chrome") or shutil.which("google-chrome-stable")


CHROME = _find_chrome()
NO_CHROME = ("headless Chrome (/usr/bin/google-chrome) is not installed; the JavaScript "
             "tests need it")


def chrome(args: list[str], timeout: int = 120) -> str:
    """Run headless Chrome with a throw-away profile; returns its standard output."""
    with tempfile.TemporaryDirectory(prefix="rrb-chrome-") as profile:
        cmd = [CHROME, "--headless=new", "--disable-gpu", "--no-first-run",
               "--no-default-browser-check", "--disable-extensions", "--disable-sync",
               "--disable-background-networking", "--disable-component-update",
               "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
               f"--user-data-dir={profile}"] + args
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return run.stdout


def dump_dom(url: str, budget: int = 10000) -> str:
    """The page's DOM after `budget` milliseconds of virtual time."""
    out = chrome([f"--virtual-time-budget={budget}", "--dump-dom", url])
    assert "<html" in out.lower(), f"Chrome printed no page for {url}"
    return out


def script_tag(path: Path) -> str:
    return f'<script src="{path.as_uri()}"></script>'


def json_for_script(value) -> str:
    return json.dumps(value).replace("<", "\\u003c")


class CsvServer:
    """A local HTTP server on 127.0.0.1 standing in for the published sheet.

    `routes` maps a path to a list of answers: the n-th request of a path gets the n-th
    answer, and the last one is repeated after that. An answer is a body, an HTTP error
    status (an int), ("redirect", address) for a 302, or ("unsized", body) for a body sent
    without a Content-Length. Every request is counted in `hits`.
    """

    def __init__(self):
        self.routes: dict[str, list[tuple[str, str | int]]] = {}
        self.hits: dict[str, int] = {}
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 (http.server's name)
                path = self.path.split("?")[0]
                bodies = server.routes.get(path)
                n = server.hits.get(path, 0)
                server.hits[path] = n + 1
                if not bodies:
                    self.send_response(404)
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    return
                ctype, body = bodies[min(n, len(bodies) - 1)]
                if isinstance(body, int):
                    self.send_response(body)
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if isinstance(body, tuple) and body[0] == "redirect":
                    self.send_response(302)
                    self.send_header("Location", body[1])
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                sized = not (isinstance(body, tuple) and body[0] == "unsized")
                data = (body if sized else body[1]).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                if sized:
                    self.send_header("Content-Length", str(len(data)))
                else:
                    self.close_connection = True
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def csv(self, path: str, *bodies) -> str:
        self.routes[path] = [("text/csv; charset=utf-8", b) for b in bodies]
        return self.url(path)

    def html(self, path: str, body: str) -> str:
        self.routes[path] = [("text/html; charset=utf-8", body)]
        return self.url(path)

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}{path}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def csv_server():
    with CsvServer() as s:
        yield s


@pytest.fixture
def example_copy(tmp_path) -> Path:
    """A copy of the IROS example (the toolkit's own folder is never written to)."""
    dst = tmp_path / "iros2026"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("docs", "private", "__pycache__"))
    return dst


def edit_bracket(folder: Path, change) -> dict:
    path = folder / "bracket.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def browser():
    """chrome() and dump_dom(); skips the test when Chrome is missing."""
    if CHROME is None:
        pytest.skip(NO_CHROME)
    return SimpleNamespace(chrome=chrome, dump_dom=dump_dom)


@pytest.fixture(scope="session")
def h():
    """Paths, expected values and small helpers shared by the bracket tests."""
    return SimpleNamespace(REPO=REPO, EXAMPLE=EXAMPLE, STATIC=STATIC, HERE=HERE,
                           IROS_ORDER=IROS_ORDER, script_tag=script_tag,
                           json_for_script=json_for_script, edit_bracket=edit_bracket,
                           load_json=load_json)


@pytest.fixture(scope="session")
def engine_run(browser, h, tmp_path_factory):
    """Run engine_tests.js once; returns {cases, structures, csvUrls, awkward}."""
    folder = tmp_path_factory.mktemp("engine")
    fixtures = {
        "bracket": h.load_json(h.EXAMPLE / "bracket.json"),
        "teams": h.load_json(h.EXAMPLE / "teams.json")["teams"],
        "expected": h.IROS_ORDER,
        "awkward": h.load_json(h.HERE / "awkward_structures.json"),
    }
    page = folder / "engine_test.html"
    page.write_text(
        "<!DOCTYPE html>\n<html><head><meta charset='utf-8'><title>engine tests</title></head><body>\n"
        '<pre id="results">not run</pre>\n'
        + h.script_tag(h.STATIC / "engine.js") + "\n"
        + h.script_tag(h.STATIC / "view.js") + "\n"
        + f"<script>window.FIXTURES = {h.json_for_script(fixtures)};</script>\n"
        + h.script_tag(h.HERE / "engine_tests.js") + "\n</body></html>\n",
        encoding="utf-8")
    dom = browser.dump_dom(page.as_uri())
    m = re.search(r'<pre id="results">(.*?)</pre>', dom, re.S)
    assert m and m.group(1) != "not run", "the engine test page did not finish:\n" + dom[:2000]
    return json.loads(html.unescape(m.group(1)))
