"""The Event Manager's JSON API, on the manager origin (see the top of server.py).

Every route needs the access token in the `X-Event-Tools-Token` header, GET included,
except POST /api/session. No cookie, query string or other carrier is accepted. Answers
are JSON; an error answers {"error": message, ...} with one of these statuses:
400 malformed request, 401 no token, 403 refused (token, Host, Origin or path),
404 not found, 408 the body did not arrive in time, 409 changed on disk (or an upload
target exists), 411 no Content-Length, 413 too large, 415 file type not allowed,
422 invalid settings (nothing written), 500 failure.

Every answer of /api/ carries `nosniff` and `Content-Security-Policy: sandbox;
default-src 'none'`; bytes that a browser could render as a document (anything but
JSON, plain text, CSV and raster images) are also sent as an attachment (`secure`).

Routes
------
POST /api/session
    Body {"launch": code}: exchanges the one-time launch code that `run` put in the
    address it opened for the token: 200 {"token"}. A code works once, for a short time
    (server.launch_ttl); otherwise 403. Needs no token; Host and Origin are checked.
GET  /api/state
    Everything the UI needs: {"event_dir", "version", "settings" (event.json with
    schema defaults applied; null when event.json cannot be read), "load_error" (why
    the event's files could not all be read, or null), "schema" ({"types", "sections",
    "fields" (key -> {key, type, default, label, help, choices, item}),
    "placeholders"}), "sections" (registry.Section.to_json each), "mtimes" (event file
    -> modification time), "computed_dates" (name -> {date, display}), "problems"
    (what `event-tools check` reports: [{level, where, file, key, message}]),
    "uploads" ({"folders": {folder: [extensions]}, "max_bytes"}), "built"
    (docs/index.html exists), "content" ({"port", "prefix"} of the content origin)}.
    Bad event files never make it fail: they show up in load_error and problems.
POST /api/settings
    Body {"section": id, "values": {settings key: value, ...}, "expected_mtime": t}.
    Writes only the given keys into event.json; each must be a setting of that
    section (its FORM and SETTINGS; a list or map field is replaced whole). t is
    state.mtimes["event.json"] as loaded, or null when event.json did not exist (it
    must then still not exist). Everything that can fail is computed before writing.
    200 {"mtime", "settings", "computed_dates", "problems", "warnings"}.
    409 {"error", "file", "current_mtime"}: event.json changed on disk since t.
    422 {"error", "problems"}: a value is invalid, or a key is not the section's.
    Nothing is written on any error. Problems of other keys never block a save.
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
    BuildReport's fields; paths relative to the event folder}}; 500 {"error", "detail"}
    when the builder fails. The built site is shown from the content origin.
GET|POST /api/sections/<id>/<path>
    Routes that section modules register (sections/README.md). POST handlers of
    sections run one at a time, as do the manager's own writes.

The event's images/, maps/ and built docs/ are not served here: see content.py.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import math
import os
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import __version__
from ..event import schema
from ..event.dates import computed_dates
from ..event.load import (BRACKET_FILE, EVENT_FILE, GALLERY_FILE, PAGES_DIR, PRIVATE_FILE,
                          TEAMS_FILE, ChangedOnDisk, EventError, check, dump_json, load_event)
from . import files
from .files import ABSENT, EventFiles, PathRefused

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
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".eml": "message/rfc822",
}

# Types an /api/ answer may have without being sent as an attachment: none of them can
# render as a document that runs scripts.
INLINE_TYPES = frozenset({"application/json", "text/plain", "text/csv", "image/png", "image/jpeg",
                          "image/gif", "image/webp", "image/avif"})
API_CSP = "sandbox; default-src 'none'; frame-ancestors 'none'"
# Headers a section's answer may not set: the manager decides cookies (none) and CORS (none).
_DROPPED_HEADERS = ("set-cookie", "access-control-", "content-security-policy",
                    "x-content-type-options")


def guess_type(path) -> str:
    """The content type for a file, from its extension only."""
    return CONTENT_TYPES.get(os.path.splitext(str(path))[1].lower()) or "application/octet-stream"


class ApiError(Exception):
    """Raise from a route handler to answer {"error": message, **extra} with status."""

    def __init__(self, status: int, message: str, **extra: Any):
        self.status = status
        self.message = message
        self.extra = extra
        super().__init__(message)


@dataclass
class Response:
    """A complete answer. Route handlers may return one instead of JSON-able data.

    Whatever a section returns passes through `secure` before it is sent.
    """

    status: int = 200
    body: bytes = b""
    content_type: str = JSON_TYPE
    headers: dict[str, str] = field(default_factory=dict)

    @classmethod
    def json(cls, data: Any, status: int = 200, headers: dict | None = None) -> "Response":
        body = json.dumps(_finite(data), ensure_ascii=False, allow_nan=False, default=_json_default)
        return cls(status, body.encode("utf-8"), JSON_TYPE, dict(headers or {}))

    @classmethod
    def text(cls, text: str, status: int = 200, content_type: str = TEXT_TYPE) -> "Response":
        return cls(status, text.encode("utf-8"), content_type)

    @classmethod
    def file(cls, path, content_type: str | None = None,
             download_name: str | None = None) -> "Response":
        """The content of a file, typed by its extension. Check the path first
        (Request.files does). Anything that could render as a document is sent as an
        attachment (named download_name, or the file's name)."""
        path = Path(path)
        ctype = content_type or guess_type(path)
        headers = {}
        main = ctype.split(";")[0].strip().lower()
        if download_name or main not in INLINE_TYPES:
            headers["Content-Disposition"] = _attachment(download_name or path.name)
        return cls(200, path.read_bytes(), ctype, headers)

    @classmethod
    def redirect(cls, location: str, status: int = 303) -> "Response":
        return cls(status, b"", TEXT_TYPE, {"Location": location})


def _attachment(name: str) -> str:
    safe = "".join(c for c in str(name) if c.isprintable() and c not in '"\\;\r\n')
    return f'attachment; filename="{safe}"' if safe else "attachment"


def secure(resp: Response) -> Response:
    """The answer as it may leave the manager origin: a content type that cannot run
    as a document unless it is an attachment, nosniff, a sandboxing CSP, no cookies, no
    CORS headers."""
    ctype = (resp.content_type or "application/octet-stream").strip()
    main = ctype.split(";")[0].strip().lower()
    if main in ("text/plain", "text/csv") and "charset" not in ctype.lower():
        ctype = f"{main}; charset=utf-8"
    headers = {k: v for k, v in resp.headers.items()
               if not k.lower().startswith(_DROPPED_HEADERS)}
    disposition = next((v for k, v in headers.items() if k.lower() == "content-disposition"), "")
    if main not in INLINE_TYPES and not disposition.lower().startswith("attachment"):
        headers = {k: v for k, v in headers.items() if k.lower() != "content-disposition"}
        headers["Content-Disposition"] = "attachment"
    headers["Content-Security-Policy"] = API_CSP
    headers["X-Content-Type-Options"] = "nosniff"
    return Response(resp.status, resp.body, ctype, headers)


def _no_constant(name: str):
    raise ValueError(f"{name} is not a number JSON allows")


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{text} is too large a number")
    return value


def parse_json(body: bytes) -> Any:
    """Strict JSON: no NaN or Infinity, no number too large to be finite."""
    return json.loads(body.decode("utf-8"), parse_constant=_no_constant, parse_float=_finite_float)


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
    rest: str = ""              # what a trailing /* of a section route matched: text only;
    # resolve it with self.files (e.g. files.path(f"maps/{rest}")), never by joining it.

    def json(self) -> Any:
        """The body parsed as JSON ({} when empty). Answers 400 when it is not JSON, or
        holds NaN, Infinity or a number too large."""
        if not self.body:
            return {}
        try:
            return parse_json(self.body)
        except (UnicodeDecodeError, ValueError) as e:
            raise ApiError(400, f"the request body is not valid JSON: {e}") from None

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


def _finite(value: Any) -> Any:
    """value with every NaN or infinite float replaced by its name, so that it can be sent
    as JSON (a hand-written event file may hold one)."""
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else ("Infinity" if value > 0 else "-Infinity")
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    return value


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


def _problem(key: str, message: str, level: str = "error") -> dict:
    return {"level": level, "where": f"{EVENT_FILE}: {key}" if key else EVENT_FILE,
            "file": EVENT_FILE, "key": key, "message": message}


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


def safe_dates(settings) -> dict:
    """computed_dates that never fails: dates that cannot be computed are left out."""
    try:
        return computed_dates(settings)
    except Exception:  # noqa: BLE001  (e.g. an offset that leaves the calendar)
        pass
    cfg = settings.get("dates") if isinstance(settings, dict) else None
    cfg = cfg if isinstance(cfg, dict) else {}
    offsets = cfg.get("offsets") if isinstance(cfg.get("offsets"), dict) else {}
    out: dict = {}
    for part in [{}] + [{name: value} for name, value in offsets.items()]:
        try:
            out.update(computed_dates({"dates": {"race_day": cfg.get("race_day"), "offsets": part}}))
        except Exception:  # noqa: BLE001
            continue
    return out


def _date_problems(settings: dict, keys) -> list[dict]:
    """Offsets among the saved keys whose date falls outside the calendar."""
    if not any(k == "dates.race_day" or k.startswith("dates.offsets.") for k in keys):
        return []
    cfg = settings.get("dates") if isinstance(settings.get("dates"), dict) else {}
    try:
        race = datetime.strptime(cfg.get("race_day"), "%Y-%m-%d")
    except (TypeError, ValueError):
        return []                                    # schema.validate reports it
    offsets = cfg.get("offsets") if isinstance(cfg.get("offsets"), dict) else {}
    out = []
    for name, value in offsets.items():
        key = f"dates.offsets.{name}"
        if key not in keys and "dates.race_day" not in keys:
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            continue                                 # schema.validate reports it
        try:
            race + timedelta(days=value)
        except (OverflowError, ValueError):
            out.append(_problem(key, f"{value} days from the race day is outside the calendar"))
    return out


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
    """The routes of /api/ for one server."""

    def __init__(self, server: "ManagerServer"):
        self.server = server
        self.event_dir: Path = server.event_dir
        self.schema = schema_json()
        self.routes = {
            ("POST", "/api/session"): self.session,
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
                return secure(self._section_route(req))
            handler = self.routes.get((req.method, req.path))
            if handler is None:
                if any(path == req.path for (_, path) in self.routes):
                    raise ApiError(405, f"{req.method} is not allowed on {req.path}")
                raise ApiError(404, f"no route {req.method} {req.path}")
            return secure(_as_response(handler(req)))
        except KeyboardInterrupt:
            raise
        except BaseException as e:  # noqa: BLE001  (every failure, even sys.exit, is an answer)
            return secure(error_response(e, base=self.event_dir))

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

    def session(self, req: Request) -> dict:
        body = req.json()
        code = body.get("launch") if isinstance(body, dict) else None
        if not self.server.redeem_launch_code(code):
            raise ApiError(403, "this launch address was used already or has expired: open "
                                "the address that `event-tools manage` printed")
        return {"token": self.server.token}

    def _settings_alone(self) -> dict | None:
        """event.json with defaults, when it can be read although another file cannot."""
        try:
            raw = parse_json((self.event_dir / EVENT_FILE).read_bytes())
        except FileNotFoundError:
            return schema.apply_defaults({})
        except (OSError, UnicodeDecodeError, ValueError):
            try:   # Python's own reader takes NaN, as the loader does
                raw = json.loads((self.event_dir / EVENT_FILE).read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError):
                return None
        return schema.apply_defaults(raw) if isinstance(raw, dict) else None

    def _mtimes(self) -> dict[str, float]:
        out = {}
        names = [EVENT_FILE, TEAMS_FILE, BRACKET_FILE, GALLERY_FILE, PRIVATE_FILE]
        pages = self.event_dir / PAGES_DIR
        if pages.is_dir():
            names += [f"{PAGES_DIR}/{p.name}" for p in sorted(pages.glob("*.md"))]
        for rel in names:
            p = self.event_dir / rel
            if p.is_file():
                out[rel] = p.stat().st_mtime
        return out

    def state(self, req: Request) -> dict:
        load_error = None
        try:
            event = load_event(self.event_dir)
            settings, mtimes = event.settings, event.mtimes
        except Exception as e:  # noqa: BLE001  (bad files are shown, not a failure)
            load_error = str(e) if isinstance(e, EventError) else f"{type(e).__name__}: {e}"
            settings, mtimes = self._settings_alone(), self._mtimes()
        try:
            problems = problems_json(check(self.event_dir))
        except Exception as e:  # noqa: BLE001
            problems = [_problem("", f"the check failed: {type(e).__name__}: {e}")]
        content = self.server.content
        return {
            "event_dir": str(self.event_dir),
            "version": __version__,
            "settings": settings,
            "load_error": load_error,
            "schema": self.schema,
            "sections": [s.to_json() for s in self.server.sections],
            "mtimes": mtimes,
            "computed_dates": safe_dates(settings) if settings is not None else {},
            "problems": problems,
            "uploads": {"folders": {k: list(v) for k, v in files.UPLOAD_RULES.items()},
                        "max_bytes": self.server.max_upload_bytes},
            "built": (self.event_dir / SITE_DIR / "index.html").is_file(),
            "content": {"port": content.port, "prefix": content.prefix},
        }

    def save_settings(self, req: Request) -> dict:
        body = req.json()
        if not isinstance(body, dict) or not isinstance(body.get("values"), dict) \
                or not body["values"]:
            raise ApiError(400, 'send {"section": id, "values": {key: value, ...}, '
                                '"expected_mtime": t}')
        sid = body.get("section")
        if not isinstance(sid, str) or not sid:
            raise ApiError(400, 'name the section that saves: {"section": id, "values": ..., '
                                '"expected_mtime": ...}')
        section = next((s for s in self.server.sections if s.id == sid and not s.error), None)
        if section is None:
            raise ApiError(404, f"no section {sid!r}")
        values: dict = body["values"]
        expected = body.get("expected_mtime")
        if expected is not None and (isinstance(expected, bool)
                                     or not isinstance(expected, (int, float))):
            raise ApiError(400, "expected_mtime must be a number or null")
        unknown = [k for k in values if k not in schema.FIELD_BY_KEY]
        if unknown:
            raise ApiError(422, "not saved: unknown settings", problems=[
                _problem(k, "not a setting of event.json") for k in unknown])
        foreign = [k for k in values if k not in section.settings]
        if foreign:
            raise ApiError(422, f"not saved: settings of another section than {sid!r}", problems=[
                _problem(k, f"not a setting of section {sid!r}") for k in foreign])
        path = self.event_dir / EVENT_FILE
        with self.lock:
            current = path.stat().st_mtime if path.is_file() else None
            if current != expected:
                what = "was removed" if current is None else (
                    "changed on disk" if expected is not None else "was created")
                raise ApiError(409, f"{EVENT_FILE} {what} since it was loaded; it was not "
                               "overwritten", file=EVENT_FILE, current_mtime=current)
            raw: Any = {}
            if current is not None:
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                except (UnicodeDecodeError, ValueError) as e:
                    raise ApiError(422, f"not saved: {EVENT_FILE} cannot be read ({e}); fix it "
                                   "in an editor, then reload", problems=[
                                       _problem("", f"{EVENT_FILE} cannot be read: {e}")]) from None
            if not isinstance(raw, dict):
                raise ApiError(422, f"not saved: {EVENT_FILE} does not hold one JSON object",
                               problems=[_problem("", "does not hold one JSON object")])
            new = copy.deepcopy(raw)
            for key, value in values.items():
                _set_key(new, key, value)
            mine = [p for p in problems_json(schema.validate(new)) if _belongs(p["key"], values)]
            mine += _date_problems(new, values)
            errors = [p for p in mine if p["level"] == "error"]
            if errors:
                raise ApiError(422, f"not saved: {len(errors)} problem(s)", problems=mine)
            # Everything that can fail is computed before the file is written.
            try:
                json.dumps(values, allow_nan=False)
                text = dump_json(new)
                settings = schema.apply_defaults(new)
                answer = {"settings": _finite(settings), "computed_dates": safe_dates(settings),
                          "warnings": [p for p in mine if p["level"] != "error"]}
                json.dumps(answer, allow_nan=False, default=_json_default)
            except Exception as e:  # noqa: BLE001
                raise ApiError(422, f"not saved: {type(e).__name__}: {e}", problems=[
                    _problem(k, f"cannot be saved: {e}") for k in values]) from None
            mtime = files.write_atomic(path, text.encode("utf-8"),
                                       expected_mtime=current if current is not None else ABSENT)
        try:
            answer["problems"] = problems_json(check(self.event_dir))
        except Exception:  # noqa: BLE001  (the save happened; the check is advice)
            answer["problems"] = []
        return {"mtime": mtime, **answer}

    def dates_preview(self, req: Request) -> dict:
        body = req.json()
        if not isinstance(body, dict):
            raise ApiError(400, 'send {"race_day": "YYYY-MM-DD", "offsets": {...}}')
        dates = {"race_day": body.get("race_day", ""), "offsets": body.get("offsets", {})}
        return {"dates": safe_dates({"dates": dates})}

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
        return Response.json({"report": _plain(report, self.event_dir)})
