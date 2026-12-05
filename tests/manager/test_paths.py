"""Path confinement: no route reads or writes outside the event folder, private/ is
never served, and uploads stay inside images/, maps/ and private/. Event files are served
only by the content origin (client.content); the manager origin serves none."""

from __future__ import annotations

import os
import stat

import pytest

from event_tools.manager import files

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

TRAVERSALS = [
    "../event.json",
    "images/../../event.json",
    "images/../event.json",
    "%2e%2e/event.json",
    "images/%2e%2e/%2e%2e/event.json",
    "images%2f..%2f..%2fevent.json",
    "..%2fevent.json",
    "images/..%5c..%5cevent.json",
    "images\\..\\..\\event.json",
    "/etc/passwd",
    "%2fetc%2fpasswd",
    "C:/Windows/win.ini",
    "images/%00.png",
    "images/.hidden.png",
]


@pytest.fixture
def outside(tmp_path):
    """A folder outside the event folder holding a secret file."""
    d = tmp_path / "outside"
    d.mkdir()
    (d / "secret.txt").write_text("outside secret")
    (d / "secret.png").write_bytes(PNG)
    return d


@pytest.fixture
def private(example_copy):
    d = example_copy / "private"
    d.mkdir()
    (d / "certification.json").write_text('{"emails": "leader@example.org"}')
    (d / "responses.csv").write_text("name,email\nA,a@example.org\n")
    return d


def assert_not_leaked(r, example_copy):
    """Checked before the status, so that a traversal that worked fails here."""
    assert (example_copy / "event.json").read_bytes() not in r.body
    assert b"root:" not in r.body and b"[fonts]" not in r.body


@pytest.mark.parametrize("path", TRAVERSALS)
def test_traversal_on_event_files(client, example_copy, path):
    r = client.content(path)
    assert_not_leaked(r, example_copy)
    assert r.status in (400, 403, 404), (path, r.status)


@pytest.mark.parametrize("path", TRAVERSALS)
def test_traversal_on_site(client, example_copy, path):
    (example_copy / "docs" / "images").mkdir(parents=True)
    (example_copy / "docs" / "index.html").write_text("<p>site</p>")
    r = client.content(f"docs/{path}")
    assert_not_leaked(r, example_copy)
    assert r.status in (400, 403, 404), (path, r.status)


@pytest.mark.parametrize("path", TRAVERSALS)
def test_traversal_on_file_listing(client, path):
    r = client.get(f"/api/files?dir={path}")
    assert r.status in (400, 403), (path, r.status)


@pytest.mark.parametrize("path", TRAVERSALS + ["images/x/../../../event.png", "/tmp/x.png"])
def test_traversal_on_upload(client, example_copy, tmp_path, path):
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    r = client.post(f"/api/upload?path={path}", body=PNG)
    assert r.status in (400, 403, 415), (path, r.status)
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before


@pytest.mark.parametrize("path", ["../server.py", "%2e%2e/server.py", "sections/../../api.py",
                                  "..%2fapi.py", "/etc/passwd"])
def test_traversal_on_ui_files(client, path):
    r = client.get(f"/ui/{path}", token=None)
    assert r.status in (400, 403, 404)
    assert b"def " not in r.body and b"root:" not in r.body


def test_symlink_outside_is_refused(client, example_copy, outside):
    os.symlink(outside, example_copy / "images" / "outside")
    os.symlink(outside / "secret.png", example_copy / "images" / "linked.png")
    os.symlink(outside, example_copy / "maps" / "outside")
    for rel in ("images/outside/secret.txt", "images/linked.png", "maps/outside/secret.png"):
        r = client.content(rel)
        assert b"outside secret" not in r.body and PNG not in r.body
        assert r.status == 403, rel
    r = client.get("/api/files?dir=images/outside")
    assert r.status == 403 and b"outside secret" not in r.body
    names = [f["name"] for f in client.get("/api/files?dir=images").json()["files"]]
    assert "outside" not in names and "linked.png" not in names
    r = client.post("/api/upload?path=images/outside/new.png", body=PNG)
    assert r.status == 403
    assert not (outside / "new.png").exists()


def test_symlinked_folder_outside_is_refused(client, example_copy, outside):
    (example_copy / "maps").rename(example_copy / "maps.real")
    os.symlink(outside, example_copy / "maps")
    assert client.content("maps/secret.png").status == 403
    assert client.post("/api/upload?path=maps/x.png", body=PNG).status == 403
    assert not (outside / "x.png").exists()


def test_symlinked_docs_outside_is_refused(client, example_copy, outside):
    os.symlink(outside, example_copy / "docs")
    r = client.content("docs/secret.txt")
    assert r.status == 403 and b"outside secret" not in r.body


def test_private_is_never_served(client, example_copy, private):
    (example_copy / "docs").mkdir()
    (example_copy / "docs" / "index.html").write_text("<p>site</p>")
    os.symlink(private, example_copy / "images" / "priv")
    os.symlink(private / "responses.csv", example_copy / "docs" / "responses.csv")
    os.symlink(private, example_copy / "docs" / "priv")
    for rel in ("private/responses.csv", "Private/responses.csv", "images/priv/responses.csv",
                "images/../private/responses.csv", "docs/../private/responses.csv",
                "docs/responses.csv", "docs/priv/certification.json",
                "docs/%2e%2e/private/certification.json"):
        r = client.content(rel)
        assert b"example.org" not in r.body, rel
        assert r.status in (400, 403, 404), (rel, r.status)
    for path in ("/api/files?dir=private", "/api/files?dir=Private", "/api/files?dir=images/priv",
                 "/files/private/responses.csv"):
        r = client.get(path)
        assert b"example.org" not in r.body, path
        assert r.status in (400, 403, 404), (path, r.status)


