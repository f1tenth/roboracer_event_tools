"""Site banner. STUB: comes with work package WP6. The signature is final."""

from __future__ import annotations

from pathlib import Path


def compose(event_dir, logo_scale: float | None = None) -> Path:
    """Compose images/banner.png of the event; returns its path.

    logo_scale None uses event.banner_logo_scale from event.json.
    """
    raise NotImplementedError("banner comes with work package WP6")
