"""Event Manager server: a local web application for editing one event folder.

`event-tools manage [folder]` calls `run`, which serves the UI on 127.0.0.1, prints the
address and opens the browser. Tests call `create_server`, which returns the server
and its token without opening a browser; run `server.serve_forever()` on a thread and
stop it with `server.shutdown()` and `server.server_close()`.

Access control
--------------
* A random token is made for every run. The printed address carries it:
  `http://127.0.0.1:<port>/?token=<token>`. Opening that address sets the cookie
  `event_tools_<port>=<token>` (SameSite=Strict, Path=/) and redirects to `/`, so the
  token does not stay in the address bar or the browser history.
* Protected are `/api/*` (event data, uploads, build), `/files/*` (the event's images
  and maps) and `/site/*` (the built site). A GET or HEAD needs the token in the
  `X-Event-Tools-Token` header or in the cookie, so that <img> and <iframe> work. A
  POST, the only method that changes anything, needs the header: the cookie alone is
  not enough, and a page of another origin cannot add that header. The UI script
  copies the cookie into the header, which is why the cookie is not HttpOnly.
  No token: 401. Wrong token: 403.
* Every request, the UI's own files included, must name this server in its Host
  header as `127.0.0.1:<port>` or `localhost:<port>` (this defeats DNS rebinding),
  and a POST whose Origin header is present must come from `http://127.0.0.1:<port>`
  or `http://localhost:<port>`. Otherwise: 403.
* Served without the token are only the UI's own files: `/` (index.html), `/ui/*`
  (the files in manager/ui/) and `/static/<section id>/*` (toolkit files a section
  declares with STATIC_DIR, see sections/README.md).
* Every answer has `Cache-Control: no-store` and `Cross-Origin-Resource-Policy:
  same-origin`; the UI page has a Content-Security-Policy that allows only this
  server, so the UI makes no request to any other host.
* The server listens on 127.0.0.1 only. Request paths are confined to the event folder
  by `files.confine`; nothing in private/ is ever served as a file.
"""

from __future__ import annotations

import hmac
import secrets
import sys
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from ..event.load import load_event
from . import files
from .api import Api, Request, Response, error_response
from .files import EventFiles, PathRefused
from .registry import UI_DIR, Section, discover

TOKEN_HEADER = "X-Event-Tools-Token"
UI_TYPES = (".html", ".css", ".js", ".svg", ".png", ".ico", ".json", ".woff2")
STATIC_TYPES = UI_TYPES + (".jpg", ".jpeg", ".gif", ".webp", ".woff", ".ttf", ".map")
PROTECTED = ("/api", "/files", "/site")
DRAIN_LIMIT = 256 * 1024 * 1024   # unread request bodies up to this size are read away

UI_CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self'; "
          "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
          "frame-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
          "frame-ancestors 'none'")


class ManagerServer(ThreadingHTTPServer):
    """The HTTP server of one Event Manager run, bound to 127.0.0.1."""

    daemon_threads = True

    def __init__(self, event_dir, port: int = 0, *, sections: list[Section] | None = None):
        self.event_dir = Path(event_dir).resolve()
        load_event(self.event_dir)  # raises EventError for a folder that is not an event
        self.token = secrets.token_urlsafe(32)
        self.sections = discover() if sections is None else list(sections)
        self.max_upload_bytes = files.MAX_UPLOAD_BYTES
        self.write_lock = threading.RLock()
        super().__init__(("127.0.0.1", port), ManagerHandler)
        self.port: int = self.server_address[1]
        hosts = (f"127.0.0.1:{self.port}", f"localhost:{self.port}")
        self.allowed_hosts = frozenset(hosts)
        self.allowed_origins = frozenset(f"http://{h}" for h in hosts)
        self.api = Api(self)

    @property
    def cookie_name(self) -> str:
        return f"event_tools_{self.port}"

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def url(self) -> str:
        """The address to open: it carries the token."""
        return f"{self.base_url}/?token={self.token}"

    def token_matches(self, value: str) -> bool:
        return hmac.compare_digest(value.encode("utf-8", "replace"), self.token.encode("ascii"))


def _refuse(status: int, message: str, *, api: bool) -> Response:
    if api:
        return Response.json({"error": message}, status)
    return Response.text(message + "\n", status)


def _page(title: str, message: str, status: int) -> Response:
    import html
    body = (f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
            "<body style=\"font:1.1rem/1.5 system-ui,sans-serif;max-width:36rem;margin:3rem auto;"
            f"padding:0 1rem\"><h1>{html.escape(title)}</h1><p>{html.escape(message)}</p>")
    resp = Response.text(body, status, "text/html; charset=utf-8")
    resp.headers["Content-Security-Policy"] = UI_CSP
    return resp


