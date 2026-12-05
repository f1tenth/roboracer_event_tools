"""Access control: token (header only, no cookie), Host and Origin checks; the UI's own
files are public. The content origin's checks are in test_review.py."""

from __future__ import annotations

import pytest

PROTECTED_GETS = ["/api/state", "/api/check", "/api/files?dir=images"]


@pytest.mark.parametrize("path", PROTECTED_GETS)
def test_no_token_is_refused(client, path):
    r = client.get(path, token=None)
    assert r.status == 401
    assert b"IROS" not in r.body


@pytest.mark.parametrize("path", PROTECTED_GETS)
def test_wrong_token_is_refused(client, path):
    assert client.get(path, token="not-the-token").status == 403
    assert client.get(path, token="").status == 403


@pytest.mark.parametrize("path", PROTECTED_GETS)
def test_only_the_header_carries_the_token(client, path):
    assert client.get(path).status == 200
    assert client.get(path, token=None, cookie=client.token).status == 401
    sep = "&" if "?" in path else "?"
    assert client.get(f"{path}{sep}token={client.token}", token=None).status == 401


def test_post_needs_the_header(client):
    before = client.state()["settings"]["event"]["year"]
    body = {"values": {"event.year": "1999"}, "expected_mtime": client.state()["mtimes"]["event.json"]}
    r = client.post("/api/settings", body, token=None, cookie=client.token)
    assert r.status == 401
    r = client.post("/api/settings", body, token="wrong")
    assert r.status == 403
    assert client.state()["settings"]["event"]["year"] == before
    for path in ("/api/build", "/api/upload?path=images/x.png", "/api/dates/preview"):
        assert client.post(path, {"x": 1}, token=None, cookie=client.token).status == 401


@pytest.mark.parametrize("host", ["evil.example:{port}", "127.0.0.1:1", "localhost", "127.0.0.1",
                                  "0.0.0.0:{port}", "[::1]:{port}", ""])
def test_wrong_host_is_refused(client, host):
    host = host.format(port=client.port)
    assert client.get("/api/state", host=host).status == 403
    assert client.get("/", host=host).status == 403
    assert client.get("/ui/app.js", host=host).status == 403


def test_localhost_host_is_accepted(client):
    assert client.get("/api/state", host=f"localhost:{client.port}").status == 200
    assert client.get("/api/state", host=f"LOCALHOST:{client.port}").status == 200


@pytest.mark.parametrize("origin", ["http://evil.example", "http://127.0.0.1:1", "null",
                                    "https://127.0.0.1:{port}", "http://127.0.0.1.evil.example:{port}"])
def test_foreign_origin_is_refused(client, origin):
    origin = origin.format(port=client.port)
    mtime = client.state()["mtimes"]["event.json"]
    r = client.post("/api/settings", {"values": {"event.year": "1999"}, "expected_mtime": mtime},
                    headers={"Origin": origin})
    assert r.status == 403
    assert client.state()["settings"]["event"]["year"] == "2026"
    assert client.post("/api/build", headers={"Origin": origin}).status == 403


def test_own_origin_is_accepted(client):
    for origin in (f"http://127.0.0.1:{client.port}", f"http://localhost:{client.port}"):
        r = client.post("/api/dates/preview", {"race_day": "2026-09-30", "offsets": {}},
                        headers={"Origin": origin})
        assert r.status == 200


@pytest.mark.parametrize("path", ["/", "/index.html", "/ui/app.js", "/ui/app.css", "/ui/api.js",
                                  "/ui/forms.js", "/ui/sections/settings_form.js", "/ui/icon.svg"])
def test_ui_files_need_no_token(client, path):
    r = client.get(path, token=None)
    assert r.status == 200
    assert r.headers["cache-control"] == "no-store"


def test_ui_page_headers(client):
    r = client.get("/", token=None)
    assert r.headers["content-type"].startswith("text/html")
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    js = client.get("/ui/app.js", token=None)
    assert js.headers["content-type"].startswith("text/javascript")


def test_token_address_serves_the_page_and_sets_nothing(client):
    # The page reads the token from its own address (into sessionStorage) and removes it;
    # the server neither redirects nor sets a cookie.
    for address in (f"/?token={client.token}", "/?token=wrong", f"/?launch=x"):
        r = client.get(address, token=None)
        assert r.status == 200 and r.headers["content-type"].startswith("text/html")
        assert "set-cookie" not in r.headers


def test_other_methods_are_refused(client):
    for method in ("PUT", "DELETE", "PATCH"):
        assert client.request(method, "/api/state").status == 405
        assert client.request(method, "/", token=None).status == 405
    assert client.post("/", token=None).status == 405
    assert client.post("/files/images/IROS.png").status == 405


def test_protected_answers_are_not_cacheable(client):
    r = client.get("/api/state")
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["cross-origin-resource-policy"] == "same-origin"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_token_is_random_per_run(run_manager, example_copy):
    a = run_manager(example_copy)
    b = run_manager(example_copy)
    assert a.token != b.token and len(a.token) >= 32
    assert a.get("/api/state", token=b.token).status == 403


def test_server_binds_loopback_only(client):
    assert client.server.server_address[0] == "127.0.0.1"


def test_cookies_are_ignored(client):
    others = 'jupyter="{\\"a\\": 1}"; _xsrf=2|abc; broken; '
    header = f"{others}event_tools_{client.port}={client.token}; event_tools_1=x"
    assert client.get("/api/state", token=None, headers={"Cookie": header}).status == 401
    assert client.get("/api/state", headers={"Cookie": header}).status == 200
