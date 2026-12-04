"""Results sheet: generate the .xlsx, read the published sheet, freeze its results.

STUB: comes with work package WP3. The signatures are final.
"""

from __future__ import annotations

from pathlib import Path


def write_sheet(event_dir, out_file=None) -> Path:
    """Write the results sheet (.xlsx) to upload to Google Sheets once; returns its path."""
    raise NotImplementedError("bracket sheet comes with work package WP3")


def freeze(event_dir) -> dict:
    """Copy the published sheet's results into bracket.json; returns the new bracket."""
    raise NotImplementedError("bracket freeze comes with work package WP3")
