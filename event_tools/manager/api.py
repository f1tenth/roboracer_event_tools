"""The Event Manager's JSON API.

Every route below needs the access token (see the top of server.py): a GET accepts
the cookie or the `X-Event-Tools-Token` header, a POST needs the header. Answers are
JSON; an error answers {"error": message, ...} with one of these statuses:
400 malformed request, 401 no token, 403 refused (token, Host, Origin or path),
404 not found, 409 changed on disk (or an upload target exists), 411 no
Content-Length, 413 too large, 415 file type not allowed, 422 invalid settings
(nothing written), 500 failure.

Routes
------
GET  /api/state
    Everything the UI needs: {"event_dir", "version", "settings" (event.json with
    schema defaults applied), "schema" ({"types", "sections", "fields" (key -> {key,
    type, default, label, help, choices, item}), "placeholders"}), "sections" (the
    discovered sections, see registry.Section.to_json), "mtimes" (event file ->
    modification time), "computed_dates" (name -> {date, display}), "problems" (what
    `event-tools check` reports: [{level, where, file, key, message}]), "uploads"
    ({"folders": {folder: [extensions]}, "max_bytes"}), "built" (docs/index.html
    exists)}.
POST /api/settings
    Body {"values": {settings key: value, ...}, "expected_mtime": t}. Writes only the
    given keys into event.json; a key is one of schema.FIELDS (a list or map field is
    replaced whole). t is state.mtimes["event.json"] as loaded, or null when event.json
    did not exist. 200 {"mtime", "settings", "computed_dates", "problems", "warnings"}.
    409 {"error", "file", "current_mtime"}: event.json changed on disk since t; nothing
    written. 422 {"error", "problems"}: a value is invalid; nothing written. Problems of
    other keys never block a save.
POST /api/dates/preview
    Body {"race_day", "offsets"} (unsaved values) -> {"dates": name -> {date, display}}.
GET  /api/check
    -> {"problems": [...]}, what `event-tools check` reports now.
GET  /api/files?dir=D
    -> {"dir", "exists", "files": [{name, path, type ("file"/"dir"), size, mtime}]}:
    the entries of folder D of the event. private/ and hidden names are refused.
POST /api/upload?path=P[&overwrite=1]
    Body: the file's bytes, with Content-Length (no multipart). P lies in images/,
    maps/ or private/ and has a file type that folder takes (state.uploads).
    201 {"path", "size", "mtime"}; 409 {"error", "path"} when P exists and overwrite
    is not set.
POST /api/build
    Runs the site builder (site.build.build) into docs/. 200 {"report": {the
    BuildReport's fields; paths relative to the event folder}, "site": "/site/"};
    500 {"error", "detail"} when the builder fails.
GET|POST /api/sections/<id>/<path>
    Routes that section modules register (sections/README.md). POST handlers of
    sections run one at a time, as do the manager's own writes.

Files (they need the token too; the UI's cookie carries it for <img> and <iframe>)
-----
GET /files/<P>   a file of the event's images/ or maps/ folder, for previews.
GET /site/<P>    the built site in docs/; a folder serves its index.html.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import mimetypes
import os
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from .. import __version__
from ..event import schema
from ..event.dates import computed_dates
from ..event.load import EVENT_FILE, ChangedOnDisk, EventError, check, load_event, save_settings
from . import files
from .files import EventFiles, PathRefused

if TYPE_CHECKING:  # pragma: no cover
    from .server import ManagerServer

JSON_TYPE = "application/json; charset=utf-8"
TEXT_TYPE = "text/plain; charset=utf-8"
SITE_DIR = "docs"

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8", ".json": JSON_TYPE,
    ".txt": TEXT_TYPE, ".md": "text/markdown; charset=utf-8",
    ".csv": "text/csv; charset=utf-8", ".yaml": "text/yaml; charset=utf-8",
    ".yml": "text/yaml; charset=utf-8", ".xml": "application/xml",
    ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
    ".avif": "image/avif", ".ico": "image/x-icon", ".pgm": "image/x-portable-graymap",
    ".mp4": "video/mp4", ".webm": "video/webm", ".pdf": "application/pdf",
    ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
    ".eot": "application/vnd.ms-fontobject", ".zip": "application/zip",
}

# Served event files may not run scripts even when opened directly (an SVG can hold one).
FILE_CSP = "sandbox; default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'"


def guess_type(path) -> str:
    name = str(path)
    return (CONTENT_TYPES.get(os.path.splitext(name)[1].lower())
            or mimetypes.guess_type(name)[0] or "application/octet-stream")


class ApiError(Exception):
    """Raise from a route handler to answer {"error": message, **extra} with status."""

    def __init__(self, status: int, message: str, **extra: Any):
        self.status = status
        self.message = message
        self.extra = extra
        super().__init__(message)


@dataclass
class Response:
    """A complete answer. Route handlers may return one instead of JSON-able data."""

    status: int = 200
    body: bytes = b""
    content_type: str = JSON_TYPE
    headers: dict[str, str] = field(default_factory=dict)

    @classmethod
    def json(cls, data: Any, status: int = 200, headers: dict | None = None) -> "Response":
        body = json.dumps(data, ensure_ascii=False, allow_nan=False, default=_json_default)
        return cls(status, body.encode("utf-8"), JSON_TYPE, dict(headers or {}))

    @classmethod
    def text(cls, text: str, status: int = 200, content_type: str = TEXT_TYPE) -> "Response":
        return cls(status, text.encode("utf-8"), content_type)

    @classmethod
    def file(cls, path, content_type: str | None = None,
             download_name: str | None = None) -> "Response":
        """The content of a file. Check the path first (Request.files does)."""
        path = Path(path)
        headers = {}
        if download_name:
            safe = "".join(c for c in download_name if c.isprintable() and c not in '"\\;')
            headers["Content-Disposition"] = f'attachment; filename="{safe}"'
        return cls(200, path.read_bytes(), content_type or guess_type(path), headers)

    @classmethod
    def redirect(cls, location: str, status: int = 303) -> "Response":
        return cls(status, b"", TEXT_TYPE, {"Location": location})


@dataclass
class Request:
    """One API request, as route handlers (also those of sections) receive it."""

    method: str                 # "GET" or "POST"
    path: str                   # for a section route: the part after /api/sections/<id>/
    query: dict[str, str]       # query string, one value per name (the last one)
    headers: Any                # the request headers (email.message.Message)
    body: bytes                 # raw body of a POST ("" for GET)
    event_dir: Path             # the event folder (absolute)
    files: EventFiles           # confined file access, see files.EventFiles
    rest: str = ""              # what a trailing /* of a section route matched

    def json(self) -> Any:
        """The body parsed as JSON ({} when empty). Answers 400 when it is not JSON."""
        if not self.body:
            return {}
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise ApiError(400, f"the request body is not JSON: {e}") from None

    def event(self):
        """The event folder loaded fresh (event.load.Event)."""
        return load_event(self.event_dir)


def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    return str(value)


def problems_json(problems) -> list[dict]:
    """Problems as JSON, with the file and the key of `where` split apart."""
    out = []
    for p in problems:
        file, sep, key = p.where.partition(": ")
        if not sep:
            file, key = p.where, ""
        out.append({"level": p.level, "where": p.where, "file": file, "key": key,
                    "message": p.message})
    return out


def schema_json() -> dict:
    def one(f: schema.Field) -> dict:
        return {"key": f.key, "type": f.type, "default": f.default, "label": f.label,
                "help": f.help, "choices": list(f.choices), "item": [one(i) for i in f.item]}
    return {
        "types": dict(schema.TYPES),
        "sections": [{"key": s.key, "title": s.title, "help": s.help} for s in schema.SECTIONS],
        "fields": {f.key: one(f) for f in schema.FIELDS},
        "placeholders": dict(schema.PLACEHOLDERS),
    }


def _set_key(data: dict, key: str, value: Any) -> None:
    parts = key.split(".")
    for part in parts[:-1]:
        nxt = data.get(part)
        if not isinstance(nxt, dict):
            nxt = data[part] = {}
        data = nxt
    data[parts[-1]] = value


def _belongs(problem_key: str, keys) -> bool:
    return any(problem_key == k or problem_key.startswith((k + ".", k + "[")) for k in keys)


def _plain(value: Any, base: Path) -> Any:
    """A build report (or anything) as JSON-able data; paths relative to base."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name), base) for f in dataclasses.fields(value)}
    if isinstance(value, Path):
        try:
            return value.resolve().relative_to(base).as_posix() or "."
        except ValueError:
            return str(value)
    if isinstance(value, dict):
        return {str(k): _plain(v, base) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(v, base) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def error_response(exc: BaseException, *, as_text: bool = False, base: Path | None = None) -> Response:
    """The answer for an exception raised while handling a request.

    `base` (the event folder) turns the path of a ChangedOnDisk into a relative one.
    """
    extra: dict = {}
    if isinstance(exc, ApiError):
        status, message, extra = exc.status, exc.message, exc.extra
    elif isinstance(exc, PathRefused):
        status, message = exc.status, str(exc)
    elif isinstance(exc, ChangedOnDisk):
        name = exc.path.name
        if base is not None:
            try:
                name = exc.path.resolve().relative_to(base).as_posix()
            except ValueError:
                pass
        status, message = 409, f"{name} changed on disk since it was loaded; it was not overwritten"
        extra = {"file": name}
    elif isinstance(exc, FileNotFoundError):
        status, message = 404, "not found"
    elif isinstance(exc, EventError):
        status, message = 500, str(exc)
    else:
        status, message = 500, f"internal error: {type(exc).__name__}: {exc}"
        extra = {"detail": "".join(traceback.format_exception(exc))}
    if as_text:
        return Response.text(message + "\n", status)
    return Response.json({"error": message, **extra}, status)


def _as_response(result: Any) -> Response:
    if isinstance(result, Response):
        return result
    return Response.json({} if result is None else result)


class Api:
    """The routes of /api/, /files/ and /site/ for one server."""

    def __init__(self, server: "ManagerServer"):
        self.server = server
        self.event_dir: Path = server.event_dir
        self.schema = schema_json()
        self.routes = {
            ("GET", "/api/state"): self.state,
            ("POST", "/api/settings"): self.save_settings,
            ("POST", "/api/dates/preview"): self.dates_preview,
            ("GET", "/api/check"): self.check,
            ("GET", "/api/files"): self.list_files,
            ("POST", "/api/upload"): self.upload,
            ("POST", "/api/build"): self.build,
        }

    @property
    def lock(self):
        return self.server.write_lock

    # -- dispatch ----------------------------------------------------------

    def handle(self, req: Request) -> Response:
        try:
            if req.path.startswith("/api/sections/"):
                return self._section_route(req)
            handler = self.routes.get((req.method, req.path))
            if handler is None:
                if any(path == req.path for (_, path) in self.routes):
                    raise ApiError(405, f"{req.method} is not allowed on {req.path}")
                raise ApiError(404, f"no route {req.method} {req.path}")
            return _as_response(handler(req))
        except Exception as e:  # noqa: BLE001  (every failure becomes an answer)
            return error_response(e, base=self.event_dir)

    def _section_route(self, req: Request) -> Response:
        rest = req.path[len("/api/sections/"):]
        sid, _, sub = rest.partition("/")
        section = next((s for s in self.server.sections if s.id == sid and not s.error), None)
        if section is None:
            raise ApiError(404, f"no section {sid!r}")
        found = section.find_route(req.method, sub)
        if found is None:
            if any(p == sub for (_, p) in section.routes):
                raise ApiError(405, f"{req.method} is not allowed on {req.path}")
            raise ApiError(404, f"section {sid!r} has no route {req.method} {sub}")
        handler, wildcard = found
        if wildcard:
            wildcard = files.clean_relative(wildcard)
        sreq = dataclasses.replace(req, path=sub, rest=wildcard)
        if req.method == "POST":
            with self.lock:
                return _as_response(handler(sreq))
        return _as_response(handler(sreq))

    # -- routes ------------------------------------------------------------

    def state(self, req: Request) -> dict:
        event = load_event(self.event_dir)
        return {
            "event_dir": str(event.dir),
            "version": __version__,
            "settings": event.settings,
            "schema": self.schema,
            "sections": [s.to_json() for s in self.server.sections],
            "mtimes": event.mtimes,
            "computed_dates": computed_dates(event.settings),
            "problems": problems_json(check(event.dir)),
            "uploads": {"folders": {k: list(v) for k, v in files.UPLOAD_RULES.items()},
                        "max_bytes": self.server.max_upload_bytes},
            "built": (event.dir / SITE_DIR / "index.html").is_file(),
        }

    def save_settings(self, req: Request) -> dict:
        body = req.json()
        if not isinstance(body, dict) or not isinstance(body.get("values"), dict) \
                or not body["values"]:
            raise ApiError(400, 'send {"values": {key: value, ...}, "expected_mtime": t}')
        values: dict = body["values"]
        expected = body.get("expected_mtime")
        if expected is not None and (isinstance(expected, bool)
                                     or not isinstance(expected, (int, float))):
            raise ApiError(400, "expected_mtime must be a number or null")
        unknown = [k for k in values if k not in schema.FIELD_BY_KEY]
        if unknown:
            raise ApiError(422, "not saved: unknown settings", problems=[
                {"level": "error", "where": f"{EVENT_FILE}: {k}", "file": EVENT_FILE, "key": k,
                 "message": "not a setting of event.json"} for k in unknown])
        path = self.event_dir / EVENT_FILE
        with self.lock:
            current = path.stat().st_mtime if path.is_file() else None
            if current != expected:
                what = "was removed" if current is None else "changed on disk"
                raise ApiError(409, f"{EVENT_FILE} {what} since it was loaded; it was not "
                               "overwritten", file=EVENT_FILE, current_mtime=current)
            raw: Any = {}
            if current is not None:
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as e:
                    raise ApiError(500, f"{EVENT_FILE} is not valid JSON ({e}); fix it by "
                                   "hand first") from None
            if not isinstance(raw, dict):
                raise ApiError(500, f"{EVENT_FILE} does not hold one JSON object; fix it by hand first")
            new = copy.deepcopy(raw)
            for key, value in values.items():
                _set_key(new, key, value)
            mine = [p for p in problems_json(schema.validate(new)) if _belongs(p["key"], values)]
            errors = [p for p in mine if p["level"] == "error"]
            if errors:
                raise ApiError(422, f"not saved: {len(errors)} problem(s)", problems=mine)
            mtime = save_settings(self.event_dir, new, expected_mtime=current)
        settings = schema.apply_defaults(new)
        return {
            "mtime": mtime,
            "settings": settings,
            "computed_dates": computed_dates(settings),
            "problems": problems_json(check(self.event_dir)),
            "warnings": [p for p in mine if p["level"] != "error"],
        }

    def dates_preview(self, req: Request) -> dict:
        body = req.json()
        if not isinstance(body, dict):
            raise ApiError(400, 'send {"race_day": "YYYY-MM-DD", "offsets": {...}}')
        dates = {"race_day": body.get("race_day", ""), "offsets": body.get("offsets", {})}
        return {"dates": computed_dates({"dates": dates})}

    def check(self, req: Request) -> dict:
        return {"problems": problems_json(check(self.event_dir))}

    def list_files(self, req: Request) -> dict:
        return files.list_folder(self.event_dir, req.query.get("dir", ""))

    def upload(self, req: Request) -> Response:
        rel = req.query.get("path", "")
        if not rel:
            raise ApiError(400, "say where the file goes: /api/upload?path=images/<name>")
        target = files.upload_target(self.event_dir, rel)
        clean = files.clean_relative(rel)
        if not req.body:
            raise ApiError(400, "the file is empty")
        if len(req.body) > self.server.max_upload_bytes:
            raise ApiError(413, "the file is too large")
        overwrite = req.query.get("overwrite", "").lower() in ("1", "true", "yes")
        with self.lock:
            if target.exists() and not overwrite:
                raise ApiError(409, f"{clean} already exists", path=clean)
            mtime = files.write_atomic(target, req.body, private=clean.startswith("private/"))
        return Response.json({"path": clean, "size": len(req.body), "mtime": mtime}, 201)

    def build(self, req: Request) -> Response:
        from ..site.build import build
        with self.lock:
            try:
                report = build(self.event_dir)
            except Exception as e:  # noqa: BLE001  (the UI shows what went wrong)
                return Response.json({"error": f"the build failed: {type(e).__name__}: {e}",
                                      "detail": traceback.format_exc()}, 500)
        return Response.json({"report": _plain(report, self.event_dir), "site": "/site/"})

    # -- files ---------------------------------------------------------------

    def event_file(self, rel: str) -> Response:
        """GET /files/<rel>: a file of images/ or maps/."""
        try:
            clean = files.clean_relative(rel)
            folder = clean.split("/")[0]
            if folder not in files.SERVED_FOLDERS or clean == folder:
                raise PathRefused("only files of images/ and maps/ are served here")
            target = files.confine(self.event_dir, clean)
            if not files.is_inside(target, Path(os.path.realpath(self.event_dir / folder))):
                raise PathRefused(f"{clean!r} leaves {folder}/")
            if not target.is_file():
                raise ApiError(404, f"{clean} not found")
            resp = Response.file(target)
            resp.headers["Content-Security-Policy"] = FILE_CSP
            return resp
        except Exception as e:  # noqa: BLE001
            return error_response(e, as_text=True)

    def site_file(self, rel: str) -> Response:
        """GET /site/<rel>: a file of the built site."""
        try:
            if not (self.event_dir / SITE_DIR).is_dir():
                raise ApiError(404, "the site is not built yet: press Build in the Site section")
            target = files.confine(self.event_dir, rel, root=SITE_DIR)
            if target.is_dir():
                if rel and not rel.endswith("/"):
                    return Response.redirect(f"/site/{quote(files.clean_relative(rel))}/", 301)
                target = files.confine(self.event_dir, f"{rel.rstrip('/')}/index.html".lstrip("/"),
                                       root=SITE_DIR)
            if not target.is_file():
                raise ApiError(404, f"{rel or 'index.html'} not found in the built site")
            resp = Response.file(target)
            resp.headers["X-Frame-Options"] = "SAMEORIGIN"
            return resp
        except Exception as e:  # noqa: BLE001
            return error_response(e, as_text=True)
