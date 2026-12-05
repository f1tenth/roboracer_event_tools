"""Tube layout: lay 25 ft tubes along the walls of a track design.

Where two walls of different parts of the lap run within half a metre of each other,
they share one line of tubes. The tool prints how much wall there is to build and how
many tubes it takes, and draws the tubes, numbered, over the design's floor plan:

    uv run --group tracks python -m event_tools.tracks.tube_layout [event folder] [design.json]

The event folder defaults to the current directory. The design defaults to the newest
`.json` track design in `<event>/tracks/generated/`. The picture is written to
`<event>/tracks/tube_layout_<design name>.png`, and nothing else is written.

An event folder inside the toolkit (such as the bundled example) is refused, because
using a tool never writes into the toolkit: run it on a copy in a temporary folder.

A design file is a JSON object, as the track designer saves it:

    points          [[x, y], ...]  the centre line in metres, in order around the lap
    point_widths    [[left, right], ...]  half-widths of the track at each point, metres
    real_width, real_height   size of the space in metres (x runs right, y runs down)
    obstacles       [[x, y, radius], ...]  optional
    background_path the floor plan image, optional; bg_rotation (degrees clockwise) and
                    bg_opacity (percent) say how it lies under the track

The floor plan is looked for as given, relative to the event folder, relative to the
design file, without a leading `event/` (designs made with the old site layout), and
by its file name in `<event>/tracks/floorplans/`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ..event.load import EVENT_FILE, toolkit_root

TUBE_M = 25.0 * 0.3048      # one tube: 25 ft = 7.62 m
GAP = 0.50                  # two walls this close share one line of tubes ...
MIN_SEP = 4.0               # ... when they are more than this far apart along the lap (m)
SAMPLES = 6000              # points along the centre line
DPI = 200                   # resolution of the picture

GENERATED_DIR = "tracks/generated"     # where the designs are looked for
OUT_DIR = "tracks"                     # where the picture goes
FLOORPLANS_DIR = "tracks/floorplans"
PICTURE_PREFIX = "tube_layout_"

USAGE_HINT = "uv run --group tracks python -m event_tools.tracks.tube_layout [event folder] [design.json]"


class TrackError(Exception):
    """The event folder or the design cannot be used; the message says why."""


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


# ---------------------------------------------------------------------------
# The event folder, the design and its floor plan
# ---------------------------------------------------------------------------

def event_folder(event_dir) -> Path:
    """The event folder, checked: a folder with an event.json, not inside the toolkit."""
    d = Path(os.path.realpath(event_dir if event_dir is not None else Path.cwd()))
    toolkit = Path(os.path.realpath(toolkit_root()))
    if _inside(d, toolkit):
        if (d / EVENT_FILE).is_file():
            source = d
            why = (f"{d} is inside the toolkit ({toolkit}), which using a tool never writes to. "
                   "Run on a copy in a temporary folder instead")
        else:   # most likely started in the toolkit's folder without naming an event folder
            source = toolkit / "examples" / "iros2026"
            why = (f"{d} is not an event folder but part of the toolkit, which using a tool never "
                   "writes to: name the event folder as the first argument. To try the bundled "
                   "example, run on a copy of it in a temporary folder")
        copy = Path(tempfile.gettempdir()) / source.name
        raise TrackError(f"{why}, e.g.\n"
                         f"  cp -r {source} {copy}\n"
                         f"  uv run --group tracks python -m event_tools.tracks.tube_layout {copy}")
    if not d.is_dir():
        raise TrackError(f"{d} is not a folder")
    if not (d / EVENT_FILE).is_file():
        raise TrackError(f"{d} is not an event folder: it has no {EVENT_FILE}. The first argument "
                         f"is the event folder, the second the design: {USAGE_HINT}")
    return d


def _holds_a_track(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return False
    return isinstance(data, dict) and "points" in data


def designs(event_dir: Path) -> list[Path]:
    """The track designs in <event>/tracks/generated/, oldest first."""
    folder = Path(event_dir) / GENERATED_DIR
    if not folder.is_dir():
        return []
    found = [p for p in folder.glob("*.json")
             if p.is_file() and not p.name.startswith(".") and _holds_a_track(p)]
    return sorted(found, key=lambda p: (p.stat().st_mtime, p.name))


def newest_design(event_dir: Path) -> Path:
    found = designs(event_dir)
    if not found:
        raise TrackError(f"no track design in {Path(event_dir) / GENERATED_DIR}: save one there with "
                         "the track designer, or name a design file as the second argument")
    return found[-1]


def _number(value, what: str, where: Path) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TrackError(f"{where}: {what} must be a number")
    return float(value)


def _refuse_constant(token: str):
    raise ValueError(f"{token} is not a number JSON allows")


def read_design(path) -> dict:
    """The design at path, checked enough that laying the tubes cannot fail on its shape."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"), parse_constant=_refuse_constant)
    except FileNotFoundError:
        raise TrackError(f"{path}: no such file") from None
    except OSError as e:
        raise TrackError(f"{path}: cannot read it ({e.strerror or e})") from None
    except (UnicodeDecodeError, ValueError) as e:
        raise TrackError(f"{path}: not valid JSON ({e})") from None
    if not isinstance(data, dict) or "points" not in data:
        raise TrackError(f'{path}: not a track design (it has no "points")')

    def pairs(key: str, size: int) -> list:
        value = data.get(key)
        if not isinstance(value, list) or not all(
                isinstance(p, list) and len(p) == size and all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) for v in p)
                for p in value):
            raise TrackError(f"{path}: {key} must be a list of [{', '.join(['number'] * size)}]")
        return value

    points = pairs("points", 2)
    if len(points) < 3:
        raise TrackError(f"{path}: a track needs at least 3 points, it has {len(points)}")
    widths = pairs("point_widths", 2)
    if len(widths) != len(points):
        raise TrackError(f"{path}: point_widths has {len(widths)} entries for {len(points)} points")
    data["obstacles"] = pairs("obstacles", 3) if data.get("obstacles") is not None else []
    for key in ("real_width", "real_height"):
        if _number(data.get(key), key, path) <= 0:
            raise TrackError(f"{path}: {key} must be more than 0")
    return data


