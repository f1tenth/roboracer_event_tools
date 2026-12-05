# Track tools

Two optional tools for planning an event's track. Their files live in the event's
`tracks/` folder, which is never published: floor plans in `tracks/floorplans/`, track
designs in `tracks/generated/`, tube layouts in `tracks/` itself.

## `tube_layout`: tubes along the walls

The track's walls are built from 25 ft (7.62 m) tubes. `tube_layout` reads a track
design, lays tubes along both walls, and has two walls share one line of tubes where
they run within 0.5 m of each other and are more than 4 m apart along the lap (two
passes of the track side by side). It prints how much wall there is with and without
sharing, how many tubes that takes (with offcuts reused, and with every run of wall
started from a new tube), and the length of each separate run. It draws the track, its
obstacles and the numbered tubes over the floor plan, and writes the picture to
`<event>/tracks/tube_layout_<design name>.png`. It writes nothing else.

It needs the `tracks` dependency group (matplotlib and scipy), which `uv` installs into
the toolkit's environment on the first run with `--group tracks`.

From an event folder, where the toolkit is the `roboracer_event_tools` submodule:

```sh
uv run --project roboracer_event_tools --group tracks python -m event_tools.tracks.tube_layout
```

From the toolkit's folder, naming the event folder:

```sh
uv run --group tracks python -m event_tools.tracks.tube_layout [event folder] [design.json] [--dpi N]
```

- **event folder**: defaults to the current folder; it must hold an `event.json`.
- **design.json**: defaults to the newest `.json` track design in
  `<event>/tracks/generated/`; any design file can be named instead.
- **`--dpi`**: resolution of the picture, 200 by default.

An event folder inside the toolkit is refused, because using a tool never writes into
the toolkit. To try it on the bundled example, copy the example first:

```sh
cp -r examples/iros2026 /tmp/iros2026
uv run --group tracks python -m event_tools.tracks.tube_layout /tmp/iros2026
```

This writes `/tmp/iros2026/tracks/tube_layout_17_09_2026_15_55_42.png`: 60 tubes for
432 m of wall, 68 m saved by sharing.

### The design file

A JSON object:

| Key | Meaning |
|---|---|
| `points` | the centre line, `[[x, y], ...]` in metres, in order around the lap (x to the right, y downwards); at least 3 points |
| `point_widths` | `[[left, right], ...]`, the track's half-widths at each point, in metres |
| `real_width`, `real_height` | the size of the space, in metres |
| `obstacles` | `[[x, y, radius], ...]`, optional |
| `background_path` | the floor plan image, optional |
| `bg_rotation`, `bg_opacity` | how the floor plan lies under the track: degrees clockwise, and opacity in percent (drawn between 15 and 50) |

Other keys are ignored. The floor plan is looked for as given, relative to the event
folder, relative to the design file, without a leading `event/` (designs made in the
old site layout name `event/tracks/floorplans/...`), and finally by its file name in
`<event>/tracks/floorplans/`. Without one the picture is drawn on a plain ground. A
PDF floor plan cannot be drawn under the tubes; export the page as an image.

## The track designer

`track_designer/` is a git submodule:
[AhmadAmine998/track_designer](https://github.com/AhmadAmine998/track_designer), pinned
to commit `db3b022`. It is a program of its own, with its own README, dependencies
(`pyproject.toml`, `uv.lock`) and licence (MIT). The toolkit neither imports nor
installs it, and `git submodule update --init --recursive` is what fetches it.

It is a Tk window for drawing a track to scale over a floor plan:

- **Load Floor Plan** takes an image or a page of a PDF; **Rotate** turns it by 90°,
  **BG Opacity** fades it. In **Calibrate** mode, click two points of the plan and give
  their real distance (metres or feet) to set the scale.
- **Draw Track**: click the centre line point by point; a click near the first point
  closes the lap. **Left Width** and **Right Width** set the track's half-widths. The
  scroll wheel changes them (Shift: left only, Ctrl: right only): for the points still to
  come, or, in **Select/Edit** mode, at the selected point; **Apply to All** copies the
  selected point's widths to every point.
- **Place Obstacle** adds round obstacles of **Obstacle Radius**.
- **Save**, once the lap is closed, writes the occupancy grid into the folder the
  program was started from: a `<day_month_year_hour_minute_second>.png` (walls and
  obstacles black, everything else white, at **Resolution** metres per cell) and a
  `.yaml` beside it, in the map format of ROS's map server.

It needs Python 3.13 or newer with Tk, and a display. `uv` installs its dependencies
(numpy, opencv-python, pillow, pymupdf, scipy) from its own lock file. Start it from the
event's `tracks/generated/`, so that what it saves lands there; never from its own
folder, which is inside the toolkit. From the event folder:

```sh
cd tracks/generated
uv run --project ../../roboracer_event_tools/event_tools/tracks/track_designer \
    python ../../roboracer_event_tools/event_tools/tracks/track_designer/racetrack_designer.py
```

Its `main.py` is a placeholder; the program is `racetrack_designer.py`.

**The pinned version saves only the occupancy grid**, not the design file (`.json`, with
`points` and `point_widths`) that `tube_layout` reads. The example's design file,
`examples/iros2026/tracks/generated/17_09_2026_15_55_42.json`, was saved by a later
version of the designer. Until the submodule is moved to a version that saves design
files, `tube_layout` works on design files made by that version or written by hand.
