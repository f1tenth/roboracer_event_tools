"""Event Manager server: a local web application for editing one event folder.

`event-tools manage [folder]` calls `run`, which serves the UI on 127.0.0.1, prints the
address and opens the browser. Tests call `create_server`, which returns the server
and its token without opening a browser; run `server.serve_forever()` on a thread and
stop it with `server.shutdown()` and `server.server_close()`.

Two origins
-----------
* The manager origin, `http://127.0.0.1:<port>`, serves only the toolkit's own UI files
  and the JSON API (api.py). It serves no byte that the event controls.
* The content origin, `http://127.0.0.1:<content port>/<prefix>/`, is a second
  listening socket made by the same `create_server` (content.py). It serves the event's
  images/, maps/ and the built site docs/ and nothing else, sandboxed, behind a random
  path prefix that is not the token. `serve_forever`, `shutdown` and `server_close` of
  the manager server run and stop both.

Access control
--------------
* A random token is made for every run. It travels only in the `X-Event-Tools-Token`
  header, and every /api/ route requires it, GET included, except POST /api/session.
  No cookie is ever set, and no cookie or query string is accepted in its place.
* The page learns the token in one of two ways and keeps it in sessionStorage (one per
  tab and per port). The printed address carries it, `/?token=<token>`; the UI script
  stores it and removes it from the address bar. The browser that `run` opens gets
  `/?launch=<code>` instead: a one-time code, valid for `launch_ttl` seconds, that the
  UI exchanges for the token with POST /api/session. So the token never appears on a
  command line, where process listings would show it.
* Every request, the UI's own files included, must name this server in its Host header
  as `127.0.0.1:<port>` or `localhost:<port>` (this defeats DNS rebinding), and a POST
  whose Origin header is present must come from `http://127.0.0.1:<port>` or
  `http://localhost:<port>`. Otherwise: 403. No token: 401. Wrong token: 403.
* Served without the token are only the UI's own files: `/` (index.html), `/ui/*` (the
  files in manager/ui/), `/brand/*` (the brand layer's stylesheets, fonts and logos, from
  event_tools/brand; `/favicon.ico` and `/ui/icon.svg` are its favicon) and
  `/static/<section id>/*` (toolkit files a section declares with STATIC_DIR, see
  sections/README.md).
* Every answer has `Cache-Control: no-store`, `nosniff`, `Referrer-Policy: no-referrer`
  and `Cross-Origin-Resource-Policy: same-origin`. API answers are sandboxed and never
  render as documents (api.secure). The UI page's Content-Security-Policy allows this
  server, plus images, media and frames from the content origin, and nothing else.
* Requests time out after `request_timeout` seconds. A body larger than its route
  takes (`max_upload_bytes` for uploads and section routes, `max_json_bytes` for the
  rest) is refused before it is read.
* The server listens on 127.0.0.1 only. Request paths are confined to the event folder
  by `files.confine`; nothing in private/ is ever served as a file. At start, a private/
  owned by the current user is set to 0700 (`files.secure_private_dir`), and `run` says
  so when that changed something.
"""

from __future__ import annotations

import hmac
import secrets
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .. import brand
from ..event.load import BRACKET_FILE, EVENT_FILE, EventError, refuse_inside_toolkit
from . import files
from .api import Api, Request, Response, error_response
from .content import ContentServer
from .files import EventFiles, PathRefused
from .registry import UI_DIR, Section, claim_settings, discover

TOKEN_HEADER = "X-Event-Tools-Token"
UI_TYPES = (".html", ".css", ".js", ".svg", ".png", ".ico", ".json", ".woff2")
STATIC_TYPES = UI_TYPES + (".jpg", ".jpeg", ".gif", ".webp", ".woff", ".ttf", ".map")
BRAND_TYPES = (".css", ".woff2", ".svg", ".ico")   # of event_tools/brand: no code, no text
LAUNCH_TTL = 120.0                 # seconds a launch code is valid
MAX_JSON_BYTES = 1024 * 1024       # bodies of the routes that take JSON
DRAIN_SMALL = 64 * 1024            # an unread body up to this size is read away, so the
#                                    client sees the answer; a larger one closes the connection
BODY_ROUTES = ("/api/upload", "/api/sections/")   # routes that take max_upload_bytes


def _require_event_folder(d: Path) -> None:
    # The manager saves into the event folder: never into the toolkit (InsideToolkit).
    refuse_inside_toolkit(d, "the event folder")
    if not d.is_dir():
        raise EventError(f"{d} is not a folder")
    if not (d / EVENT_FILE).is_file() and not (d / BRACKET_FILE).is_file():
        raise EventError(f"{d} is not an event folder: it has no {EVENT_FILE}")


