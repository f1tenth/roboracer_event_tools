"""Fixtures for the Event Manager tests: a server on a thread and a small HTTP client.

Every test works on a temporary copy of an event folder, never on examples/ or
starter/ in place.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from event_tools.manager.server import TOKEN_HEADER, create_server

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "iros2026"
STARTER = REPO / "starter"


def copy_event(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("docs", "private", "__pycache__"))
    return dst


def tree_hashes(folder: Path, skip=()) -> dict[str, str]:
    """Relative path -> sha256 of every file under folder (except the skipped ones)."""
    out = {}
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder).as_posix()
        if p.is_file() and rel not in skip:
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


@dataclass
class Result:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self):
        return json.loads(self.body.decode("utf-8"))

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


@dataclass
class Client:
    server: object
    token: str
    port: int
    cookie: str = field(default="")

    def request(self, method: str, path: str, body: bytes | None = None, *,
                json_body=None, token: str | None | bool = True, cookie: str | None = None,
                host: str | None = None, headers: dict | None = None) -> Result:
        """One request. token=True sends the right token in the header, a string sends
        that string, None or False sends none. cookie sends that cookie value."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            conn.putheader("Host", host if host is not None else f"127.0.0.1:{self.port}")
            if token is True:
                conn.putheader(TOKEN_HEADER, self.token)
            elif isinstance(token, str):
                conn.putheader(TOKEN_HEADER, token)
            if cookie is not None:
                conn.putheader("Cookie", f"event_tools_{self.port}={cookie}")
            if json_body is not None:
                body = json.dumps(json_body).encode("utf-8")
                conn.putheader("Content-Type", "application/json")
            for k, v in (headers or {}).items():
                conn.putheader(k, v)
            if body is not None:
                conn.putheader("Content-Length", str(len(body)))
            conn.endheaders()
            if body is not None:
                conn.send(body)
            resp = conn.getresponse()
            data = resp.read()
            return Result(resp.status, {k.lower(): v for k, v in resp.getheaders()}, data)
        finally:
            conn.close()

    def get(self, path: str, **kw) -> Result:
        return self.request("GET", path, **kw)

    def post(self, path: str, json_body=None, **kw) -> Result:
        if json_body is None and "body" not in kw:
            kw["body"] = b""
        return self.request("POST", path, json_body=json_body, **kw)

    def state(self) -> dict:
        r = self.get("/api/state")
        assert r.status == 200, r.text
        return r.json()

    def save(self, values: dict, expected_mtime="current") -> Result:
        if expected_mtime == "current":
            expected_mtime = self.state()["mtimes"].get("event.json")
        return self.post("/api/settings", {"values": values, "expected_mtime": expected_mtime})


@pytest.fixture
def run_manager():
    """run_manager(event_dir, **create_server_kwargs) -> Client of a running server."""
    servers = []

    def start(event_dir, **kwargs) -> Client:
        server, token = create_server(event_dir, **kwargs)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02},
                                  daemon=True)
        thread.start()
        servers.append(server)
        return Client(server=server, token=token, port=server.port)

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")


def find_chrome() -> str | None:
    if os.environ.get("CHROME") and Path(os.environ["CHROME"]).is_file():
        return os.environ["CHROME"]
    if Path("/usr/bin/google-chrome").is_file():
        return "/usr/bin/google-chrome"
    return next((p for p in map(shutil.which, CHROME_CANDIDATES) if p), None)


@pytest.fixture
def chrome(tmp_path):
    """chrome(url) -> the DOM after the page ran (headless Chrome --dump-dom).

    Skips the test when Chrome is not installed.
    """
    binary = find_chrome()
    if binary is None:
        pytest.skip("headless Chrome is not installed (set CHROME to its path)")

    def dump(url: str, window: str = "1400,1000") -> str:
        profile = tmp_path / f"chrome-profile-{len(list(tmp_path.glob('chrome-profile-*')))}"
        cmd = [binary, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               "--hide-scrollbars", f"--user-data-dir={profile}", f"--window-size={window}",
               "--virtual-time-budget=8000", "--dump-dom", url]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        assert proc.returncode == 0, proc.stderr[-2000:]
        return proc.stdout

    return dump


@pytest.fixture
def connect():
    """connect(port, token) -> Client of a manager running in another process."""
    return lambda port, token: Client(server=None, token=token, port=port)


@pytest.fixture
def hashes():
    """hashes(folder, skip=()) -> relative path -> sha256 of every file."""
    return tree_hashes


@pytest.fixture
def example_copy(tmp_path) -> Path:
    return copy_event(EXAMPLE, tmp_path / "iros2026")


@pytest.fixture
def starter_copy(tmp_path) -> Path:
    return copy_event(STARTER, tmp_path / "starter")


@pytest.fixture
def client(run_manager, example_copy) -> Client:
    return run_manager(example_copy)
