# roboracer_event_tools

Tools for running a RoboRacer race at a conference. Each event lives in a small
repository of its own that holds only the event's files and its built website; this
toolkit is a git submodule of it, pinned to one commit.

| Tool | What it does |
|---|---|
| **Site builder** | Turns the event folder into the event's website, a static site in `docs/`: home, timeline, schedule, race resources, registration, results, photos, rules, and the event's own pages such as the FAQ. Every address is relative, so the site opens from disk and works at any web address. |
| **Event Manager** | A web page served on your own computer for everything the event sets: conference and venue, dates, timeline, registration, home page, results page, certification of the teams from the Google Form exports, the practice schedule, the bracket set-up, and building and previewing the site. |
| **Bracket** | The multi-car double-elimination bracket and the standings, on the Results page and full screen in `bracket.html` for screens at the venue. During the races, officials type each heat's finishing order into a Google Sheet; the pages read it about once a minute, with no rebuild and no republishing. Afterwards the results are frozen into the event's files. With no website, `event-tools bracket export` writes the bracket as one HTML file. |
| **Track tools** | The track designer draws the track over the venue's floor plan and saves it; `tube_layout` lays the 25 ft tubes along the walls of that design and counts them. |

## Three rules

1. **The event folder is the contract.** Every tool reads and writes files in the event
   folder, and the tools exchange event data in no other way. You can always read,
   edit and commit those files yourself.
2. **Using the toolkit never changes it.** Building, managing or scoring an event leaves
   the toolkit's `git status` clean. Every command that writes refuses a folder or file
   inside the toolkit and points to `event-tools new my-event --from iros2026`; commands
   that only read (`check`, `serve`, `build --out` into another folder) also work on the
   bundled example in place.
3. **Each tool works on its own.** The site builder needs only `event.json`. The bracket
   needs only `teams.json` and `bracket.json`.

## Requirements

