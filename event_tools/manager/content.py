"""The content origin: the event's images/, maps/ and built site (docs/), served on a
listening socket of its own, so that nothing the event controls ever runs on the
manager's origin.

Addresses are `http://127.0.0.1:<content port>/<prefix>/<path>`, where `<path>` starts
with `images/`, `maps/` or `docs/`, and `<prefix>` is random, made per run, and
different from the API token; a wrong prefix answers 404. The content origin has no
API, answers only GET and HEAD, and checks Host like the manager does. The server picks
every content type from the file's extension (an unknown one, or HTML in images/ or
maps/, is offered as a download) and sends `nosniff`, `no-referrer`, and a
Content-Security-Policy:

* the built site: `sandbox allow-scripts ...` without `allow-same-origin`, so a page
  (also when opened in a tab of its own) runs in an opaque origin, and only the
  manager's own pages may frame it. Its files may be read from that opaque origin
  (`Access-Control-Allow-Origin: *`, needed for its fonts): they are the public site;
* images and maps: `sandbox; default-src 'none'`, so an SVG with a script is inert.

The token of the manager's API is never available here: it lives in the manager page's
memory and travels only in a header to the manager's own port.
"""

from __future__ import annotations

import os
import secrets
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from . import files
from .api import CONTENT_TYPES, Response
from .files import PathRefused

FOLDERS = ("images", "maps", "docs")
# Extensions served for display from images/ and maps/; anything else is a download.
MEDIA = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".ico", ".mp4", ".webm",
         ".pgm", ".yaml", ".yml", ".json", ".csv", ".txt")
FILE_CSP = ("sandbox; default-src 'none'; img-src 'self'; media-src 'self'; "
            "style-src 'unsafe-inline'; frame-ancestors 'none'")
SITE_SANDBOX = ("sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-forms "
                "allow-downloads")


class ContentServer(ThreadingHTTPServer):
    """The content origin of one Event Manager run, bound to 127.0.0.1."""

    daemon_threads = True
    request_queue_size = 64        # a page asks for many thumbnails at once

    def __init__(self, event_dir, port: int = 0, *, frame_ancestors: tuple[str, ...] = ()):
        self.event_dir = Path(event_dir).resolve()
        self.prefix = secrets.token_urlsafe(24)
        self.request_timeout = 30.0
        super().__init__(("127.0.0.1", port), ContentHandler)
        self.port: int = self.server_address[1]
        self.allowed_hosts = frozenset({f"127.0.0.1:{self.port}", f"localhost:{self.port}"})
        ancestors = " ".join(frame_ancestors) or "'none'"
        self.site_csp = f"{SITE_SANDBOX}; object-src 'none'; frame-ancestors {ancestors}"

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/{self.prefix}/"

    def url(self, rel: str) -> str:
        """The address of an event file (images/..., maps/..., docs/...)."""
        return self.base_url + quote(rel.lstrip("/"))


class ContentHandler(BaseHTTPRequestHandler):
    server: ContentServer
    server_version = "EventManagerContent"
    sys_version = ""

    def setup(self) -> None:
        self.timeout = self.server.request_timeout
        super().setup()

    def log_request(self, code="-", size="-") -> None:
        pass

    def log_message(self, format, *args) -> None:  # noqa: A002
        text = format % args
        if "timed out" not in text:
            sys.stderr.write("event manager (content): " + text + "\n")

    def do_GET(self) -> None:
        self._handle()

    do_HEAD = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_GET

    def _handle(self) -> None:
        try:
            resp = self._route()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            resp = Response.text("internal error\n", 500)
        if self.command not in ("GET", "HEAD"):
            self.close_connection = True       # a body, if any, is never read
        headers = {
            "Content-Type": resp.content_type,
            "Content-Length": str(len(resp.body)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            # The manager page (another port: another site, for Chrome, on an IP address)
            # and the sandboxed site (an opaque origin) both embed these files; the random
            # prefix is what keeps other pages out.
            "Cross-Origin-Resource-Policy": "cross-origin",
        }
        headers.update(resp.headers)
        try:
            self.send_response(resp.status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(resp.body)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def _route(self) -> Response:
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self.server.allowed_hosts:
            return Response.text("wrong Host\n", 403)
        if self.command not in ("GET", "HEAD"):
            return Response.text("only GET and HEAD\n", 405)
        try:
            path = unquote(urlsplit(self.path).path, errors="strict")
        except UnicodeDecodeError:
            return Response.text("the address is not valid UTF-8\n", 400)
        head = f"/{self.server.prefix}/"
        if not path.startswith(head):
            return Response.text("not found\n", 404)
        rel = path[len(head):]
        if rel == "docs":
            return Response.redirect(head + "docs/", 301)
        try:
            clean = files.clean_relative(rel)
            top = clean.split("/")[0] if clean else ""
            if top not in FOLDERS or clean == top and top != "docs":
                return Response.text("not found\n", 404)
            event = self.server.event_dir
            folder = Path(os.path.realpath(event / top))
            target = files.confine(event, clean)
            if not files.is_inside(target, folder):
                raise PathRefused(f"{clean!r} leaves {top}/")
            if target.is_dir():
                if top != "docs":
                    return Response.text("not found\n", 404)
                if not rel.endswith("/"):
                    return Response.redirect(head + quote(clean) + "/", 301)
                target = files.confine(event, f"{clean}/index.html")
                if not files.is_inside(target, folder):
                    raise PathRefused(f"{clean}/index.html leaves docs/")
            if not target.is_file():
                return Response.text("not found\n", 404)
        except PathRefused as e:
            return Response.text(f"{e}\n", e.status)
        return self._file(target, top)

    def _file(self, target: Path, top: str) -> Response:
        ext = target.suffix.lower()
        ctype = CONTENT_TYPES.get(ext) if (top == "docs" or ext in MEDIA) else None
        headers: dict[str, str] = {}
        if ctype is None:
            ctype = "application/octet-stream"
            headers["Content-Disposition"] = "attachment"
        if top == "docs":
            headers["Content-Security-Policy"] = self.server.site_csp
            # The site's pages run in an opaque origin and fetch their fonts with CORS.
            # The built site is public and behind the prefix; no credentials exist here.
            headers["Access-Control-Allow-Origin"] = "*"
        else:
            headers["Content-Security-Policy"] = FILE_CSP
            headers["X-Frame-Options"] = "DENY"
        return Response(200, target.read_bytes(), ctype, headers)
