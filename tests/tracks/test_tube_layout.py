"""tube_layout: runs on a temporary copy of the IROS example and writes its picture there,
never into the toolkit.

Drawing needs the `tracks` dependency group (matplotlib, scipy), which the default test
run does not install; the test that draws is skipped without it:

    uv run --group tracks pytest tests/tracks
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from event_tools.tracks import tube_layout

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "iros2026"
STARTER = REPO / "starter"
DESIGN = "17_09_2026_15_55_42"
FLOOR_PLAN = "IROS_Floorplan_+_Indianapolis.png"


def _needs_the_tracks_group() -> None:
    for name in ("matplotlib", "scipy"):
        pytest.importorskip(name, reason=f"{name} is not installed: drawing needs the tracks group "
                                         "(uv run --group tracks pytest tests/tracks)")


def _snapshot(folder: Path) -> dict[str, tuple[int, int]]:
    """Relative path -> (size, modification time) of every file under folder."""
    return {p.relative_to(folder).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in folder.rglob("*") if p.is_file()}


@pytest.fixture
def example_copy(tmp_path) -> Path:
    return Path(shutil.copytree(EXAMPLE, tmp_path / "iros2026"))


def test_writes_its_picture_into_a_copy_of_the_example(example_copy, tmp_path):
    _needs_the_tracks_group()
    before_example = _snapshot(EXAMPLE)
    before_copy = _snapshot(example_copy)
    done = subprocess.run(
        [sys.executable, "-m", "event_tools.tracks.tube_layout", str(example_copy), "--dpi", "40"],
        cwd=tmp_path, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr
    picture = example_copy / "tracks" / f"tube_layout_{DESIGN}.png"
    assert picture.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    # The newest design was used, its floor plan found although the design names it by
    # its place in the old site layout (event/tracks/floorplans/...).
    assert f"track:  {example_copy / 'tracks' / 'generated' / (DESIGN + '.json')}" in done.stdout
    assert f"floor plan: {FLOOR_PLAN} rotated 90 deg" in done.stdout
    # The same numbers as the old tools/tracks/tube_layout.py gives for this design.
    assert "tubes if offcuts are reused :  57" in done.stdout
    assert "tubes if each run starts new:  60" in done.stdout
    # Only the picture was written, and nothing in the toolkit changed.
    after_copy = _snapshot(example_copy)
    assert set(after_copy) - set(before_copy) == {f"tracks/tube_layout_{DESIGN}.png"}
    assert {k: v for k, v in after_copy.items() if k in before_copy} == before_copy
    assert _snapshot(EXAMPLE) == before_example


POINTER = "event-tools new my-event --from iros2026"


def test_refuses_the_example_in_place(capsys):
    """With the message every command that writes gives (event.load.refuse_inside_toolkit)."""
    before = _snapshot(EXAMPLE)
    assert tube_layout.main([str(EXAMPLE)]) == 1
    err = capsys.readouterr().err
    assert "inside the toolkit" in err and POINTER in err
    assert _snapshot(EXAMPLE) == before
    # The toolkit's own folder, where `uv run` is often started, is refused too.
    with pytest.raises(tube_layout.TrackError, match="inside the toolkit") as info:
        tube_layout.event_folder(REPO)
    assert POINTER in str(info.value)


def test_a_tracks_folder_linked_into_the_toolkit_is_refused(tmp_path):
    event = tmp_path / "event"
    event.mkdir()
    shutil.copy2(STARTER / "event.json", event / "event.json")
    os.symlink(EXAMPLE / "tracks", event / "tracks")
    with pytest.raises(tube_layout.TrackError, match="inside the toolkit") as info:
        tube_layout.picture_path(event, event / "tracks" / "generated" / f"{DESIGN}.json")
    assert POINTER in str(info.value)


def test_the_newest_design_is_used(example_copy):
    generated = example_copy / "tracks" / "generated"
    first = generated / f"{DESIGN}.json"
    later = generated / "later.json"
    shutil.copy2(first, later)
    (generated / "notes.json").write_text('{"not": "a design"}')
    (generated / "broken.json").write_text("{ not json")
    t = first.stat().st_mtime
    os.utime(later, (t + 60, t + 60))
    os.utime(generated / "notes.json", (t + 120, t + 120))
    os.utime(generated / "broken.json", (t + 120, t + 120))
    assert tube_layout.designs(example_copy) == [first, later]
    assert tube_layout.newest_design(example_copy) == later
    assert tube_layout.picture_path(example_copy, later) == example_copy / "tracks" / "tube_layout_later.png"


def test_the_floor_plan_is_found(example_copy):
    design_path = example_copy / "tracks" / "generated" / f"{DESIGN}.json"
    design = tube_layout.read_design(design_path)
    plan = example_copy / "tracks" / "floorplans" / FLOOR_PLAN
    assert design["background_path"] == f"event/tracks/floorplans/{FLOOR_PLAN}"   # the old layout
    assert tube_layout.find_floor_plan(design, design_path, example_copy) == plan
    for given in (f"tracks/floorplans/{FLOOR_PLAN}", f"../floorplans/{FLOOR_PLAN}", str(plan),
                  f"/somewhere/else/{FLOOR_PLAN}"):
        assert tube_layout.find_floor_plan({"background_path": given}, design_path, example_copy) == plan, given
    assert tube_layout.find_floor_plan({"background_path": "missing.png"}, design_path, example_copy) is None
    assert tube_layout.find_floor_plan({}, design_path, example_copy) is None


def test_clear_errors(tmp_path, capsys):
    starter = Path(shutil.copytree(STARTER, tmp_path / "starter"))
    with pytest.raises(tube_layout.TrackError, match="no track design in"):
        tube_layout.run(starter)
    not_a_design = tmp_path / "x.json"
    not_a_design.write_text(json.dumps({"teams": []}))
    with pytest.raises(tube_layout.TrackError, match="not a track design"):
        tube_layout.run(starter, not_a_design)
    short = tmp_path / "short.json"
    short.write_text(json.dumps({"points": [[0, 0], [1, 1]], "point_widths": [[1, 1], [1, 1]],
                                 "real_width": 10, "real_height": 10}))
    with pytest.raises(tube_layout.TrackError, match="at least 3 points"):
        tube_layout.run(starter, short)
    assert not (starter / "tracks").exists()          # nothing was written
    assert tube_layout.main([str(tmp_path)]) == 1     # not an event folder
    assert "not an event folder" in capsys.readouterr().err