def test_upload_lands_where_expected(client, example_copy):
    r = client.post("/api/upload?path=images/sponsors/new%20logo.png", body=PNG)
    assert r.status == 201, r.text
    assert r.json() == {"path": "images/sponsors/new logo.png", "size": len(PNG),
                        "mtime": (example_copy / "images/sponsors/new logo.png").stat().st_mtime}
    assert (example_copy / "images" / "sponsors" / "new logo.png").read_bytes() == PNG
    assert client.content("images/sponsors/new%20logo.png").body == PNG
    assert not list((example_copy / "images" / "sponsors").glob(".*.tmp"))


def test_upload_creates_folders_and_takes_each_folders_types(client, example_copy):
    assert client.post("/api/upload?path=images/gallery/new/a.JPG", body=b"jpeg").status == 201
    assert (example_copy / "images/gallery/new/a.JPG").read_bytes() == b"jpeg"
    assert client.post("/api/upload?path=maps/track.yaml", body=b"image: track.pgm\n").status == 201
    r = client.post("/api/upload?path=private/Registration%20Form%20(Responses).csv", body=b"a,b\n")
    assert r.status == 201
    target = example_copy / "private" / "Registration Form (Responses).csv"
    assert target.read_bytes() == b"a,b\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_upload_does_not_overwrite_unless_asked(client, example_copy):
    target = example_copy / "images" / "IROS.png"
    original = target.read_bytes()
    r = client.post("/api/upload?path=images/IROS.png", body=PNG)
    assert r.status == 409 and r.json()["path"] == "images/IROS.png"
    assert target.read_bytes() == original
    assert client.post("/api/upload?path=images/IROS.png&overwrite=1", body=PNG).status == 201
    assert target.read_bytes() == PNG


@pytest.mark.parametrize("path, status", [
    ("event.json", 403),
    ("pages/new.md", 403),
    ("docs/index.png", 403),
    ("tracks/x.png", 403),
    ("teams.json", 403),
    ("images", 403),
    ("images/x.exe", 415),
    ("images/x.html", 415),
    ("images/x", 415),
    ("maps/x.exe", 415),
    ("private/x.png", 415),
    ("private/x.py", 415),
    ("images/a:b.png", 400),
    ("images/x.png.", 400),
])
def test_upload_outside_allowed_folders_or_types(client, example_copy, path, status):
    before = sorted(p.relative_to(example_copy) for p in example_copy.rglob("*"))
    r = client.post(f"/api/upload?path={path}", body=PNG)
    assert r.status == status, (path, r.status, r.text)
    assert sorted(p.relative_to(example_copy) for p in example_copy.rglob("*")) == before


def test_upload_size_limit(client, example_copy):
    client.server.max_upload_bytes = 1000
    r = client.post("/api/upload?path=images/big.png", body=b"x" * 1001)
    assert r.status == 413
    assert "limit" in r.json()["error"]
    assert not (example_copy / "images" / "big.png").exists()
    assert client.post("/api/upload?path=images/ok.png", body=b"x" * 1000).status == 201
    assert client.state()["uploads"]["max_bytes"] == 1000


def test_upload_needs_a_body_and_a_path(client):
    assert client.post("/api/upload?path=images/empty.png", body=b"").status == 400
    assert client.post("/api/upload", body=PNG).status == 400
    r = client.request("POST", "/api/upload?path=images/chunked.png", body=None,
                       headers={"Transfer-Encoding": "chunked"})
    assert r.status == 411


def test_upload_into_symlink_to_private_is_refused(client, example_copy, private):
    os.symlink(private, example_copy / "images" / "priv")
    r = client.post("/api/upload?path=images/priv/x.png", body=PNG)
    assert r.status == 403
    assert not (private / "x.png").exists()


# The confinement helpers themselves, for the sections that use them.

def test_event_files_helper(example_copy, outside, private):
    ef = files.EventFiles(example_copy)
    assert ef.read_json("teams.json")["teams"]
    with pytest.raises(files.PathRefused):
        ef.read_text("private/responses.csv")
    assert "a@example.org" in ef.read_text("private/responses.csv", private=True)
    with pytest.raises(files.PathRefused):
        ef.read_text("../outside/secret.txt")
    os.symlink(outside, example_copy / "tracks" / "out")
    with pytest.raises(files.PathRefused):
        ef.read_text("tracks/out/secret.txt")
    mtime = ef.write_json("private/state.json", {"a": 1}, private=True)
    assert stat.S_IMODE((private / "state.json").stat().st_mode) == 0o600
    from event_tools.event.load import ChangedOnDisk
    os.utime(private / "state.json", (mtime + 3, mtime + 3))
    with pytest.raises(ChangedOnDisk):
        ef.write_json("private/state.json", {"a": 2}, private=True, expected_mtime=mtime)
    assert ef.read_json("private/state.json", private=True) == {"a": 1}
    assert [e["name"] for e in ef.list("private", private=True)] == ["certification.json", "responses.csv", "state.json"]
    with pytest.raises(files.PathRefused):
        ef.list("private")