def find_floor_plan(design: dict, design_path: Path, event_dir: Path) -> Path | None:
    """The floor plan image the design names, wherever it is found, or None."""
    given = str(design.get("background_path") or "").strip()
    if not given:
        return None
    p = Path(given)
    candidates = [p] if p.is_absolute() else [Path(event_dir) / p, Path(design_path).parent / p]
    if not p.is_absolute() and p.parts[:1] == ("event",) and len(p.parts) > 1:
        candidates.append(Path(event_dir).joinpath(*p.parts[1:]))   # the old site layout
    candidates.append(Path(event_dir) / FLOORPLANS_DIR / p.name)
    return next((Path(os.path.normpath(c)) for c in candidates if c.is_file()), None)


# ---------------------------------------------------------------------------
# Laying the tubes
# ---------------------------------------------------------------------------

@dataclass
class Layout:
    x: object               # centre line (numpy arrays)
    y: object
    left: object            # the two walls, [[x, y], ...]
    right: object
    runs: list              # continuous runs of wall to build
    run_lengths: list[float]
    tubes: list             # each run cut into tube lengths
    both_walls: float       # metres of wall if nothing were shared
    build_len: float        # metres of wall after sharing
    full: int               # tubes used whole
    partial: int            # tubes cut short
    offcut: float           # metres cut off the partial tubes


def _length(p) -> float:
    import numpy as np
    return float(np.hypot(*np.diff(p, axis=0).T).sum())


def _cut(p, step: float) -> list:
    """Split a polyline into pieces of `step` metres (the last piece may be shorter)."""
    import numpy as np
    seg = np.hypot(*np.diff(p, axis=0).T)
    cum = np.concatenate([[0], np.cumsum(seg)])

    def at(dist):
        k = int(np.clip(np.searchsorted(cum, dist) - 1, 0, len(seg) - 1))
        f = (dist - cum[k]) / max(seg[k], 1e-9)
        return p[k] + (p[k + 1] - p[k]) * f

    out, start = [], 0.0
    while start < cum[-1] - 1e-9:
        end = min(start + step, cum[-1])
        piece = p[(cum >= start) & (cum <= end)]
        out.append(np.vstack([at(start), piece, at(end)]) if len(piece) else np.vstack([at(start), at(end)]))
        start = end
    return out