class ManagerHandler(BaseHTTPRequestHandler):
    server: ManagerServer
    server_version = "EventManager"
    sys_version = ""

    # Quiet: request lines are not logged (the first one carries the token).
    def log_request(self, code="-", size="-") -> None:
        pass

    def log_message(self, format, *args) -> None:  # noqa: A002  (signature of the base class)
        sys.stderr.write("event manager: " + (format % args) + "\n")

    def do_GET(self) -> None:
        self._handle()

    do_HEAD = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_GET

    # -- plumbing ------------------------------------------------------------

    def _handle(self) -> None:
        self._body_read = False
        try:
            resp = self._route()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            resp = Response.text("internal error\n", 500)
        try:
            self._send(resp)
        except (BrokenPipeError, ConnectionResetError):
            pass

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
            n = int(value)
        except ValueError:
            return -1
        return n

    def _drain(self) -> None:
        """Read away an unread request body, so the client receives the answer."""
        n = self._content_length()
        self._body_read = True
        if n is None or n <= 0 or self.headers.get("Transfer-Encoding"):
            return
        if n > DRAIN_LIMIT:
            self.close_connection = True
            return
        while n > 0:
            chunk = self.rfile.read(min(n, 1 << 16))
            if not chunk:
                break
            n -= len(chunk)

    def _read_body(self) -> bytes | Response:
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
        limit = self.server.max_upload_bytes
        if n > limit:
            return Response.json({"error": f"too large: the limit is {limit / 1048576:.0f} MB "
                                  f"({limit} bytes)"}, 413)
        data = self.rfile.read(n)
        self._body_read = True
        if len(data) != n:
            return Response.json({"error": "the request body is incomplete"}, 400)
        return data

    def _cookie_token(self) -> str | None:
        """Our cookie's value. Parsed by hand: cookies are not per port, so other local
        applications' cookies arrive too, and one that a strict parser rejects must not
        hide ours."""
        for header in self.headers.get_all("Cookie") or ():
            for part in header.split(";"):
                name, sep, value = part.strip().partition("=")
                if sep and name == self.server.cookie_name:
                    return value.strip().strip('"')
        return None

    def _access_refusal(self, method: str, api: bool) -> Response | None:
        """None when the request may proceed, else the refusal."""
        header = self.headers.get(TOKEN_HEADER)
        if header is not None:
            if not self.server.token_matches(header):
                return _refuse(403, "wrong access token: open the address printed by "
                               "`event-tools manage` again", api=api)
        elif method in ("GET", "HEAD"):
            cookie = self._cookie_token()
            if cookie is None:
                return _refuse(401, "the access token is missing: open the address printed "
                               "by `event-tools manage`", api=api)
            if not self.server.token_matches(cookie):
                return _refuse(403, "wrong access token: open the address printed by "
                               "`event-tools manage` again", api=api)
        else:
            return _refuse(401, f"{method} requests need the {TOKEN_HEADER} header", api=api)
        if method not in ("GET", "HEAD"):
            origin = self.headers.get("Origin")
            if origin is not None and origin not in self.server.allowed_origins:
                return _refuse(403, f"requests from {origin} are refused", api=api)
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
        is_api = path.startswith("/api/")

        if not any(path == p or path.startswith(p + "/") for p in PROTECTED):
            if method not in ("GET", "HEAD"):
                return _refuse(405, f"{method} is not allowed here", api=False)
            return self._public(path, query)

        refusal = self._access_refusal(method, is_api)
        if refusal is not None:
            return refusal
        if method not in ("GET", "HEAD", "POST") or (method == "POST" and not is_api):
            return _refuse(405, f"{method} is not allowed on {path}", api=is_api)
        body = b""
        if method == "POST":
            body = self._read_body()
            if isinstance(body, Response):
                return body
        if is_api:
            req = Request(method="GET" if method == "HEAD" else method, path=path, query=query,
                          headers=self.headers, body=body, event_dir=self.server.event_dir,
                          files=EventFiles(self.server.event_dir))
            return self.server.api.handle(req)
        if path.startswith("/files/"):
            return self.server.api.event_file(path[len("/files/"):])
        if path == "/site":
            return Response.redirect("/site/", 301)
        if path.startswith("/site/"):
            return self.server.api.site_file(path[len("/site/"):])
        return _refuse(404, "not found", api=is_api)

    def _public(self, path: str, query: dict[str, str]) -> Response:
        """The UI's own files, served without the token."""
        if path in ("/", "/index.html"):
            if "token" in query:
                if self.server.token_matches(query["token"]):
                    resp = Response.redirect("/", 303)
                    resp.headers["Set-Cookie"] = (f"{self.server.cookie_name}={self.server.token}; "
                                                  "Path=/; SameSite=Strict")
                    return resp
                return _page("Wrong access key",
                             "This address holds an old or wrong access key. Open the address "
                             "that `event-tools manage` printed when it started.", 403)
            return self._ui_file("index.html")
        if path == "/favicon.ico":
            return self._ui_file("icon.svg")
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
            resp.headers["Content-Security-Policy"] = UI_CSP
            resp.headers["X-Frame-Options"] = "DENY"
        return resp

    def _file_in(self, folder: Path, rel: str, types: tuple[str, ...]) -> Response:
        try:
            target = files.confine(folder, rel)
        except PathRefused as e:
            return error_response(e, as_text=True)
        if not target.is_file() or target.suffix.lower() not in types:
            return _refuse(404, "not found", api=False)
        return Response.file(target)


def create_server(event_dir, port: int = 0, *,
                  sections: list[Section] | None = None) -> tuple[ManagerServer, str]:
    """Make the server for event_dir without starting it or opening a browser.

    Returns (server, token). `sections` replaces the discovered sections (for tests).
    Raises EventError when event_dir is not an event folder.
    """
    server = ManagerServer(event_dir, port, sections=sections)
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
    print("Open this address in a browser; it holds this session's access key. "
          "Press Ctrl+C to stop.", flush=True)
    if open_browser:
        threading.Thread(target=_open_browser, args=(server.url,), daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nStopped the Event Manager.")
    finally:
        server.server_close()
