"""Discovery of the Event Manager's sections.

Every module in the `sections` package (except those whose name starts with `_`)
describes one section of the UI; the contract is in `sections/README.md`. `discover`
imports them all and returns them sorted by ORDER. A module that fails to import or
breaks the contract still appears, with its error, so the UI can say what is wrong
instead of the whole manager failing.

Every setting of event.json belongs to at most one section: the keys of its FORM plus
those it lists in SETTINGS. A section that claims a key another section already owns is
marked broken (`claim_settings`), and a save names its section and may write only that
section's keys.
"""

from __future__ import annotations

import importlib
import pkgutil
import re
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

from ..event import schema

UI_DIR = Path(__file__).resolve().parent / "ui"
SECTIONS_PACKAGE = __package__ + ".sections"

ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
SCRIPT_RE = re.compile(r"^[A-Za-z0-9_-]+\.js$")
ROUTE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*(/[a-z0-9][a-z0-9_.-]*)*(/\*)?$|^\*$")
METHODS = ("GET", "POST")
ENTRY_OPTIONS = {"key", "label", "help", "folder", "date", "item_label"}
BROKEN_ORDER = 1_000_000   # broken modules are listed last


class SectionError(Exception):
    """A section module does not follow the contract in sections/README.md."""


@dataclass
class Section:
    id: str
    title: str
    order: float
    script: str = ""
    help: str = ""
    form: list[dict] = field(default_factory=list)
    routes: dict[tuple[str, str], Callable[..., Any]] = field(default_factory=dict)
    static_dir: Path | None = None
    module: str = ""
    error: str | None = None
    settings: set[str] = field(default_factory=set)   # event.json keys this section saves

    def find_route(self, method: str, path: str) -> tuple[Callable[..., Any], str] | None:
        """The handler for method + path (relative to the section), and the rest of
        the path matched by a trailing `*`."""
        handler = self.routes.get((method, path))
        if handler is not None:
            return handler, ""
        for (m, pattern), handler in self.routes.items():
            if m != method or not pattern.endswith("*"):
                continue
            prefix = pattern[:-1]
            if path.startswith(prefix) and len(path) > len(prefix):
                return handler, path[len(prefix):]
        return None

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "order": self.order,
            "script": self.script,
            "help": self.help,
            "form": self.form,
            "routes": [{"method": m, "path": p} for (m, p) in self.routes],
            "static": f"/static/{self.id}/" if self.static_dir else None,
            "settings": sorted(self.settings),
            "error": self.error,
        }


def _form(raw) -> list[dict]:
    """FORM of a module -> list of {"title", "help", "fields": [entry, ...]}."""
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise SectionError("FORM must be a list of groups")
    groups = []
    for n, group in enumerate(raw):
        if isinstance(group, (list, tuple)) and len(group) == 2:
            group = {"title": group[0], "fields": group[1]}
        if not isinstance(group, dict) or not isinstance(group.get("title"), str) \
                or not isinstance(group.get("fields"), (list, tuple)):
            raise SectionError(f"FORM[{n}] must be (title, [fields]) or "
                               '{"title": ..., "help": ..., "fields": [...]}')
        entries = []
        for entry in group["fields"]:
            if isinstance(entry, str):
                entry = {"key": entry}
            if not isinstance(entry, dict) or not isinstance(entry.get("key"), str):
                raise SectionError(f"FORM[{n}]: a field is a settings key or a dict with 'key'")
            unknown = set(entry) - ENTRY_OPTIONS
            if unknown:
                raise SectionError(f"FORM[{n}]: unknown field option(s) {sorted(unknown)} "
                                   f"(known: {sorted(ENTRY_OPTIONS)})")
            if entry["key"] not in schema.FIELD_BY_KEY:
                raise SectionError(f"FORM[{n}]: {entry['key']!r} is not a setting of event.json")
            entries.append(dict(entry))
        groups.append({"title": group["title"], "help": str(group.get("help", "")),
                       "fields": entries})
    return groups


