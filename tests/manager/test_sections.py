"""Sections are plug-ins: a module and a script dropped into the package appear, with
their routes, and no other file needs editing. The section dropped in is the example of
sections/README.md, so the contract's example is tested as written."""

from __future__ import annotations

import http.client
import re
import shutil
import stat
import subprocess
import sys
import types
from pathlib import Path

import pytest

from event_tools.event.load import ChangedOnDisk
from event_tools.manager import registry
from event_tools.manager.api import ApiError, Response
from event_tools.manager.registry import SectionError, load_section

PACKAGE = Path(registry.__file__).resolve().parents[1]      # event_tools/
README = PACKAGE / "manager" / "sections" / "README.md"

SERVE = """
import sys
sys.path.insert(0, sys.argv[1])
import event_tools
assert event_tools.__file__.startswith(sys.argv[1]), event_tools.__file__
from event_tools.manager.server import create_server
server, token = create_server(sys.argv[2])
print(server.port, token, flush=True)
server.serve_forever(poll_interval=0.05)
"""


def readme_example(first_line: str) -> str:
    """The fenced code block of the README whose first line is first_line."""
    for block in re.findall(r"^```[a-z]*\n(.*?)^```", README.read_text(), re.S | re.M):
        if block.startswith(first_line + "\n"):
            return block
    raise AssertionError(f"README.md has no example starting with {first_line!r}")


@pytest.fixture
def package_copy(tmp_path) -> Path:
    """A copy of the parts of the toolkit the manager needs, with the README's example
    section, a broken section and a helper module dropped in."""
    root = tmp_path / "pkg"
    dst = root / "event_tools"
    ignore = shutil.ignore_patterns("__pycache__")
    dst.mkdir(parents=True)
    shutil.copy2(PACKAGE / "__init__.py", dst / "__init__.py")
    shutil.copytree(PACKAGE / "event", dst / "event", ignore=ignore)
    shutil.copytree(PACKAGE / "manager", dst / "manager", ignore=ignore)
    shutil.copytree(PACKAGE / "brand", dst / "brand", ignore=ignore)   # the manager serves it
    sections = dst / "manager" / "sections"
    (sections / "notes.py").write_text(readme_example("# sections/notes.py"))
    (dst / "manager" / "ui" / "sections" / "notes.js").write_text(readme_example("// ui/sections/notes.js"))
    (sections / "broken.py").write_text('raise RuntimeError("boom")\n')
    (sections / "_helpers.py").write_text("SHARED = 1\n")
    return root