def lay_tubes(design: dict) -> Layout:
    """Where the tubes go: the walls of the design, shared where two passes touch."""
    import numpy as np
    from scipy.interpolate import Akima1DInterpolator

    pts = np.array(design["points"], float)
    pw = np.array(design["point_widths"], float)
    t_pts = np.linspace(0, 1, len(pts))
    t = np.linspace(0, 1, SAMPLES)
    x = Akima1DInterpolator(t_pts, pts[:, 0])(t)
    y = Akima1DInterpolator(t_pts, pts[:, 1])(t)
    lw = np.interp(t, t_pts, pw[:, 0])
    rw = np.interp(t, t_pts, pw[:, 1])
    s = np.concatenate([[0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
    total_s = s[-1]

    dx, dy = np.gradient(x), np.gradient(y)
    nn = np.hypot(dx, dy)
    nn[nn == 0] = 1e-9
    dx, dy = dx / nn, dy / nn
    left = np.column_stack([x - dy * lw, y + dx * lw])
    right = np.column_stack([x + dy * rw, y - dx * rw])

    walls = np.vstack([left, right])
    wall_s = np.concatenate([s, s])
    wall_id = np.concatenate([np.zeros(len(left), int), np.ones(len(right), int)])

    # Keep one line where two passes touch. Greedy: walk every wall sample and skip it
    # when a sample already kept, from a different part of the lap, is within GAP. A
    # grid of GAP-sized cells keeps this linear.
    grid: dict = {}
    keep = np.zeros(len(walls), bool)
    for i, (px, py) in enumerate(walls):
        cx, cy = int(px / GAP), int(py / GAP)
        covered = False
        for a in (cx - 1, cx, cx + 1):
            for b in (cy - 1, cy, cy + 1):
                for j in grid.get((a, b), ()):
                    ds = abs(wall_s[i] - wall_s[j])
                    ds = min(ds, total_s - ds)
                    if ds > MIN_SEP and np.hypot(px - walls[j][0], py - walls[j][1]) < GAP:
                        covered = True
                        break
                if covered:
                    break
            if covered:
                break
        if not covered:
            keep[i] = True
            grid.setdefault((cx, cy), []).append(i)

    # The kept samples become continuous runs of wall to build.
    runs = []
    for wid in (0, 1):
        idx = np.flatnonzero(keep & (wall_id == wid))
        if len(idx) == 0:
            continue
        for part in np.split(idx, np.flatnonzero(np.diff(idx) != 1) + 1):
            if len(part) >= 2:
                r = walls[part]
                if _length(r) >= 0.5:       # slivers are noise of the sharing, not wall
                    runs.append(r)

    tubes = [tube for r in runs for tube in _cut(r, TUBE_M)]
    short = [_length(tb) for tb in tubes if _length(tb) <= TUBE_M - 0.05]
    return Layout(
        x=x, y=y, left=left, right=right, runs=runs,
        run_lengths=[_length(r) for r in runs],
        tubes=tubes,
        both_walls=_length(left) + _length(right),
        build_len=sum(_length(r) for r in runs),
        full=len(tubes) - len(short),
        partial=len(short),
        offcut=sum(TUBE_M - n for n in short),
    )


def summary(lay: Layout) -> list[str]:
    """The totals, as printed."""
    import math
    saved = lay.both_walls - lay.build_len
    lines = [
        f"walls if nothing shared     {lay.both_walls:7.1f} m  ->{lay.both_walls / TUBE_M:6.1f} tube lengths",
        f"wall to build after sharing {lay.build_len:7.1f} m  ->{lay.build_len / TUBE_M:6.1f} tube lengths",
        f"saved by sharing            {saved:7.1f} m  ({saved / lay.both_walls * 100 if lay.both_walls else 0:.0f}%)",
        "",
    ]
    if lay.run_lengths:
        lines.append(f"separate wall runs: {len(lay.runs)}  (lengths {min(lay.run_lengths):.1f}.."
                     f"{max(lay.run_lengths):.1f} m)")
    lines += [
        f"tubes if offcuts are reused : {math.ceil(lay.build_len / TUBE_M):3d}",
        f"tubes if each run starts new: {len(lay.tubes):3d}  ({lay.full} full, {lay.partial} part-used, "
        f"{lay.offcut:.1f} m offcut)",
        "",
        "per wall run:",
    ]
    for i, n in enumerate(sorted(lay.run_lengths, reverse=True), 1):
        lines.append(f"  run {i:2d}: {n:6.1f} m -> {math.ceil(n / TUBE_M):2d} tubes ({n / TUBE_M:.2f} lengths)")
    return lines


# ---------------------------------------------------------------------------
# The picture
# ---------------------------------------------------------------------------

def _ribbon(p, w: float = 0.26):
    """A thin band following the polyline: a rectangle where the wall is straight."""
    import numpy as np
    q = np.asarray(p, float)
    dxx, dyy = np.gradient(q[:, 0]), np.gradient(q[:, 1])
    m = np.hypot(dxx, dyy)
    m[m == 0] = 1e-9
    dxx, dyy = dxx / m, dyy / m
    a = np.column_stack([q[:, 0] - dyy * w / 2, q[:, 1] + dxx * w / 2])
    b = np.column_stack([q[:, 0] + dyy * w / 2, q[:, 1] - dxx * w / 2])
    return np.vstack([a, b[::-1]])


def draw(design: dict, lay: Layout, floor_plan: Path | None, out: Path, dpi: int = DPI,
         echo=print) -> None:
    """Write the picture of the layout to out (PNG), replacing it in one step."""
    import numpy as np
    from matplotlib.figure import Figure
    from matplotlib.patches import Circle
    from matplotlib.patches import Polygon as MplPolygon

    rw, rh = float(design["real_width"]), float(design["real_height"])
    fig = Figure(figsize=(rw / 2.6, rh / 2.6), dpi=dpi)
    ax = fig.add_subplot()

    if floor_plan is None:
        echo("no floor plan: the design names none that exists")
    else:
        try:
            from PIL import Image
            bg = Image.open(floor_plan).convert("RGB")
            # The designer stores how the plan was turned under the track; match it,
            # then stretch it over the space as the designer's canvas does.
            rot = int(design.get("bg_rotation", 0) or 0) % 360
            if rot:
                bg = bg.rotate(-rot, expand=True)     # PIL turns counter-clockwise
            opacity = design.get("bg_opacity", 40)
            opacity = 40 if isinstance(opacity, bool) or not isinstance(opacity, (int, float)) else opacity
            ax.imshow(bg, extent=[0, rw, rh, 0], zorder=0, alpha=max(0.15, min(0.5, opacity / 100.0)))
            echo(f"floor plan: {floor_plan.name} rotated {rot} deg")
        except Exception as e:  # noqa: BLE001  a picture without the plan is still useful
            echo(f"no floor plan: {floor_plan.name} could not be drawn ({e})")

    surface = np.vstack([lay.left, lay.right[::-1]])
    ax.add_patch(MplPolygon(surface, closed=True, facecolor="#e9edf2", edgecolor="none",
                            alpha=0.85, zorder=1))
    ax.plot(lay.x, lay.y, color="#9aa6b2", lw=0.7, ls=(0, (6, 4)), zorder=2)
    for ox, oy, r in design["obstacles"]:
        ax.add_patch(Circle((ox, oy), r, facecolor="#8a94a0", edgecolor="#333", lw=0.5,
                            alpha=0.9, zorder=3))
    for k, tb in enumerate(lay.tubes):
        ax.add_patch(MplPolygon(_ribbon(tb), closed=True, facecolor="#ffd21e", alpha=0.45,
                                edgecolor="black", lw=0.8, zorder=4))
        mid = tb[len(tb) // 2]
        ax.annotate(str(k + 1), (float(mid[0]), float(mid[1])), fontsize=5.0, ha="center",
                    va="center", color="#222", zorder=5,
                    bbox=dict(boxstyle="round,pad=0.10", fc="white", ec="none", alpha=0.65))

    ax.set_xlim(0, rw)
    ax.set_ylim(rh, 0)
    ax.set_aspect("equal")
    ax.set_xlabel("metres")
    ax.set_ylabel("metres")
    ax.set_title(f"Tube layout — {len(lay.tubes)} tubes of 25 ft  ({lay.build_len:.0f} m of wall, "
                 f"{lay.both_walls - lay.build_len:.0f} m saved by sharing)", fontsize=9)
    ax.grid(alpha=0.15, lw=0.4)
    fig.tight_layout()

    fd, tmp = tempfile.mkstemp(dir=out.parent, prefix=f".{out.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            fig.savefig(f, format="png", bbox_inches="tight")
        os.chmod(tmp, 0o644)
        os.replace(tmp, out)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------

@dataclass
class Result:
    design: Path
    floor_plan: Path | None
    picture: Path
    layout: Layout


def picture_path(event_dir: Path, design_path: Path) -> Path:
    """<event>/tracks/tube_layout_<design name>.png, checked to lie outside the toolkit."""
    folder = Path(event_dir) / OUT_DIR
    real = Path(os.path.realpath(folder))
    toolkit = Path(os.path.realpath(toolkit_root()))
    if _inside(real, toolkit):
        raise TrackError(f"{folder} leads into the toolkit ({real}), which using a tool never writes to")
    if folder.exists() and not folder.is_dir():
        raise TrackError(f"{folder} is not a folder")
    return folder / f"{PICTURE_PREFIX}{Path(design_path).stem}.png"


def run(event_dir=None, design=None, *, dpi: int = DPI, echo=print) -> Result:
    """Lay the tubes for a design of the event and write the picture into <event>/tracks/.

    design: a path (relative to the current directory), or None for the newest design in
    <event>/tracks/generated/. Raises TrackError when something cannot be used.
    """
    d = event_folder(event_dir)
    design_path = Path(os.path.abspath(design)) if design is not None else newest_design(d)
    data = read_design(design_path)
    out = picture_path(d, design_path)
    import matplotlib  # noqa: F401  fail here, before any output, without the tracks group
    import scipy  # noqa: F401
    echo(f"track:  {design_path}")
    plan = find_floor_plan(data, design_path, d)
    lay = lay_tubes(data)
    for line in summary(lay):
        echo(line)
    out.parent.mkdir(parents=True, exist_ok=True)
    draw(data, lay, plan, out, dpi=dpi, echo=echo)
    echo(f"\nwrote {out}")
    return Result(design=design_path, floor_plan=plan, picture=out, layout=lay)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m event_tools.tracks.tube_layout",
        description="Lay 25 ft tubes along the walls of a track design and draw them over the "
                    "floor plan. The picture goes to <event>/tracks/tube_layout_<design name>.png.")
    parser.add_argument("event", nargs="?", help="event folder (default: current directory)")
    parser.add_argument("design", nargs="?",
                        help="track design (.json); default: the newest in <event>/tracks/generated/")
    parser.add_argument("--dpi", type=int, default=DPI, help=f"resolution of the picture (default: {DPI})")
    args = parser.parse_args(argv)
    if args.dpi < 10 or args.dpi > 1200:
        parser.error("--dpi must be from 10 to 1200")
    try:
        run(args.event, args.design, dpi=args.dpi)
    except TrackError as e:
        print(f"tube_layout: {e}", file=sys.stderr)
        return 1
    except ModuleNotFoundError as e:
        if e.name in ("numpy", "scipy", "matplotlib"):
            print(f"tube_layout: {e.name} is not installed; the track tools need the tracks group: "
                  f"{USAGE_HINT}", file=sys.stderr)
            return 1
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
