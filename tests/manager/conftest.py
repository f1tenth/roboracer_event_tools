"""Fixtures for the Event Manager tests: a server on a thread, a small HTTP client, and
headless Chrome (a DOM dump, or a page driven through the DevTools protocol).

Every test works on a temporary copy of an event folder, never on examples/ or
starter/ in place.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import shutil
import socket
import struct
import subprocess
import threading
import time
import urllib.request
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


def _request(port: int, method: str, path: str, body: bytes | None, headers: dict) -> Result:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in headers.items():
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


@dataclass
class Client:
    server: object
    token: str
    port: int
    cookie: str = field(default="")

    def request(self, method: str, path: str, body: bytes | None = None, *,
                json_body=None, token: str | None | bool = True, cookie: str | None = None,
                host: str | None = None, headers: dict | None = None) -> Result:
        """One request to the manager. token=True sends the right token in the header, a
        string sends that string, None or False sends none. cookie sends that cookie."""
        hdrs = {"Host": host if host is not None else f"127.0.0.1:{self.port}"}
        if token is True:
            hdrs[TOKEN_HEADER] = self.token
        elif isinstance(token, str):
            hdrs[TOKEN_HEADER] = token
        if cookie is not None:
            hdrs["Cookie"] = f"event_tools_{self.port}={cookie}"
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        hdrs.update(headers or {})
        return _request(self.port, method, path, body, hdrs)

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

    def owner(self, keys) -> str:
        """The section that owns all these settings keys ("event" when none does)."""
        for s in self.state()["sections"]:
            if set(keys) <= set(s.get("settings") or ()):
                return s["id"]
        return "event"

    def save(self, values: dict, expected_mtime="current", section: str | None = None) -> Result:
        """POST /api/settings for these values, naming the section that owns them."""
        if expected_mtime == "current":
            expected_mtime = self.state()["mtimes"].get("event.json")
        return self.post("/api/settings", {"section": section or self.owner(values),
                                           "values": values, "expected_mtime": expected_mtime})

    # -- the content origin --------------------------------------------------

    @property
    def content_port(self) -> int:
        return self.server.content.port

    @property
    def content_prefix(self) -> str:
        return self.server.content.prefix

    def content(self, rel: str, *, method: str = "GET", prefix: str | None = None,
                host: str | None = None, headers: dict | None = None,
                body: bytes | None = None) -> Result:
        """A request to the content origin for `/<prefix>/<rel>` (rel is sent as written)."""
        p = self.content_prefix if prefix is None else prefix
        hdrs = {"Host": host if host is not None else f"127.0.0.1:{self.content_port}"}
        hdrs.update(headers or {})
        return _request(self.content_port, method, f"/{p}/{rel}" if p else f"/{rel}", body, hdrs)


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


CHROME_FLAGS = ["--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                "--hide-scrollbars"]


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
        cmd = [binary, *CHROME_FLAGS, f"--user-data-dir={profile}", f"--window-size={window}",
               "--virtual-time-budget=8000", "--dump-dom", url]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        assert proc.returncode == 0, proc.stderr[-2000:]
        return proc.stdout

    return dump


# -- a page driven through the Chrome DevTools protocol (no extra packages) ---------

class _WebSocket:
    def __init__(self, url: str):
        host_port, path = url[len("ws://"):].split("/", 1)
        host, port = host_port.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET /{path} HTTP/1.1\r\nHost: {host_port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                           "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += self.sock.recv(1)
        assert b" 101 " in head.split(b"\r\n")[0], head
        self.buf = b""

    def send(self, text: str) -> None:
        data = text.encode()
        header = bytearray([0x81])
        n = len(data)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        mask = os.urandom(4)
        self.sock.sendall(bytes(header) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(1 << 20)
            if not chunk:
                raise EOFError
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self) -> str:
        message = b""
        while True:
            b1, b2 = self._read(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            if b2 & 0x80:
                self._read(4)
            payload = self._read(n)
            if b1 & 0x0F == 8:
                raise EOFError
            if b1 & 0x0F in (9, 10):
                continue
            message += payload
            if b1 & 0x80:
                return message.decode()


class Page:
    """One Chrome tab: goto(url), eval(js) -> value, wait(js condition)."""

    def __init__(self, ws: _WebSocket):
        self.ws, self.n = ws, 0
        self.call("Page.enable")
        self.call("Runtime.enable")

    def call(self, method: str, **params):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def eval(self, expr: str):
        r = self.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(json.dumps(r["exceptionDetails"])[:1500])
        return r["result"].get("value")

    def wait(self, expr: str, timeout: float = 15) -> None:
        end = time.time() + timeout
        while time.time() < end:
            if self.eval(f"!!({expr})"):
                return
            time.sleep(0.05)
        raise TimeoutError(expr)

    def goto(self, url: str) -> None:
        self.call("Page.navigate", url=url)


@pytest.fixture
def browser(tmp_path):
    """A headless Chrome tab driven through the DevTools protocol. Skips without Chrome."""
    binary = find_chrome()
    if binary is None:
        pytest.skip("headless Chrome is not installed (set CHROME to its path)")
    profile = tmp_path / "chrome-devtools-profile"
    proc = subprocess.Popen([binary, *CHROME_FLAGS, f"--user-data-dir={profile}",
                             "--remote-debugging-port=0", "--window-size=1400,1000", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        port_file = profile / "DevToolsActivePort"
        deadline = time.time() + 30
        while not (port_file.is_file() and port_file.read_text().strip()) and time.time() < deadline:
            time.sleep(0.05)
        port = int(port_file.read_text().split()[0])
        page = None
        while page is None and time.time() < deadline:
            try:
                targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list"))
                page = next(t for t in targets if t["type"] == "page")
            except Exception:  # noqa: BLE001  (Chrome is still starting)
                time.sleep(0.05)
        yield Page(_WebSocket(page["webSocketDebuggerUrl"]))
    finally:
        proc.terminate()
        proc.wait(timeout=20)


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