def start_copy(package_copy: Path, event_dir: Path, tmp_path: Path):
    proc = subprocess.Popen([sys.executable, "-c", SERVE, str(package_copy), str(event_dir)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=tmp_path)
    line = proc.stdout.readline()
    if not line:
        proc.kill()
        raise AssertionError("the copied manager did not start:\n" + proc.stderr.read())
    port, token = line.split()
    return proc, int(port), token


@pytest.fixture
def notes_manager(package_copy, example_copy, tmp_path, connect):
    proc, port, token = start_copy(package_copy, example_copy, tmp_path)
    yield connect(port, token)
    proc.terminate()
    proc.wait(timeout=10)


def test_dropped_in_section_appears_with_its_routes(notes_manager, example_copy):
    c = notes_manager
    sections = {s["id"]: s for s in c.state()["sections"]}
    notes = sections["notes"]
    assert notes["title"] == "Notes" and notes["order"] == 85 and notes["script"] == "notes.js"
    assert notes["error"] is None
    assert notes["routes"] == [{"method": "GET", "path": "notes"}, {"method": "POST", "path": "notes"}]
    order = [s["id"] for s in c.state()["sections"]]
    assert order.index("resources") < order.index("notes") < order.index("site")
    assert "_helpers" not in sections
    assert "boom" in sections["broken"]["error"]
    assert order[-1] == "broken"
    script = c.get("/ui/sections/notes.js", token=None)
    assert script.status == 200 and b"export async function mount" in script.body

    assert c.get("/api/sections/notes/notes").json() == {"text": "", "mtime": None}
    r = c.post("/api/sections/notes/notes", {"text": "hello", "mtime": None})
    assert r.status == 200, r.text
    first = r.json()["mtime"]
    notes_file = example_copy / "private" / "notes.txt"
    assert notes_file.read_text() == "hello"
    # a second tab that also loaded while the file was missing may not overwrite it
    other_tab = c.post("/api/sections/notes/notes", {"text": "other tab", "mtime": None})
    assert other_tab.status == 409 and notes_file.read_text() == "hello"
    assert stat.S_IMODE(notes_file.stat().st_mode) == 0o600
    assert c.get("/api/sections/notes/notes").json() == {"text": "hello", "mtime": first}

    r = c.post("/api/sections/notes/notes", {"text": "second", "mtime": first})
    assert r.status == 200
    stale = c.post("/api/sections/notes/notes", {"text": "third", "mtime": first})
    assert stale.status == 409
    assert stale.json()["file"] == "private/notes.txt"
    assert notes_file.read_text() == "second"

    assert c.post("/api/sections/notes/notes", {"text": 3}).status == 400
    assert c.post("/api/sections/notes/notes", {"text": "x"}, token=None, cookie=c.token).status == 401
    assert c.get("/api/sections/notes/notes", token=None).status == 401
    assert c.get("/files/private/notes.txt").status == 404     # no event files on this origin
    content = c.state()["content"]
    conn = http.client.HTTPConnection("127.0.0.1", content["port"], timeout=10)
    conn.request("GET", f"/{content['prefix']}/private/notes.txt",
                 headers={"Host": f"127.0.0.1:{content['port']}"})
    leaked = conn.getresponse()
    assert leaked.status in (403, 404) and b"second" not in leaked.read()
    conn.close()
    assert c.get("/api/sections/broken/anything").status == 404
    assert c.get("/api/sections/notes/missing").status == 404
    assert c.post("/api/sections/notes/notes", {"text": "x"}, headers={"Origin": "http://evil.example"}).status == 403


def test_dropped_in_section_runs_in_the_browser(notes_manager, example_copy, chrome):
    c = notes_manager
    assert c.post("/api/sections/notes/notes", {"text": "Bring spare tyres", "mtime": None}).status == 200
    dom = chrome(f"http://127.0.0.1:{c.port}/?token={c.token}#notes")
    assert 'id="notes-text"' in dom
    assert "Bring spare tyres</textarea>" in dom
    # the broken module is listed, marked, with its error
    assert re.search(r'<a href="#broken"[^>]*class="broken"[^>]*title="[^"]*boom', dom)
    broken = chrome(f"http://127.0.0.1:{c.port}/?token={c.token}#broken")
    assert "This section could not be loaded" in broken and "RuntimeError: boom" in broken


def test_the_real_package_is_unchanged(package_copy):
    ids = [s.id for s in registry.discover()]
    assert "notes" not in ids and "broken" not in ids
    assert not (PACKAGE / "manager" / "ui" / "sections" / "notes.js").exists()


# ---------------------------------------------------------------------------
# The contract, checked by load_section
# ---------------------------------------------------------------------------

def module(name="demo", **attrs) -> types.ModuleType:
    m = types.ModuleType(f"event_tools.manager.sections.{name}")
    defaults = {"TITLE": "Demo", "ORDER": 5, "SCRIPT": "settings_form.js"}
    for k, v in {**defaults, **attrs}.items():
        if v is not None:
            setattr(m, k, v)
    return m


def test_load_section_reads_the_contract():
    s = load_section(module(ID="demo", HELP="Help.", FORM=[
        ("Group", ["event.year", {"key": "home.sponsors", "folder": "images/sponsors", "item_label": "sponsor"}]),
        {"title": "Other", "help": "More.", "fields": [{"key": "dates.race_day", "date": "race"}]},
    ], ROUTES=[("GET", "a", lambda r: 1), ("POST", "b/c", lambda r: 2), ("GET", "files/*", lambda r: 3)]))
    j = s.to_json()
    assert j["id"] == "demo" and j["title"] == "Demo" and j["order"] == 5 and j["help"] == "Help."
    assert j["form"][0] == {"title": "Group", "help": "", "fields": [
        {"key": "event.year"}, {"key": "home.sponsors", "folder": "images/sponsors", "item_label": "sponsor"}]}
    assert j["form"][1]["help"] == "More."
    assert s.find_route("GET", "files/a/b.png")[1] == "a/b.png"
    assert s.find_route("GET", "files/") is None
    assert s.find_route("POST", "a") is None


def test_id_and_script_default_to_the_module_name():
    s = load_section(module("site", SCRIPT=None))
    assert s.id == "site" and s.script == "site.js"


@pytest.mark.parametrize("attrs, message", [
    ({"TITLE": None}, "TITLE"),
    ({"ORDER": None}, "ORDER"),
    ({"ORDER": "1"}, "ORDER"),
    ({"ID": "Bad Id"}, "ID"),
    ({"SCRIPT": "missing.js"}, "does not exist"),
    ({"SCRIPT": "../app.js"}, "SCRIPT"),
    ({"FORM": [("G", ["event.nope"])]}, "not a setting"),
    ({"FORM": [("G", [{"key": "event.year", "colour": "red"}])]}, "unknown field option"),
    ({"FORM": "event.year"}, "FORM"),
    ({"ROUTES": [("PUT", "x", lambda r: 1)]}, "method"),
    ({"ROUTES": [("GET", "../x", lambda r: 1)]}, "route path"),
    ({"ROUTES": [("GET", "x", "not callable")]}, "callable"),
    ({"ROUTES": [("GET", "x", lambda r: 1), ("GET", "x", lambda r: 2)]}, "twice"),
    ({"STATIC_DIR": "/nonexistent/folder"}, "STATIC_DIR"),
])
def test_contract_violations(attrs, message):
    with pytest.raises(SectionError, match=message):
        load_section(module(**attrs))


def test_duplicate_ids_are_reported(tmp_path, monkeypatch):
    pkg = tmp_path / "dupsections"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "a.py").write_text('ID = "same"\nTITLE = "A"\nORDER = 1\nSCRIPT = "x.js"\n')
    (pkg / "b.py").write_text('ID = "same"\nTITLE = "B"\nORDER = 2\nSCRIPT = "x.js"\n')
    (tmp_path / "ui" / "sections").mkdir(parents=True)
    (tmp_path / "ui" / "sections" / "x.js").write_text("export function mount() {}\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    found = registry.discover("dupsections")
    assert [s.error for s in found] == [None, "ID 'same' is already used by another section"]


# ---------------------------------------------------------------------------
# Section routes in a running server (the test hook: create_server(sections=...))
# ---------------------------------------------------------------------------

def test_section_routes_answer(run_manager, example_copy):
    calls = []

    def echo(req):
        calls.append((req.method, req.path, req.rest, dict(req.query)))
        return {"rest": req.rest, "query": req.query, "event": req.event().settings["event"]["year"]}

    def post(req):
        return {"got": req.json()}

    def raw(req):
        return Response(200, b"a,b\n", "text/csv; charset=utf-8",
                        {"Content-Disposition": 'attachment; filename="x.csv"'})

    def fails(req):
        raise ApiError(418, "teapot", hint="tea")

    def conflict(req):
        raise ChangedOnDisk(req.event_dir / "teams.json")

    def crash(req):
        raise ValueError("oops")

    def private_read(req):
        return {"text": req.files.read_text("private/x.txt")}

    sec = load_section(module(ID="demo", ROUTES=[
        ("GET", "echo/*", echo), ("POST", "post", post), ("GET", "raw", raw), ("GET", "fails", fails),
        ("POST", "conflict", conflict), ("GET", "crash", crash), ("GET", "private", private_read),
    ]))
    c = run_manager(example_copy, sections=registry.discover() + [sec])
    assert [s["id"] for s in c.state()["sections"]][-1] == "demo"
    r = c.get("/api/sections/demo/echo/a/b%20c.png?x=1&x=2")
    assert r.json() == {"rest": "a/b c.png", "query": {"x": "2"}, "event": "2026"}
    assert c.get("/api/sections/demo/echo/../../x").status == 403
    assert c.get("/api/sections/demo/echo/.git/config").status == 403
    assert c.post("/api/sections/demo/post", {"a": [1, 2]}).json() == {"got": {"a": [1, 2]}}
    assert c.post("/api/sections/demo/post", body=b"{bad").status == 400
    raw_r = c.get("/api/sections/demo/raw")
    assert raw_r.body == b"a,b\n" and "attachment" in raw_r.headers["content-disposition"]
    assert c.get("/api/sections/demo/fails").status == 418
    assert c.get("/api/sections/demo/fails").json() == {"error": "teapot", "hint": "tea"}
    r = c.post("/api/sections/demo/conflict")
    assert r.status == 409 and r.json()["file"] == "teams.json"
    r = c.get("/api/sections/demo/crash")
    assert r.status == 500 and "oops" in r.json()["error"] and "ValueError" in r.json()["detail"]
    (example_copy / "private").mkdir()
    (example_copy / "private" / "x.txt").write_text("secret")
    assert c.get("/api/sections/demo/private").status == 403
    assert c.get("/api/sections/demo/post").status == 405
    assert c.get("/api/sections/nobody/x").status == 404


def test_static_dir_is_served_without_token(run_manager, example_copy, tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "engine.js").write_text("export const ok = 1;\n")
    (static / "secret.py").write_text("x = 1\n")
    sec = load_section(module(ID="demo", STATIC_DIR=static))
    c = run_manager(example_copy, sections=[sec])
    assert c.state()["sections"][0]["static"] == "/static/demo/"
    r = c.get("/static/demo/engine.js", token=None)
    assert r.status == 200 and r.headers["content-type"].startswith("text/javascript")
    assert c.get("/static/demo/secret.py", token=None).status == 404
    assert c.get("/static/demo/../engine.js", token=None).status in (400, 403)
    assert c.get("/static/other/engine.js", token=None).status == 404
