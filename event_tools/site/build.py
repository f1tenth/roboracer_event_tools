"""Site builder entry points: an event folder in, a complete static site out.

`build` renders every page into a temporary folder together with the toolkit's static
files and the event's images/ and maps/, then syncs that folder into the output:
changed files are copied, identical ones are left alone, and stale ones are removed,
so a rebuild touches only what changed.

The output folder is either empty (or missing) and then adopted, or it carries the
marker file an earlier build left; any other folder is refused, and so is every folder
inside the toolkit. A symbolic link inside the output is replaced, never written,
compared or emptied through, and `.git` (a folder or a file) is never touched. Nothing
outside the output folder is written.

The builder never follows a symbolic link in the event folder: a linked file or folder
under images/, maps/ or pages/, or a linked data file, is skipped with a warning, so
nothing under private/ can reach the site.

The toolkit's files reach the site as follows: the site's own stylesheets, scripts
and Roboracer media from site/static/, the brand layer (event_tools/brand: tokens,
fonts with their licences, logo) under assets/brand/, and the brand favicon also at
the site root. No page refers to another host for any of them.

`serve` previews an event on 127.0.0.1 and rebuilds when a file changes.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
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

from .. import brand
from ..bracket import render as bracket_render
from ..event.load import BANNER_FILES, Event, load_event, symbolic_links, toolkit_root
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
# Never listed, compared, written or removed in the output folder.
PROTECTED = (".git",)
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

def environment(placeholders: dict[str, str] | None = None) -> jinja2.Environment:
    """The Jinja2 environment of the site templates (autoescaping on).

    placeholders: name -> value; the Markdown filters expand them as plain text.
    """
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(ctx_mod.TEMPLATES_DIR)),
        autoescape=True,
        undefined=jinja2.StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    values = dict(placeholders or {})
    env.filters["markdown"] = lambda text, offset=ctx_mod.PAGE_HEADING_OFFSET, toc=False: Markup(
        markdown.render(text, offset=offset, toc=toc, values=values))
    env.filters["markdown_inline"] = lambda text: Markup(markdown.render_inline(text, values=values))
    env.filters["markdown_items"] = lambda text: Markup(markdown.render_list_items(text, values=values))
    return env


def render_pages(event: Event, warnings: list[str]) -> tuple[dict, dict[str, str]]:
    """(context, page file name -> HTML) for every page of the site."""
    context = ctx_mod.build_context(event, warnings)
    env = environment(context["site"]["placeholders"])
    pages: dict[str, str] = {}
    for page in context["pages"]:
        html = env.get_template(page["template"]).render(**context, page=page)
        for address in sorted(set(_ROOT_ADDRESS.findall(html))):
            warnings.append(f"{page['file']}: the address /{address} starts with /; use a relative "
                            "address so the site works from any location")
        pages[page["file"]] = html
    return context, pages


def _copy_tree(src: Path, dest: Path, follow_links: bool) -> None:
    """Copy the files under src to dest, skipping hidden files and folders, and (unless
    follow_links) every symbolic link, file or folder."""
    if not follow_links and src.is_symlink():
        return
    for dirpath, dirnames, filenames in os.walk(src):  # does not descend into linked folders
        base = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".")
                             and (follow_links or not (base / d).is_symlink()))
        rel = base.relative_to(src)
        for name in sorted(filenames):
            if name.startswith(".") or (not follow_links and (base / name).is_symlink()):
                continue
            target = dest / rel / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(base / name, target)


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _drop_linked_data(event: Event, warnings: list[str]) -> None:
    """Warn about every symbolic link of the event folder, and forget data read through one."""
    for rel in symbolic_links(event.dir):
        warnings.append(f"{rel}: is a symbolic link; it is not published (the builder never "
                        "follows links in the event folder)")
        if rel == "teams.json":
            event.teams = []
        elif rel == "bracket.json":
            event.bracket = None
        elif rel == "gallery.json":
            event.gallery = None
        elif rel == "pages":
            event.pages = []
        # schedule.csv: the context never reads a linked one; images/, maps/ and
        # pages/*.md: the copy and the loader skip linked files and folders.


def render_site(event: Event, stage: Path, warnings: list[str]) -> list[str]:
    """Write the whole site into the empty folder stage. Returns the page file names."""
    _drop_linked_data(event, warnings)
    context, pages = render_pages(event, warnings)
    _copy_tree(ctx_mod.STATIC_DIR, stage, follow_links=True)  # the toolkit's own files
    brand.copy_to(stage / ctx_mod.BRAND_HREF)
    shutil.copyfile(brand.LOGO_DIR / brand.LOGOS["favicon-ico"], stage / ctx_mod.FAVICON_ICO)
    for name in PUBLISHED_EVENT_DIRS:
        if event.path(name).is_dir():
            _copy_tree(event.path(name), stage / name, follow_links=False)
    if not context["home"]["banner"]:
        warnings.append(f"{BANNER_FILES[0]}: missing (or {BANNER_FILES[1]}); the home page's hero "
                        "has no photo")
    if context["rules"]["numbering_css"]:
        _write_text(stage / ctx_mod.NUMBERING_CSS, context["rules"]["numbering_css"])
    for name, html in pages.items():
        _write_text(stage / name, html)
    try:
        # The site's bracket.html links the site's copy of the brand files.
        bracket_page = bracket_render.standalone_page(event, brand_href=ctx_mod.BRAND_HREF,
                                                      home_href="index.html")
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
    """Relative paths of the files and symbolic links under root, never in or of `.git`."""
    found = set()
    for dirpath, dirnames, filenames in os.walk(root):  # does not follow symbolic links
        base = Path(dirpath)
        rel = base.relative_to(root)
        for d in list(dirnames):
            if d in PROTECTED:
                dirnames.remove(d)
            elif (base / d).is_symlink():
                found.add((rel / d).as_posix())
        found.update((rel / name).as_posix() for name in filenames if name not in PROTECTED)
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


def _real_folders(out: Path, wanted: set[str], warnings: list[str]) -> None:
    """Make every folder the site needs a real folder of out: a symbolic link (or a file)
    in its place is removed first, so nothing is compared or written through it."""
    folders = sorted({p for rel in wanted for p in Path(rel).parents if str(p) != "."},
                     key=lambda p: len(p.parts))
    for folder in folders:
        path = out / folder
        if path.is_symlink():
            warnings.append(f"{path}: was a symbolic link; replaced with a real folder (what it "
                            "pointed to is left alone)")
            path.unlink()
        elif path.exists() and not path.is_dir():
            path.unlink()
        if not path.exists():
            path.mkdir()


def _install(src: Path, dest: Path) -> None:
    """Copy src to dest atomically; a symbolic link at dest is replaced, not followed."""
    if dest.is_dir() and not dest.is_symlink():
        shutil.rmtree(dest)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f, open(src, "rb") as s:
            shutil.copyfileobj(s, f)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def _remove_empty_dirs(out: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(out, topdown=False):
        path = Path(dirpath)
        if path == out or any(part in PROTECTED for part in path.relative_to(out).parts):
            continue
        try:
            path.rmdir()  # only succeeds when empty
        except OSError:
            pass


def _refusal(out: Path) -> str | None:
    """Why the builder may not take over out, or None."""
    if not out.exists():
        return None
    if not out.is_dir():
        return f"the output folder {out} is a file"
    names = [n for n in os.listdir(out) if n not in PROTECTED]
    if names and MARKER not in names:
        return (f"the output folder {out} is not empty and was not made by event-tools build "
                f"(it has no {MARKER} file). Empty it or choose another folder; or, to let the "
                f"builder take it over, create an empty {MARKER} file in it: every file that is "
                "not part of the site is then removed.")
    return None


def sync(stage: Path, out: Path, warnings: list[str]) -> tuple[int, int, int]:
    """Make out hold what stage holds. Returns (written, removed, unchanged).

    out must be empty, missing or marked (`_refusal`)."""
    why = _refusal(out)
    if why:
        raise ValueError(why)
    out.mkdir(parents=True, exist_ok=True)
    existing = _entries(out)
    wanted = _entries(stage)
    _real_folders(out, wanted, warnings)
    written = removed = unchanged = 0
    for rel in sorted(wanted):
        src, dest = stage / rel, out / rel
        if dest.is_file() and not dest.is_symlink() and _same_content(src, dest):
            unchanged += 1
        else:
            _install(src, dest)
            written += 1
    for rel in sorted(existing - wanted, reverse=True):
        path = out / rel
        if path.is_symlink() or path.is_file():
            path.unlink()  # a link is removed itself; what it points to is left alone
            removed += 1
    _remove_empty_dirs(out)
    return written, removed, unchanged


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------

def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def _check_out_dir(event: Event, out: Path) -> None:
    """Refuse an output folder that is, holds, or sits inside a folder the build reads or
    the toolkit itself, and one the builder did not make."""
    if _inside(event.dir, out):
        raise ValueError(f"the output folder {out} is the event folder or contains it; "
                         "build into its docs/ folder or another empty folder")
    for name in SOURCE_EVENT_DIRS:
        if _inside(out, event.dir / name):
            raise ValueError(f"the output folder {out} is inside the event's {name}/ folder")
    toolkit = Path(os.path.realpath(toolkit_root()))
    if _inside(out, toolkit) or _inside(toolkit, out):
        raise ValueError(f"the output folder {out} is inside the toolkit ({toolkit}), which is never "
                         "written to; build the bundled events into a temporary folder, e.g. "
                         "--out $(mktemp -d)")
    why = _refusal(out)
    if why:
        raise ValueError(why)


def _check_event(event: Event) -> None:
    if not (event.dir / "event.json").is_file():
        raise ValueError(f"{event.dir} has no event.json: it holds only a bracket, so there is no "
                         "site to build. `event-tools bracket export` writes the bracket as one "
                         "HTML file instead.")
    if (event.dir / "event.json").is_symlink():
        raise ValueError(f"{event.dir / 'event.json'} is a symbolic link; the builder never follows "
                         "links in the event folder: put the file itself there")


def build(event_dir, out_dir=None) -> BuildReport:
    """Build the site of event_dir into out_dir (default: event_dir/docs)."""
    event = load_event(event_dir)
    _check_event(event)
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
             ctx_mod.RULES_DIR, brand.BRAND_DIR]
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


def _stop(signum, frame):
    raise KeyboardInterrupt


def _on_stop_signals(handler) -> dict:
    """Install handler for SIGTERM and SIGHUP; returns the previous handlers. Outside the
    main thread (where Python cannot set handlers) nothing is changed."""
    previous = {}
    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            previous[sig] = signal.signal(sig, handler)
        except (ValueError, OSError):
            pass
    return previous


def serve(event_dir, port: int = 8000, open_browser: bool = True) -> None:
    """Preview the built site locally, rebuilding on change.

    The preview is built into a temporary folder, so it never changes the event's
    docs/ (run `event-tools build` for that) nor a bundled example. It is served on
    127.0.0.1 only. Ctrl+C, SIGTERM and SIGHUP stop it and remove the folder.
    """
    event_dir = Path(event_dir).resolve()
    previous = _on_stop_signals(_stop)
    try:
        with tempfile.TemporaryDirectory(prefix="event-tools-serve-") as tmp:
            out = Path(tmp) / "site"

            def rebuild() -> None:
                report = build(event_dir, out)
                for warning in report.warnings:
                    print(f"warning: {warning}")
                print(f"Built {len(report.pages)} page(s): {report.written} written, "
                      f"{report.removed} removed, {report.unchanged} unchanged.", flush=True)

            rebuild()
            server = ThreadingHTTPServer(("127.0.0.1", port), partial(_QuietHandler, directory=str(out)))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f"http://127.0.0.1:{server.server_address[1]}/index.html"
                print(f"Serving a preview of {event_dir} at {url} (Ctrl+C stops).")
                print("It rebuilds when a file changes; `event-tools build` updates docs/.", flush=True)
                if open_browser:
                    webbrowser.open(url)
                seen = _watched_files(event_dir)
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
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
