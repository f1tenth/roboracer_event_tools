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

An event folder inside the toolkit is refused, as by every command that writes. To try
it on the bundled example, make an event folder from the example first (it copies the
example's `tracks/` too):

```sh
uv run event-tools new /tmp/iros2026 --from iros2026
uv run --group tracks python -m event_tools.tracks.tube_layout /tmp/iros2026
```

This writes `/tmp/iros2026/tracks/tube_layout_17_09_2026_15_55_42.png`: 60 tubes for
432 m of wall, 68 m saved by sharing.

## From a design to a tube layout

1. **Run the track designer** (below) and draw the track over the floor plan. It is a
   program of its own, with its own `pyproject.toml`: it needs Python 3.13 or newer
   and its own dependencies, OpenCV and PyMuPDF among them, which `uv` installs from its
   lock file. From the event folder:

   ```sh
   uv run --project roboracer_event_tools/event_tools/tracks/track_designer \
       python roboracer_event_tools/event_tools/tracks/track_designer/racetrack_designer.py
   ```

2. **Save.** The designer writes three files into the folder it was started from, named
   after the moment of saving: `<dd_mm_YYYY_HH_MM_SS>.png` and `.yaml`, the occupancy
   grid, and `.json`, the design.
3. **Move the three files into `<event>/tracks/generated/`**, e.g.

   ```sh
   mkdir -p tracks/generated
   mv 17_09_2026_15_55_42.png 17_09_2026_15_55_42.yaml 17_09_2026_15_55_42.json tracks/generated/
   ```

   (Started from `tracks/generated/` itself, the designer saves there directly.)
4. **Run `tube_layout`** on the event: with no design named it takes the newest design
   in `tracks/generated/`.

   ```sh
   uv run --project roboracer_event_tools --group tracks python -m event_tools.tracks.tube_layout
   ```

Keep the floor plan in `<event>/tracks/floorplans/`. The design records the floor plan
where it was opened, so on another computer `tube_layout` finds it there by its name.

## The design file

The `.json` the designer saves is one JSON object with the keys `format`, `points`,
`point_widths`, `obstacles`, `closed`, `resolution`, `real_width`, `real_height`,
`left_width`, `right_width`, `boundary_width`, `obstacle_radius`, `background_path`,
`background_page`, `bg_opacity`, `bg_rotation` and `saved_at`. `tube_layout` uses these
of them and ignores the rest:

| Key | Meaning |
|---|---|
| `points` | the track's centre line, `[[x, y], ...]`, in metres, in order around the lap; x runs to the right and y downwards from the top left corner of the space. At least 3 points; for a closed lap the last point repeats the first. |
| `point_widths` | `[[left, right], ...]`, the track's half-widths at each point, in metres; one entry per point |
| `real_width`, `real_height` | the size of the space, in metres |
| `obstacles` | `[[x, y, radius], ...]`, in metres; optional |
| `background_path` | the floor plan image; optional |
| `bg_rotation` | how far the floor plan is turned clockwise under the track, in degrees (0, 90, 180 or 270) |
| `bg_opacity` | the floor plan's opacity in percent (drawn between 15 and 50) |

The bundled example's design,
`examples/iros2026/tracks/generated/17_09_2026_15_55_42.json` (the IROS 2026 track: 80
points, 24 obstacles), shortened:

```json
{
  "format": 1,
  "points": [[32.468, 23.195], [43.192, 23.195], "...", [32.468, 23.195]],
  "point_widths": [[1.0, 1.0], [0.85, 0.85], "..."],
  "obstacles": [[4.941, 0.935, 0.3], "..."],
  "closed": true,
  "real_width": 51.821,
  "real_height": 31.543,
  "background_path": "event/tracks/floorplans/IROS_Floorplan_+_Indianapolis.png",
  "bg_rotation": 90,
  "bg_opacity": 40
}
```

The floor plan is looked for as given, relative to the event folder, relative to the
design file, without a leading `event/` (as the example names it, from the old site
layout), and finally by its file name in `<event>/tracks/floorplans/`. Without one the
picture is drawn on a plain ground. A PDF floor plan cannot be drawn under the tubes;
export the page as an image.

## The track designer

`track_designer/` is a git submodule: the `freehand-drawing-and-editing` branch of
[cedrichld/track_designer](https://github.com/cedrichld/track_designer), pinned to
commit `aafd099`. It is a program of its own, with its own README, dependencies
(`pyproject.toml`, `uv.lock`) and licence (MIT). The toolkit neither imports nor
installs it, and `git submodule update --init --recursive` is what fetches it. Its own
README describes drawing, editing, undo and autosave in detail; in short, it is a Tk
window for drawing a track to scale over a floor plan:

- **Load Floor Plan** takes an image or a page of a PDF; **Rotate** turns it by 90°,
  **BG Opacity** fades it. In **Calibrate** mode, click two points of the plan and give
  their real distance (metres or feet) to set the scale.
- **Draw Track**: click waypoints one at a time, or hold the mouse down and sweep the
  centre line freehand; releasing near the first waypoint closes the lap. The **Detail**
  slider sets how many waypoints the last sweep keeps.
- **Select/Edit**: drag a waypoint to move it, or the handles on the track's edges to
  widen it; **Lock L = R** keeps both sides equal, **Apply to All** copies the selected
  point's widths to every point. Ctrl+Z undoes, Ctrl+Y redoes.
- **Place Obstacle** adds round obstacles of **Obstacle Radius**.
- **Save**, once the lap is closed, writes the three files of step 2: the occupancy grid
  as `.png` (walls and obstacles black, everything else white, at **Resolution** metres
  per cell) with a `.yaml` beside it in the map format of ROS's map server, and the
  design as `.json`. **Open Project…** reopens a saved `.json` to go on working on it.
- The design in progress is also autosaved to `~/.track_designer/autosave.json` every
  few seconds, and offered back ("Restore previous session") when the designer starts.

It needs a display. Never start it from its own folder, which is inside the toolkit:
what it saves would land there.

Its `main.py` is a placeholder; the program is `racetrack_designer.py`.
