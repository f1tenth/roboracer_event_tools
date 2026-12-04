"""The two functions the site builder calls, and the standalone export.

STUB: the bracket viewer comes with work package WP3. The signatures are final.
"""

from __future__ import annotations

from pathlib import Path

from ..event.load import Event


def results_block(event: Event) -> str:
    """HTML for the Results page: bracket and standings, scripts and data inlined.

    "" when the event has no bracket.json.
    """
    if event.bracket is None:
        return ""
    return '<div data-compare="skip">The bracket comes with work package WP3.</div>'


def standalone_page(event: Event) -> str | None:
    """All of bracket.html, the full-screen bracket. None when the event has no bracket.json."""
    if event.bracket is None:
        return None
    return ("<!doctype html><title>Bracket</title>"
            '<div data-compare="skip">The bracket comes with work package WP3.</div>\n')


def export(event_dir, out_file) -> Path:
    """Write the bracket as one self-contained HTML file; returns its path."""
    raise NotImplementedError("bracket export comes with work package WP3")