class ManagerServer(ThreadingHTTPServer):
    """The HTTP server of one Event Manager run, bound to 127.0.0.1, with its content
    server (self.content) on a second port."""

    daemon_threads = True
    request_queue_size = 64

    def __init__(self, event_dir, port: int = 0, *, sections: list[Section] | None = None,
                 content_port: int = 0):
        self.event_dir = Path(event_dir).resolve()
        _require_event_folder(self.event_dir)
        # A private/ that the organizer made with a file manager is open to every local
        # user; the manager makes it its owner's only (files.secure_private_dir).
        self.private_tightened = files.secure_private_dir(self.event_dir)
        self.token = secrets.token_urlsafe(32)
        if sections is None:
            self.sections = discover()
        else:
            self.sections = list(sections)
            claim_settings(self.sections)
        self.max_upload_bytes = files.MAX_UPLOAD_BYTES
        self.max_json_bytes = MAX_JSON_BYTES
        self.request_timeout = 30.0
        self.launch_ttl = LAUNCH_TTL
        self._launch_codes: dict[str, float] = {}
        self._launch_lock = threading.Lock()
        self.write_lock = threading.RLock()
        self._content_thread: threading.Thread | None = None
        super().__init__(("127.0.0.1", port), ManagerHandler)
        self.port: int = self.server_address[1]
        hosts = (f"127.0.0.1:{self.port}", f"localhost:{self.port}")
        self.allowed_hosts = frozenset(hosts)
        self.allowed_origins = frozenset(f"http://{h}" for h in hosts)
        try:
            self.content = ContentServer(self.event_dir, content_port,
                                         frame_ancestors=tuple(f"http://{h}" for h in hosts))
        except BaseException:
            super().server_close()
            raise
        c = self.content.port
        content_origins = f"http://127.0.0.1:{c} http://localhost:{c}"
        self.ui_csp = (f"default-src 'self'; img-src 'self' data: blob: {content_origins}; "
                       f"media-src 'self' {content_origins}; style-src 'self' 'unsafe-inline'; "
                       "script-src 'self'; connect-src 'self'; "
                       f"frame-src 'self' {content_origins}; object-src 'none'; base-uri 'none'; "
                       "form-action 'self'; frame-ancestors 'none'")
        self.api = Api(self)

    # -- addresses and launch codes --------------------------------------------

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def url(self) -> str:
        """The address to print: it carries the token, so it can be opened again."""
        return f"{self.base_url}/?token={self.token}"

    def content_url(self, rel: str) -> str:
        """The address of an event file (images/..., maps/..., docs/...) on the content origin."""
        return self.content.url(rel)

    def new_launch_code(self) -> str:
        """A code that POST /api/session exchanges for the token, once, within launch_ttl."""
        code = secrets.token_urlsafe(24)
        now = time.monotonic()
        with self._launch_lock:
            self._launch_codes = {c: t for c, t in self._launch_codes.items() if t > now}
            self._launch_codes[code] = now + self.launch_ttl
        return code

    def redeem_launch_code(self, code) -> bool:
        if not isinstance(code, str) or not code:
            return False
        with self._launch_lock:
            match = next((c for c in self._launch_codes
                          if hmac.compare_digest(c.encode(), code.encode("utf-8", "replace"))), None)
            expiry = self._launch_codes.pop(match, None) if match else None
        return expiry is not None and time.monotonic() <= expiry

    def launch_url(self, code: str | None = None) -> str:
        """The address to open in a browser: a one-time launch code, never the token."""
        return f"{self.base_url}/?launch={code or self.new_launch_code()}"

    def token_matches(self, value: str) -> bool:
        return hmac.compare_digest(value.encode("utf-8", "replace"), self.token.encode("ascii"))

    # -- both servers run and stop together ----------------------------------

    def serve_forever(self, poll_interval: float = 0.5) -> None:
        if self._content_thread is None:
            self._content_thread = threading.Thread(
                target=self.content.serve_forever, kwargs={"poll_interval": poll_interval},
                name="event-manager-content", daemon=True)
            self._content_thread.start()
        super().serve_forever(poll_interval)

    def _stop_content(self) -> None:
        if getattr(self, "_content_thread", None) is not None:
            self.content.shutdown()
            self._content_thread.join(timeout=10)
            self._content_thread = None

    def shutdown(self) -> None:
        super().shutdown()
        self._stop_content()

    def server_close(self) -> None:
        # Also called by the base class when binding fails, before self.content exists.
        self._stop_content()
        super().server_close()
        content = getattr(self, "content", None)
        if content is not None:
            content.server_close()


