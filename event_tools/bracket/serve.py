"""`event-tools bracket serve`: the full-screen bracket at a local web address.

A bracket page opened as a file cannot read the Google Sheet: its origin is `null`, and
Google answers such a page without the header a browser needs. Served from a web address,
the same page reads the sheet. This server answers GET and HEAD for `/` and `/bracket.html`
with the standalone page, rendered from the folder's current files on every request (so a
change to bracket.json shows on reload; `?check` works). Nothing else is served, and the
folder is only read, so it may be the bundled example or a folder with only teams.json and
bracket.json. Standard library only.
"""

from __future__ import annotations

import http.server
import socket
import sys
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from ..event.load import ChangedOnDisk, EventError, load_event
from .render import standalone_page

PAGES = ("/", "/bracket.html")
LOOPBACK = ("127.0.0.1", "localhost", "::1")


def _page_bytes(folder: Path) -> tuple[int, bytes, str]:
    """(status, body, content type) of the bracket page for folder, as it is on disk now."""
    try:
        page = standalone_page(load_event(folder))
    except (EventError, ChangedOnDisk, OSError, ValueError) as e:
        return 500, f"The bracket cannot be shown: {e}\n".encode("utf-8"), "text/plain; charset=utf-8"
    if page is None:
        return 404, f"{folder} has no bracket.json.\n".encode("utf-8"), "text/plain; charset=utf-8"
    return 200, page.encode("utf-8"), "text/html; charset=utf-8"


def make_server(event_dir, host: str = "127.0.0.1", port: int = 8000) -> http.server.ThreadingHTTPServer:
    """A server for the bracket of event_dir (not started). port 0 picks a free port."""
    folder = Path(event_dir).resolve()

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "event-tools"
        sys_version = ""

        def _answer(self, body: bool) -> None:
            if urlsplit(self.path).path not in PAGES:
                status, data, ctype = 404, b"Not found.\n", "text/plain; charset=utf-8"
            else:
                status, data, ctype = _page_bytes(folder)
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            if body:
                self.wfile.write(data)

        def do_GET(self):  # noqa: N802 (http.server's names)
            self._answer(body=True)

        def do_HEAD(self):  # noqa: N802
            self._answer(body=False)

        def _refuse(self):
            data = b"Only GET and HEAD.\n"
            self.send_response(405)
            self.send_header("Allow", "GET, HEAD")
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _refuse  # noqa: N815

        def log_message(self, *args):
            pass

    class Server(http.server.ThreadingHTTPServer):
        address_family = socket.AF_INET6 if ":" in host else socket.AF_INET
        daemon_threads = True

    return Server((host, port), Handler)


def _network_address() -> str | None:
    """This computer's address on the local network (no packet is sent), or None."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))   # a documentation address: connect() only picks a route
            return s.getsockname()[0]
    except OSError:
        return None


def local_url(host: str, port: int) -> str:
    """The address to open on this computer."""
    shown = "127.0.0.1" if host in ("", "0.0.0.0", "::") else host
    if ":" in shown:
        shown = f"[{shown}]"
    return f"http://{shown}:{port}/"


def banner(host: str, port: int) -> list[str]:
    """The lines printed when the server starts."""
    lines = [f"The bracket is at {local_url(host, port)} (Ctrl+C stops the server)."]
    if host not in LOOPBACK:
        if host in ("", "0.0.0.0", "::"):
            ip = _network_address()
            if ip:
                lines.append(f"On this network: http://{ip}:{port}/")
        lines.append("Anyone on this network can view the page.")
    lines.append("Add ?check to the address for the organizer check view.")
    return lines


def run(event_dir, port: int = 8000, host: str = "127.0.0.1", open_browser: bool = True,
        ready=None) -> None:
    """Serve the bracket of event_dir until Ctrl+C. ready(server), if given, is called once
    the server listens (for tests)."""
    folder = Path(event_dir).resolve()
    if load_event(folder).bracket is None:
        raise ValueError(f"{folder} has no bracket.json, so there is no bracket to serve")
    httpd = make_server(folder, host, port)
    real_port = httpd.server_address[1]
    for line in banner(host, real_port):
        print(line)
    sys.stdout.flush()
    if open_browser:
        webbrowser.open(local_url(host, real_port))
    if ready is not None:
        ready(httpd)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        httpd.server_close()