- [uv](https://docs.astral.sh/uv/). It fetches Python (3.11 or newer) and every
  dependency itself the first time a command runs; nothing else needs installing.
- git, for the event repository.
- A GitHub account, to publish the site with GitHub Pages.

Tested on Linux. The Windows wrapper (`event-tools.cmd`) is written but has not been run.

## Quick start

The toolkit has no public address yet; `<toolkit-repo-url>` stands for it below.

**1. Make the event repository, with the toolkit as a submodule.**

```sh
mkdir my-event && cd my-event && git init
git submodule add <toolkit-repo-url> roboracer_event_tools
git submodule update --init --recursive
```

`my-event` is any name you like (the IV 2027 event is `iv2027_race`). The submodule pins
the toolkit to one commit, so the event's site does not change until you update it. The
last command fetches the toolkit's own submodules: the general rules shown on the Rules
page and the track designer.

**2. Fill it with the starter.**

```sh
uv run --project roboracer_event_tools event-tools new .
```

`event-tools new` takes an empty folder, or one that holds only what step 1 made
(`.git`, `.gitmodules` and the `roboracer_event_tools` submodule), and leaves that as it
is. It adds the starter: `event.json` with placeholder values, an empty `teams.json` and
`schedule.csv`, `pages/` with a competition-rules page and an FAQ, a hero photo in
`images/`, the two wrappers, a `.gitignore` that keeps `private/` out of git, and a
`README.md` for the event's repository. The first run sets up Python and the
dependencies in `roboracer_event_tools/.venv`, which the toolkit's git ignores.

**3. Fill in the event.**

```sh
./event-tools manage
```

`event-tools` is one of the two wrappers step 2 added (on Windows: `event-tools.cmd`).
Each runs `uv run --project roboracer_event_tools event-tools` inside the event folder,
so every command acts on this event, and relative paths you give it are relative to the
event folder. `manage` opens the Event Manager in your browser. Work through the
sections from the top: Event, Dates, Timeline, Registration, Home, and so on; each
section has its own Save button. Ctrl+C in the terminal stops the manager. Everything
it edits is a plain file of the event folder, described in
[docs/event-format.md](docs/event-format.md), so editing the files by hand works too.
`./event-tools check` validates every file of the event and lists any problem.

**4. Build the site.**

```sh
./event-tools build
```

The site is written into `docs/`. Open `docs/index.html` in a browser to look at it,
or run `./event-tools serve` for a preview at <http://127.0.0.1:8000> that rebuilds
when a file changes. Building publishes nothing.

**5. Publish it with GitHub Pages.**

Create an empty repository on GitHub (no README, licence or `.gitignore`) and push the
event to it:

```sh
git add .
git commit -m "Event site"
git branch -M main
git remote add origin <event-repo-url>
git push -u origin main
```

Then, on GitHub, open **Settings > Pages > Build and deployment**: Source **Deploy from a
branch**, branch **main**, folder **/docs**, **Save**. After a minute or two the site is at
`https://<owner>.github.io/<repository>/`.

For a custom domain, set it in the Event Manager (Event > Domain, `event.domain` in
`event.json`), build, commit and push: the build writes `docs/CNAME`. Enter the same
domain under **Settings > Pages > Custom domain**, and at your DNS provider point it at
GitHub Pages (a `CNAME` record to `<owner>.github.io`). Set the domain in `event.json`,
not only on GitHub: GitHub would add a `docs/CNAME` of its own, which the next build
removes, because `docs/` holds exactly what the build makes.

GitHub Pages fetches the repository's submodules, theirs included, when it publishes
from a branch, and can fetch only public ones over `https://`: the toolkit's address
must be one.

From then on, every change is: edit, `./event-tools build`, commit, push.

## Race day

1. **Set up the bracket** in the Event Manager's Bracket section: the teams in seed
   order, the format, the structure and the timing.
2. **Make the results sheet** there (or `./event-tools bracket sheet`), upload it to
   Google Sheets, share it as "anyone with the link can view", and paste its link into
   the Bracket section. Build, commit, push.
3. **During the races** the officials fill in the sheet; the Results page and
   `bracket.html` pick the results up within about a minute. Adding `?check` to the
   page's address shows the organizer's check of every row.
4. **After the event**, freeze the results into `bracket.json`, build, commit, push.

[docs/race-day.md](docs/race-day.md) has every step and what to do when something goes
wrong; [docs/officials.md](docs/officials.md) is a one-page sheet to print for the
officials.

## Planning the track

1. **Run the track designer**, a program of its own in the toolkit's submodule
   `event_tools/tracks/track_designer/`, with its own `pyproject.toml`: it needs Python
   3.13 or newer and its own dependencies, OpenCV and PyMuPDF among them, which `uv`
   installs. From the event folder:

   ```sh
   uv run --project roboracer_event_tools/event_tools/tracks/track_designer \
       python roboracer_event_tools/event_tools/tracks/track_designer/racetrack_designer.py
   ```

2. **Draw the track over the floor plan and save.** The designer writes
   `<dd_mm_YYYY_HH_MM_SS>.png`, `.yaml` (the occupancy grid) and `.json` (the design)
   into the folder it was started from. It also autosaves, and **Open Project…** reopens
   a saved design.
3. **Move the three files into `tracks/generated/`** of the event.
4. **Run `tube_layout`**, which lays the 25 ft tubes along the newest design there:

   ```sh
   uv run --project roboracer_event_tools --group tracks python -m event_tools.tracks.tube_layout
   ```

[event_tools/tracks/README.md](event_tools/tracks/README.md) has the details and the
design file's format.

## Updating the toolkit later

```sh
git submodule update --remote roboracer_event_tools
git -C roboracer_event_tools submodule update --init --recursive
./event-tools check
./event-tools build
git add roboracer_event_tools docs
git commit -m "Update the toolkit"
git push
```

The first line moves the toolkit to the newest commit of its main branch; the second
brings the toolkit's own submodules (the rules among them) to the commits that toolkit
version pins. To pick a particular version instead of the newest, replace the first
line with `git -C roboracer_event_tools checkout <commit>`. Read the toolkit's commit
messages first: a new version can change how the site looks, and the general rules the
Rules page shows.

Someone else working on the event clones it with
`git clone --recurse-submodules <event-repo-url>`, and after a pull that moved the
toolkit runs `git submodule update --init --recursive`. If the rules submodule was never
fetched (a clone without `--recursive`), `event-tools build` checks it out itself at the
pinned commit; offline, it warns that the Rules page shows only a link to the rules.

## Organizers of a past race

Most organizers come back from race to race. `event-tools import-organizers` copies the
organizers of a past race into this event, with their photos (into
`images/organizers/`), after those already listed:

```sh
./event-tools import-organizers iv2027_race --except Mattia --except Kieran
```

The past race is a GitHub repository (`iv2027_race` for one of f1tenth's,
`f1tenth/iv2027_race`, or its address; a private one needs your git credentials, e.g.
`gh auth login` then `gh auth setup-git`) or a folder. It reads an event folder of this
toolkit, the old site layout (`event/event_config.json`) and the older Jekyll sites
(IROS 2026 and before, whose organizers are in `index.html` or `index.md`).
`--except NAME` leaves someone out, `--only NAME` keeps just some (a full name, or a
first or last name, any case; both repeat), `--dry-run` lists who would come and changes
nothing. People already listed are skipped, so running it twice adds nobody twice.
Reorder or edit them afterwards in the Event Manager (Home > Organizers).

## Converting an event from the old site layout

Before this toolkit, each event's site was a copy of the whole previous site, with the
event in its `event/` folder (`event_config.json`, `snippets/`, `gallery.yml`, the
pages, the Google Form exports). `event-tools convert` turns that folder into an event
folder. It writes into a folder that has no `event.json` yet, which may be a new
repository that already holds the submodule:

```sh
mkdir my-event && cd my-event
git init
git submodule add <toolkit-repo-url> roboracer_event_tools
git submodule update --init --recursive
uv run --project roboracer_event_tools event-tools convert <old repository>/event .
./event-tools check
```

Every setting of `event_config.json` is carried over or listed as dropped (a setting
the converter does not know stops it before it writes anything). The snippets become
settings, `gallery.yml` becomes `gallery.json`, pages, `images/`, `maps/` and `tracks/`
are copied, the form exports, emails and certification state go to `private/`, and
`teams.json` gets the certified teams, names only. Read the notes it prints. In
particular, the old banner had the logos composed into it: replace `images/banner.png`
with the plain photo, as `images/banner.jpg`. Then build and publish as in steps 4
and 5 of the quick start.

## Commands

| Command | Does |
|---|---|
| `event-tools new <folder> [--from <example>]` | copies the starter, or an example, into a new folder: an empty one, or a new event repository holding only the toolkit submodule |
| `event-tools convert <old event folder or event_config.json> <folder>` | turns an event in the old site layout into an event folder |
| `event-tools import-organizers <past race> [folder] [--except NAME] [--only NAME] [--dry-run]` | copies the organizers of a past race (a GitHub repository or a folder), with their photos, into this event |
| `event-tools manage [--port N] [--no-browser]` | starts the Event Manager on 127.0.0.1 and opens the browser |
| `event-tools build [--out <folder>]` | builds the site into `docs/` |
| `event-tools serve [--port N] [--no-browser]` | previews the site on 127.0.0.1 (port 8000), rebuilding on change; it builds into a temporary folder and leaves `docs/` alone |
| `event-tools check` | validates the event folder and lists every problem |
| `event-tools bracket sheet [--out <file>]` | writes the results sheet (`results_sheet.xlsx`) to upload to Google Sheets once |
| `event-tools bracket freeze` | reads the sheet one last time and stores its results in `bracket.json` |
| `event-tools bracket export [--out <file>]` | writes the bracket as one self-contained HTML file (default: `bracket.html` in the current folder) |
| `event-tools bracket serve [--port N] [--host H] [--no-browser]` | shows the full-screen bracket at <http://127.0.0.1:8000>, where it can read the live results sheet (a `bracket.html` opened as a file cannot); `--host 0.0.0.0` lets phones on the same network watch |
| `uv run --group tracks python -m event_tools.tracks.tube_layout [folder] [design.json]` | lays the tubes along a track design ([event_tools/tracks/README.md](event_tools/tracks/README.md)) |

Every `event-tools` command except `new` and `convert` takes the event folder as an
optional argument (after the past race for `import-organizers`) and defaults to the
current folder; through the wrappers that is the
event. `event-tools <command> -h` shows a command's options.

## Examples

`examples/iros2026/` is the IROS 2026 race, the 31st RoboRacer race, as an event folder
with public data only: settings, teams, schedule, the bracket with its final results,
the photo gallery, pages, maps and a track design. Use it through a copy, from the
toolkit's folder:

```sh
uv run event-tools new /tmp/iros2026 --from iros2026
uv run event-tools manage /tmp/iros2026
uv run event-tools build examples/iros2026 --out "$(mktemp -d)"
```

The first line copies it (without its domain, so a copy never publishes under the
real address); the second opens the copy in the Event Manager; the third builds the
example itself into a temporary folder. Every command that would write into
`examples/iros2026` itself refuses and points to the first line; commands that only
read, like the third, work on it in place.

`starter/` is the blank event that `event-tools new` copies.

## Documentation

| Document | For |
|---|---|
| [docs/event-format.md](docs/event-format.md) | every file of an event folder and every setting of `event.json` (generated from the schema) |
| [docs/race-day.md](docs/race-day.md) | the organizer: the results sheet, live results, the check view, freezing |
| [docs/officials.md](docs/officials.md) | the race officials: filling in the results sheet, one page to print |
| [docs/design.md](docs/design.md) | how the toolkit is built, and why |
| [event_tools/tracks/README.md](event_tools/tracks/README.md) | the track designer and `tube_layout` |
| [event_tools/manager/sections/README.md](event_tools/manager/sections/README.md) | writing a section of the Event Manager |
| [event_tools/brand/README.md](event_tools/brand/README.md) | the RoboRacer colours, fonts and logo, and where each comes from |

## Working on the toolkit

```sh
uv run pytest
uv run --group tracks pytest tests/tracks
```

The tests build the bundled events into temporary folders, so the toolkit stays
clean. Tests that drive headless Chrome (the bracket engine and viewer, parts of the
Event Manager) are skipped when Chrome is not installed, and the test that draws a
tube layout is skipped without the `tracks` group. `docs/event-format.md` is generated
from `event_tools/event/schema.py`: after changing a setting, run
`uv run python -m event_tools.event.schema`.

## Material from others

| What | Where | Licence |
|---|---|---|
| Fonts Space Grotesk, Manrope and JetBrains Mono | `event_tools/brand/fonts/`, copied into every built site | SIL Open Font License 1.1; each licence text ships next to its font |
| RoboRacer logo, wordmark and favicon | `event_tools/brand/logo/` | RoboRacer's own marks, from roboracer.ai |
| General rules of RoboRacer | `event_tools/site/rules/`, a submodule of [f1tenth/roboracer_rules](https://github.com/f1tenth/roboracer_rules) | no licence file at the pinned commit |
| Track designer | `event_tools/tracks/track_designer/`, a submodule of [cedrichld/track_designer](https://github.com/cedrichld/track_designer) | MIT (its `LICENSE`) |
| X, Slack and GitHub marks in the site's footer | `event_tools/site/templates/_icons.html` | Simple Icons, CC0 1.0 |
| RoboRacer pictures and videos of the Getting Started and simulator pages | `event_tools/site/static/assets/roboracer/` | from the earlier RoboRacer event sites |
| Photos, portraits and logos of the example | `examples/iros2026/images/` | from the published IROS 2026 race site |

The toolkit itself has no licence yet: its owner has not chosen one.