def _refuse(status: int, message: str, *, api: bool) -> Response:
    if api:
        return Response.json({"error": message}, status)
    return Response.text(message + "\n", status)


class ManagerHandler(BaseHTTPRequestHandler):
    server: ManagerServer
    server_version = "EventManager"
    sys_version = ""

    def setup(self) -> None:
        self.timeout = self.server.request_timeout
        super().setup()

    # Quiet: request lines are not logged, and timeouts are expected.
    def log_request(self, code="-", size="-") -> None:
        pass

    def log_message(self, format, *args) -> None:  # noqa: A002  (signature of the base class)
        text = format % args
        if "timed out" not in text:
            sys.stderr.write("event manager: " + text + "\n")

    def do_GET(self) -> None:
        self._handle()

    do_HEAD = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_GET

    # -- plumbing ------------------------------------------------------------

    def _handle(self) -> None:
        self._body_read = False
        try:
            resp = self._route()
        except TimeoutError:
            self.close_connection = True
            resp = Response.json({"error": "the request did not arrive in time"}, 408)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            resp = Response.text("internal error\n", 500)
        try:
            self._send(resp)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True

    def _send(self, resp: Response) -> None:
        if not self._body_read:
            self._drain()
        self.send_response(resp.status)
        headers = {
            "Content-Type": resp.content_type,
            "Content-Length": str(len(resp.body)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cross-Origin-Resource-Policy": "same-origin",
        }
        headers.update(resp.headers)
        if self.close_connection:
            headers["Connection"] = "close"
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD" and resp.status not in (204, 304):
            self.wfile.write(resp.body)

    def _content_length(self) -> int | None:
        value = self.headers.get("Content-Length")
        if value is None or not value.strip():
            return None
        try:
            return int(value)
        except ValueError:
            return -1

    def _drain(self) -> None:
        """Read away a small unread request body, so the client receives the answer; for
        anything larger (or a body that does not come) close the connection instead."""
        self._body_read = True
        n = self._content_length()
        if n is None or n <= 0:
            return
        if n > DRAIN_SMALL or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return
        try:
            self.connection.settimeout(min(2.0, self.server.request_timeout))
            while n > 0:
                chunk = self.rfile.read(min(n, 1 << 16))
                if not chunk:
                    break
                n -= len(chunk)
        except OSError:
            self.close_connection = True

    def _read_body(self, path: str) -> bytes | Response:
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            self._body_read = True
            return Response.json({"error": "send the body with a Content-Length "
                                  "(chunked bodies are not accepted)"}, 411)
        n = self._content_length()
        if n is None:
            self._body_read = True
            return b""
        if n < 0:
            self._body_read = True
            self.close_connection = True
            return Response.json({"error": "bad Content-Length"}, 400)
        takes_files = path == BODY_ROUTES[0] or path.startswith(BODY_ROUTES[1])
        limit = self.server.max_upload_bytes if takes_files else self.server.max_json_bytes
        if n > limit:
            return Response.json({"error": f"too large: the limit here is {limit} bytes "
                                  f"({limit / 1048576:.1f} MB)"}, 413)
        try:
            data = self.rfile.read(n)
        except TimeoutError:
            self._body_read = True
            self.close_connection = True
            return Response.json({"error": "the request body did not arrive in time"}, 408)
        self._body_read = True
        if len(data) != n:
            self.close_connection = True
            return Response.json({"error": "the request body is incomplete"}, 400)
        return data

    def _token_refusal(self) -> Response | None:
        header = self.headers.get(TOKEN_HEADER)
        if header is None:
            return _refuse(401, f"the access token is missing: send it in the {TOKEN_HEADER} "
                           "header (open the address printed by `event-tools manage`)", api=True)
        if not self.server.token_matches(header):
            return _refuse(403, "wrong access token: open the address printed by "
                           "`event-tools manage` again", api=True)
        return None

    # -- routing -------------------------------------------------------------

    def _route(self) -> Response:
        method = self.command
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self.server.allowed_hosts:
            return _refuse(403, "wrong Host: the Event Manager answers only to "
                           f"127.0.0.1:{self.server.port} and localhost:{self.server.port}",
                           api=False)
        split = urlsplit(self.path)
        query = {k: v[-1] for k, v in parse_qs(split.query, keep_blank_values=True).items()}
        try:
            path = unquote(split.path, errors="strict")
        except UnicodeDecodeError:
            return _refuse(400, "the address is not valid UTF-8", api=False)

        if not (path == "/api" or path.startswith("/api/")):
            if method not in ("GET", "HEAD"):
                return _refuse(405, f"{method} is not allowed here", api=False)
            return self._public(path)

        if method not in ("GET", "HEAD", "POST"):
            return _refuse(405, f"{method} is not allowed on {path}", api=True)
        if method == "POST":
            origin = self.headers.get("Origin")
            if origin is not None and origin not in self.server.allowed_origins:
                return _refuse(403, f"requests from {origin} are refused", api=True)
        if not (method == "POST" and path == "/api/session"):
            refusal = self._token_refusal()
            if refusal is not None:
                return refusal
        body = b""
        if method == "POST":
            body = self._read_body(path)
            if isinstance(body, Response):
                return body
        req = Request(method="GET" if method == "HEAD" else method, path=path, query=query,
                      headers=self.headers, body=body, event_dir=self.server.event_dir,
                      files=EventFiles(self.server.event_dir))
        return self.server.api.handle(req)

    def _public(self, path: str) -> Response:
        """The UI's own files, served without the token."""
        if path in ("/", "/index.html"):
            return self._ui_file("index.html")
        if path == "/favicon.ico":
            return self._file_in(brand.LOGO_DIR, brand.LOGOS["favicon-ico"], BRAND_TYPES)
        if path == "/ui/icon.svg":   # the manager's icon is the brand's favicon
            return self._file_in(brand.LOGO_DIR, brand.LOGOS["favicon"], BRAND_TYPES)
        if path.startswith("/brand/"):
            return self._file_in(brand.BRAND_DIR, path[len("/brand/"):], BRAND_TYPES)
        if path.startswith("/ui/"):
            return self._ui_file(path[len("/ui/"):])
        if path.startswith("/static/"):
            sid, _, rel = path[len("/static/"):].partition("/")
            section = next((s for s in self.server.sections
                            if s.id == sid and s.static_dir and not s.error), None)
            if section is None:
                return _refuse(404, "not found", api=False)
            return self._file_in(section.static_dir, rel, STATIC_TYPES)
        return _refuse(404, "not found", api=False)

    def _ui_file(self, rel: str) -> Response:
        resp = self._file_in(UI_DIR, rel, UI_TYPES)
        if resp.status == 200 and resp.content_type.startswith("text/html"):
            resp.headers["Content-Security-Policy"] = self.server.ui_csp
            resp.headers["X-Frame-Options"] = "DENY"
        return resp

    def _file_in(self, folder: Path, rel: str, types: tuple[str, ...]) -> Response:
        try:
            target = files.confine(folder, rel)
        except PathRefused as e:
            return error_response(e, as_text=True)
        if not target.is_file() or target.suffix.lower() not in types:
            return _refuse(404, "not found", api=False)
        resp = Response.file(target)
        resp.headers.pop("Content-Disposition", None)   # toolkit files, shown as they are
        return resp


def create_server(event_dir, port: int = 0, *, sections: list[Section] | None = None,
                  content_port: int = 0) -> tuple[ManagerServer, str]:
    """Make the server for event_dir (and its content server) without starting them or
    opening a browser.

    Returns (server, token). `sections` replaces the discovered sections (for tests).
    Raises EventError when event_dir is not an event folder, and event.load.InsideToolkit
    when it lies inside the toolkit.
    """
    server = ManagerServer(event_dir, port, sections=sections, content_port=content_port)
    return server, server.token


def _open_browser(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001  (the address is printed anyway)
        pass


def run(event_dir, port=0, open_browser=True) -> None:
    """Serve the Event Manager for event_dir on 127.0.0.1 (port 0 = any free port)."""
    server, _ = create_server(event_dir, port)
    print(f"Event Manager for {server.event_dir}")
    print(f"  {server.url}")
    if server.private_tightened:
        print("Made private/ readable by you only (mode 0700): other users of this computer "
              "could read it.")
    print("Open this address in a browser; it holds this session's access key. "
          "Press Ctrl+C to stop.", flush=True)
    if open_browser:
        # The browser gets a one-time launch code: command lines are visible to every
        # user of the machine, the token must not be on one.
        threading.Thread(target=_open_browser, args=(server.launch_url(),), daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nStopped the Event Manager.")
    finally:
        server.server_close()