def _routes(raw) -> dict[tuple[str, str], Callable[..., Any]]:
    if raw is None:
        return {}
    if not isinstance(raw, (list, tuple)):
        raise SectionError("ROUTES must be a list of (method, path, handler)")
    out: dict[tuple[str, str], Callable[..., Any]] = {}
    for n, item in enumerate(raw):
        if not (isinstance(item, (list, tuple)) and len(item) == 3):
            raise SectionError(f"ROUTES[{n}] must be (method, path, handler)")
        method, path, handler = item
        if method not in METHODS:
            raise SectionError(f"ROUTES[{n}]: method must be one of {', '.join(METHODS)}")
        if not isinstance(path, str) or not ROUTE_RE.match(path):
            raise SectionError(f"ROUTES[{n}]: {path!r} is not a route path (lower-case words "
                               "separated by /, optionally ending in /*)")
        if not callable(handler):
            raise SectionError(f"ROUTES[{n}]: the handler is not callable")
        if (method, path) in out:
            raise SectionError(f"ROUTES[{n}]: {method} {path} is registered twice")
        out[(method, path)] = handler
    return out


def load_section(module: ModuleType, ui_dir: Path = UI_DIR) -> Section:
    """Read the contract of one section module. Raises SectionError."""
    name = module.__name__.rsplit(".", 1)[-1]
    sid = getattr(module, "ID", name)
    if not isinstance(sid, str) or not ID_RE.match(sid):
        raise SectionError(f"ID {sid!r} must be lower-case letters, digits, - or _")
    title = getattr(module, "TITLE", None)
    if not isinstance(title, str) or not title.strip():
        raise SectionError("TITLE (text) is missing")
    order = getattr(module, "ORDER", None)
    if isinstance(order, bool) or not isinstance(order, (int, float)):
        raise SectionError("ORDER (a number) is missing")
    script = getattr(module, "SCRIPT", f"{sid}.js")
    if not isinstance(script, str) or not SCRIPT_RE.match(script):
        raise SectionError(f"SCRIPT {script!r} must be a file name like {sid}.js")
    if not (ui_dir / "sections" / script).is_file():
        raise SectionError(f"SCRIPT ui/sections/{script} does not exist")
    static_dir = getattr(module, "STATIC_DIR", None)
    if static_dir is not None:
        static_dir = Path(static_dir).resolve()
        if not static_dir.is_dir():
            raise SectionError(f"STATIC_DIR {static_dir} is not a folder")
    help_text = getattr(module, "HELP", "")
    form = _form(getattr(module, "FORM", None))
    extra = getattr(module, "SETTINGS", None) or []
    if not isinstance(extra, (list, tuple, set, frozenset)) or not all(isinstance(k, str) for k in extra):
        raise SectionError("SETTINGS must be a list of settings keys")
    for key in extra:
        if key not in schema.FIELD_BY_KEY:
            raise SectionError(f"SETTINGS: {key!r} is not a setting of event.json")
    return Section(
        id=sid, title=title.strip(), order=order, script=script,
        help=help_text if isinstance(help_text, str) else "",
        form=form,
        routes=_routes(getattr(module, "ROUTES", None)),
        static_dir=static_dir, module=module.__name__,
        settings={e["key"] for g in form for e in g["fields"]} | set(extra),
    )


def claim_settings(sections: list[Section]) -> list[Section]:
    """Mark broken every section that claims a setting an earlier one (by ORDER, ID)
    already owns, so each setting has one owner. Returns the sections, sorted."""
    owners: dict[str, str] = {}
    ordered = sorted(sections, key=lambda s: (s.order, s.id))
    for s in ordered:
        if s.error is not None:
            continue
        taken = sorted(k for k in s.settings if k in owners)
        if taken:
            s.error = "; ".join(f"setting {k} is already edited by section {owners[k]!r}"
                                for k in taken)
            continue
        owners.update({k: s.id for k in s.settings})
    return ordered


def discover(package: str = SECTIONS_PACKAGE) -> list[Section]:
    """Import every section module of `package`, sorted by (ORDER, ID)."""
    pkg = importlib.import_module(package)
    ui_dir = Path(pkg.__file__).resolve().parent.parent / "ui"
    found: list[Section] = []
    for info in pkgutil.iter_modules(pkg.__path__):
        if info.name.startswith("_"):
            continue
        full = f"{package}.{info.name}"
        try:
            found.append(load_section(importlib.import_module(full), ui_dir))
        except KeyboardInterrupt:
            raise
        except BaseException as e:  # noqa: BLE001  (a broken plug-in, even one calling
            # sys.exit at import, must not stop the manager)
            detail = "".join(traceback.format_exception_only(type(e), e)).strip()
            found.append(Section(id=info.name, title=info.name, order=BROKEN_ORDER,
                                 module=full, error=detail))
    seen: set[str] = set()
    for s in sorted(found, key=lambda s: (s.error is not None, s.module)):
        if s.error is None and s.id in seen:
            s.error = f"ID {s.id!r} is already used by another section"
        seen.add(s.id)
    return claim_settings(found)
