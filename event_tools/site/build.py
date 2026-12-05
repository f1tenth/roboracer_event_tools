"""Site builder entry points: an event folder in, a complete static site out.

`build` renders every page into a temporary folder together with the toolkit's static
files and the event's images/ and maps/, then syncs that folder into the output:
changed files are copied, identical ones are left alone, and stale ones are removed,
so a rebuild touches only what changed. Stale files are removed only from a folder
that carries the marker file an earlier build left; the builder never deletes from a
folder it did not make. Nothing outside the output folder is written.

`serve` previews an event on 127.0.0.1 and rebuilds when a file changes.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import jinja2
from markupsafe import Markup

from ..bracket import render as bracket_render
from ..event.load import Event, load_event
from . import context as ctx_mod
from . import markdown

# Left in the output folder by every build; its presence lets a later build remove stale files.
MARKER = ".event-tools-build"
MARKER_TEXT = ("This folder is written by `event-tools build`. A rebuild replaces its content:\n"
               "files that are not part of the site are removed.\n")
# Folders of the event that are published as they are.
PUBLISHED_EVENT_DIRS = ("images", "maps")
# Folders of the event the output must not be inside (they are read by the build).
SOURCE_EVENT_DIRS = ("images", "maps", "pages", "private", "tracks")
_ROOT_ADDRESS = re.compile(r'''\b(?:href|src|poster|data-full|data-download|data-poster)\s*=\s*["']/(?!/)([^"']*)''')


@dataclass
class BuildReport:
    out_dir: Path
    pages: list[str]            # file names written or kept, e.g. "index.html"
    written: int                # files copied or rewritten
    removed: int                # stale files removed from out_dir
    unchanged: int              # files that already held the right content
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def environment() -> jinja2.Environment:
    """The Jinja2 environment of the site templates (autoescaping on)."""
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(ctx_mod.TEMPLATES_DIR)),
        autoescape=True,
        undefined=jinja2.StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters["markdown"] = lambda text, offset=ctx_mod.PAGE_HEADING_OFFSET, toc=False: Markup(
        markdown.render(text, offset=offset, toc=toc))
    env.filters["markdown_inline"] = lambda text: Markup(markdown.render_inline(text))
    env.filters["markdown_items"] = lambda text: Markup(markdown.render_list_items(text))
    return env


def render_pages(event: Event, warnings: list[str]) -> tuple[dict, dict[str, str]]:
    """(context, page file name -> HTML) for every page of the site."""
    context = ctx_mod.build_context(event, warnings)
    env = environment()
    pages: dict[str, str] = {}
    for page in context["pages"]:
        html = env.get_template(page["template"]).render(**context, page=page)
        for address in sorted(set(_ROOT_ADDRESS.findall(html))):
            warnings.append(f"{page['file']}: the address /{address} starts with /; use a relative "
                            "address so the site works from any location")
        pages[page["file"]] = html
    return context, pages


def _copy_tree(src: Path, dest: Path) -> None:
    """Copy the files under src to dest, skipping hidden files and folders."""
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        rel = Path(dirpath).relative_to(src)
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            target = dest / rel / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(dirpath) / name, target)


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def render_site(event: Event, stage: Path, warnings: list[str]) -> list[str]:
    """Write the whole site into the empty folder stage. Returns the page file names."""
    context, pages = render_pages(event, warnings)
    _copy_tree(ctx_mod.STATIC_DIR, stage)
    for name in PUBLISHED_EVENT_DIRS:
        if event.path(name).is_dir():
            _copy_tree(event.path(name), stage / name)
    if not event.path("images/banner.png").is_file():
        warnings.append("images/banner.png: missing; the site has no banner "
                        "(`event-tools banner` composes one)")
    if context["rules"]["numbering_css"]:
        _write_text(stage / ctx_mod.NUMBERING_CSS, context["rules"]["numbering_css"])
    for name, html in pages.items():
        _write_text(stage / name, html)
    try:
        bracket_page = bracket_render.standalone_page(event)
    except Exception as e:  # the bracket package must never break the rest of the site
        warnings.append(f"bracket: bracket.html failed ({e.__class__.__name__}: {e})")
        bracket_page = None
    if bracket_page is not None:
        _write_text(stage / "bracket.html", bracket_page)
        pages["bracket.html"] = bracket_page
    _write_text(stage / ".nojekyll", "")
    if context["site"]["domain"]:
        _write_text(stage / "CNAME", context["site"]["domain"])
    _write_text(stage / MARKER, MARKER_TEXT)
    return sorted(pages)


# ---------------------------------------------------------------------------
# Syncing into the output folder
# ---------------------------------------------------------------------------

def _entries(root: Path) -> set[str]:
    """Relative paths of the files and symbolic links under root (never inside .git)."""
    found = set()
    for dirpath, dirnames, filenames in os.walk(root):  # does not follow symbolic links
        base = Path(dirpath)
        rel = base.relative_to(root)
        for d in list(dirnames):
            if d == ".git":
                dirnames.remove(d)
            elif (base / d).is_symlink():
                found.add((rel / d).as_posix())
        found.update((rel / name).as_posix() for name in filenames)
    return found


def _same_content(a: Path, b: Path) -> bool:
    if a.stat().st_size != b.stat().st_size:
        return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            chunk = fa.read(1 << 20)
            if chunk != fb.read(1 << 20):
                return False
            if not chunk:
                return True


def _install(src: Path, out: Path, rel: str, managed: bool, warnings: list[str]) -> bool:
    """Copy src to out/rel atomically, never writing through a symbolic link."""
    parts = Path(rel).parts
    current = out
    for part in parts[:-1]:
        current = current / part
        if current.is_symlink() or (current.exists() and not current.is_dir()):
            if not managed:
                warnings.append(f"{rel}: not written, {current.relative_to(out)} is in the way")
                return False
            current.unlink()
        if not current.exists():
            current.mkdir()
    dest = out / rel
    if dest.is_dir() and not dest.is_symlink():
        if not managed:
            warnings.append(f"{rel}: not written, a folder of that name is in the way")
            return False
        shutil.rmtree(dest)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f, open(src, "rb") as s:
            shutil.copyfileobj(s, f)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dest)  # replaces a symbolic link itself, not its target
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    return True


def _remove_empty_dirs(out: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(out, topdown=False):
        path = Path(dirpath)
        if path == out or ".git" in path.relative_to(out).parts or path.is_symlink():
            continue
        try:
            path.rmdir()  # only succeeds when empty
        except OSError:
            pass


def sync(stage: Path, out: Path, warnings: list[str]) -> tuple[int, int, int]:
    """Make out hold what stage holds. Returns (written, removed, unchanged)."""
    out.mkdir(parents=True, exist_ok=True)
    existing = _entries(out)
    managed = MARKER in existing or not existing
    wanted = _entries(stage)
    if not managed:
        wanted.discard(MARKER)
        warnings.append(f"{out} holds files that event-tools build did not make (it has no {MARKER} "
                        "file): the site was written into it but nothing was removed. Build into an "
                        "empty folder to let the builder keep it in sync.")
    written = removed = unchanged = 0
    for rel in sorted(wanted):
        src, dest = stage / rel, out / rel
        if dest.is_file() and not dest.is_symlink() and _same_content(src, dest):
            unchanged += 1
        elif _install(src, out, rel, managed, warnings):
            written += 1
    if managed:
        for rel in sorted(existing - wanted, reverse=True):
            path = out / rel
            if path.is_symlink() or path.is_file():
                path.unlink()
                removed += 1
        _remove_empty_dirs(out)
    return written, removed, unchanged


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------

def _check_out_dir(event: Event, out: Path) -> None:
    """Refuse an output folder that is, holds, or sits inside a folder the build reads."""
    def inside(path: Path, folder: Path) -> bool:
        return path == folder or folder in path.parents

    if inside(event.dir, out):
        raise ValueError(f"the output folder {out} is the event folder or contains it; "
                         "build into its docs/ folder or another empty folder")
    for name in SOURCE_EVENT_DIRS:
        if inside(out, event.dir / name):
            raise ValueError(f"the output folder {out} is inside the event's {name}/ folder")
    if inside(out, ctx_mod.SITE_DIR) or inside(ctx_mod.SITE_DIR, out):
        raise ValueError(f"the output folder {out} overlaps the toolkit's site builder")


def build(event_dir, out_dir=None) -> BuildReport:
    """Build the site of event_dir into out_dir (default: event_dir/docs)."""
    event = load_event(event_dir)
    out = Path(os.path.abspath(out_dir if out_dir is not None else event.dir / "docs"))
    _check_out_dir(event, Path(os.path.realpath(out)))
    warnings: list[str] = []
    with tempfile.TemporaryDirectory(prefix="event-tools-build-") as tmp:
        stage = Path(tmp) / "site"
        stage.mkdir()
        pages = render_site(event, stage, warnings)
        written, removed, unchanged = sync(stage, out, warnings)
    return BuildReport(out_dir=out.resolve(), pages=pages, written=written, removed=removed,
                       unchanged=unchanged, warnings=warnings)


def _watched_files(event_dir: Path) -> dict[str, tuple[int, int]]:
    """Path -> (modification time, size) of every file a rebuild depends on."""
    roots = [event_dir, ctx_mod.TEMPLATES_DIR, ctx_mod.STATIC_DIR, ctx_mod.TOOLKIT_PAGES_DIR,
             ctx_mod.RULES_DIR]
    skip = {".git", "docs", "private", "tracks", "__pycache__"}
    found = {}
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
            for name in filenames:
                path = os.path.join(dirpath, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                found[path] = (st.st_mtime_ns, st.st_size)
    return found


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - the base class names it so
        pass


def serve(event_dir, port: int = 8000, open_browser: bool = True) -> None:
    """Preview the built site locally, rebuilding on change.

    The preview is built into a temporary folder, so it never changes the event's
    docs/ (run `event-tools build` for that) nor a bundled example.
    """
    event_dir = Path(event_dir).resolve()
    with tempfile.TemporaryDirectory(prefix="event-tools-serve-") as tmp:
        out = Path(tmp) / "site"

        def rebuild() -> None:
            report = build(event_dir, out)
            for warning in report.warnings:
                print(f"warning: {warning}")
            print(f"Built {len(report.pages)} page(s): {report.written} written, "
                  f"{report.removed} removed, {report.unchanged} unchanged.", flush=True)

        rebuild()
        handler = partial(_QuietHandler, directory=str(out))
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        url = f"http://127.0.0.1:{server.server_address[1]}/index.html"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"Serving a preview of {event_dir} at {url} (Ctrl+C stops).")
        print("It rebuilds when a file changes; `event-tools build` updates docs/.", flush=True)
        if open_browser:
            webbrowser.open(url)
        seen = _watched_files(event_dir)
        try:
            while True:
                time.sleep(1.0)
                now = _watched_files(event_dir)
                if now != seen:
                    seen = now
                    try:
                        rebuild()
                    except Exception as e:  # keep serving the last good build
                        print(f"Build failed: {e}", flush=True)
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
            server.server_close()
