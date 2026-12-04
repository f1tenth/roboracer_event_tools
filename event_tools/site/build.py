"""Site builder entry points. STUB: the real builder comes with work package WP2.

`build` already has its final signature and writes a one-line index.html, so the
Event Manager can be built against it.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from pathlib import Path

from ..event.load import load_event, placeholders


@dataclass
class BuildReport:
    out_dir: Path
    pages: list[str]            # file names written or kept, e.g. "index.html"
    written: int                # files copied or rewritten
    removed: int                # stale files removed from out_dir
    unchanged: int              # files that already held the right content
    warnings: list[str] = field(default_factory=list)


def build(event_dir, out_dir=None) -> BuildReport:
    """Build the site of event_dir into out_dir (default: event_dir/docs)."""
    event = load_event(event_dir)
    out = Path(out_dir) if out_dir is not None else event.dir / "docs"
    out.mkdir(parents=True, exist_ok=True)
    name = html.escape(f"Roboracer {placeholders(event)['conference']}")
    text = f"<!doctype html><title>{name}</title><p>{name}: the site builder comes with work package WP2.</p>\n"
    index = out / "index.html"
    if index.is_file() and index.read_text(encoding="utf-8") == text:
        written, unchanged = 0, 1
    else:
        index.write_text(text, encoding="utf-8", newline="\n")
        written, unchanged = 1, 0
    return BuildReport(out_dir=out.resolve(), pages=["index.html"], written=written, removed=0,
                       unchanged=unchanged, warnings=["stub builder: only index.html is written"])


def serve(event_dir, port: int = 8000, open_browser: bool = True) -> None:
    """Preview the built site locally, rebuilding on change."""
    raise NotImplementedError("serve comes with work package WP2")
