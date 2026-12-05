# `roboracer_event_tools`: event-management toolkit with a site builder

## Context

Each race website has been made by copying the previous event's repo, so fixes never
flow back and every copy drifts. The first fix (a template repo that events clone) put
the event's data inside the template's own folders, so using it meant editing it.

The agreed direction is a **toolkit**, not a template: one repo of tools (site builder,
Event Manager, bracket), and one small repo per event that holds only that event's data
and its built site. An event cannot edit the toolkit, because the toolkit is a program
it runs. `iv2027_race` becomes the first event that uses it.

This plan is also the specification the implementing agents work from. An independent
review of the first draft against the code found 14 gaps; their fixes are folded in.

## Decisions already made

| Topic | Decision |
|---|---|
| Framing | A set of event-management tools that includes a site builder |
| Repo | New git repo `roboracer_event_tools`, created inside `iv2027_race/`; added as a submodule later |
| How an event gets it | Git submodule pinned to a commit |
| Where the built site goes | A folder inside the event repo, served by GitHub Pages as it is |
| Language | Python for every tool, including the site builder. No Ruby, no Jekyll |
| Rendering | `markdown-it-py` for Markdown, Jinja2 for templates (both standard libraries) |
| Event Manager UI | Browser UI served on the organizer's own machine. No Tk |
| Bracket | Own 4-car bracket (the draft `RoboRacer_Bracket.html`), part of the event's Results page. No Challonge, no claude.ai |
| Live results | A publicly viewable Google Sheet that holds results only, typed in with dropdowns. The page re-reads it about once a minute. No rebuild, no redeploy |
| After the event | Results are frozen into the event repo, so the archive never depends on Google |
| Private data | Names and emails live in their own files, separate from public settings |
| Ties on points | Head-to-head: the tied team that finished ahead of the other in more heats ranks higher |
| Publishing mechanics | Not a goal of this work; the simplest thing that works |

## Architecture

### Three rules

1. **The event folder is the contract.** Every tool reads and writes files in the event
   folder. Tools never call each other's internals to exchange event data.
2. **The toolkit is never written to by using it.** Building, managing or scoring an
   event leaves `git status` of the toolkit clean. The bundled examples are built into a
   temporary folder, never in place.
3. **Each tool is usable alone.** The site builder needs only `event.json`. The bracket
   needs only `teams.json` and `bracket.json`, and exports as one self-contained HTML
   file (for class races with no website).

### Toolkit repo

```
roboracer_event_tools/
  README.md  pyproject.toml  uv.lock  .gitignore
  event_tools/                  Python package; one command: event-tools
    cli.py  __main__.py
    event/                      the event folder format
      schema.py                 every setting: key, type, default, label, help, section
      load.py                   read, validate, write an event folder
      dates.py                  race day + offsets -> dates and display strings
      legacy.py                 converts today's event_config.json to the new format
    site/                       site builder
      build.py  context.py  markdown.py
      templates/                Jinja2 templates (layout, pages, partials)
      static/                   assets/ (CSS, JS, fonts) and Roboracer media
      rules/                    git submodule: f1tenth/roboracer_rules
    bracket/
      render.py                 the two functions the site builder calls (see "Seams")
      static/                   engine.js, view.js, bracket.css
      sheet.py                  results-sheet generator, fetch, freeze
    manager/                    Event Manager
      server.py  api.py
      sections/                 one Python module per section
      ui/                       index.html, app.js, app.css, sections/*.js (no build step, no CDN)
    certification.py  schedule.py   moved from tools/, logic unchanged
    banner/                     banner.py, base photo, Roboracer icon (SVG, PNG), GIMP source
    tracks/                     tube_layout.py, track_designer submodule
  starter/                      blank event folder, copied by `event-tools new`
  examples/iros2026/            a complete event in the new format, public data only
  tests/                        event/  site/  bracket/  manager/  one folder per package
    reference/iros2026/         pages of today's Jekyll-built IROS site, frozen once
  docs/                         event-format.md (generated from the schema), design.md
```

### Event repo

```
iv2027_race/
  event.json                    public settings
  teams.json                    public team list
  schedule.csv                  race schedule
  bracket.json                  bracket format, seeds, structure, results source, frozen results
  gallery.json                  photos and videos (optional)
  pages/                        competition_rules.md, faq.md, any other page
  images/  maps/                published as they are; images/banner.png is the site banner
  private/                      never published: certification.json, form exports, emails
  tracks/                       working files, not published
  docs/                         THE BUILT SITE (output of `event-tools build`)
  roboracer_event_tools/        submodule, pinned
  event-tools  event-tools.cmd  two-line wrappers around `uv run --project roboracer_event_tools event-tools`
  README.md  .gitignore
```

The output folder is called `docs/` because GitHub Pages can serve only the root or
`/docs` of a branch. It contains a `.nojekyll` file, and `CNAME` when a domain is set.

### Commands

| Command | Does |
|---|---|
| `event-tools new <dir> [--from iros2026]` | copies `starter/` (or an example) into a new event folder |
| `event-tools convert <event_config.json> <dir>` | turns an event in today's format into an event folder |
| `event-tools manage` | starts the Event Manager and opens the browser |
| `event-tools build [--out <dir>]` | builds the site into `docs/` |
| `event-tools serve` | previews the built site locally, rebuilding on change |
| `event-tools check` | validates the event folder and reports problems |
| `event-tools bracket sheet` | writes the results sheet (`.xlsx`) to upload to Google once |
| `event-tools bracket freeze` | saves the sheet's results into `bracket.json` |
| `event-tools bracket export` | writes the bracket as one self-contained HTML file |
| `event-tools banner` | composes the site banner |

All commands take the event folder as an optional argument and default to the current
directory. Only `uv` needs installing: without Tk, `uv` can supply Python itself, so the
`python-preference = "only-system"` setting is dropped.

## The event folder format

### `event.json` (public)

Kept close to today's `event_config.json` so the move is mechanical.

| Section | Fields | Change from today |
|---|---|---|
| `format_version` | `1` | new |
| `event` | `conference_name`, `conference_full_name`, `year`, `race_number`, `conference_dates`, `conference_url`, `conference_logo`, `banner_logo_scale`, `venue_name`, `location`, `venue_url`, `contact_email`, `domain` | `conference_dates_display` -> `conference_dates`; `cname` -> `domain`; `banner_logo_scale` is new (today it is asked in a dialog and not stored); paths relative to the event folder |
| `home` | `format_text` (Markdown), `sponsors` (list of `name`, `logo`, `url`) | replaces the `home_format.html` and `sponsors.html` snippets |
| `dates` | `race_day`, `offsets` (7 named offsets) | same |
| `competition_days` | 4 days, each `enabled`, `date_override`, `time_display` | same |
| `orientation_1`, `orientation_2` | `description`, `date_override`, `time_display`, `zoom_link`, `slides_link`, `video_link` | same |
| `registration` | `status`, `form_link`, `video_demo_form_link`, `hardware_list_form_link`, `open_date_override`, `close_date_override`, `fee_note`, `show_participants` | `hide_participants` inverted; override keys shortened |
| `sim_racing` | `enabled`, `edition`, `website_url`, `registration_url` | `timeline_url` dropped (no page uses it) |
| `results` | `show_placeholder`, `placeholder_text`, `time_trial_sheet_link`, `intro_text` (Markdown) | `intro_text` replaces the prose of the standings snippet |
| `resources` | `extra_markdown` | was `extra_resources` |
| `organizers` | list of `name`, `image`, `profile_url`, `title`, `department`, `institution` | same |
| `schedule` | `timezone_label`, `group_size`, `groups` (team id -> group), `days` | the CSV is always `schedule.csv` |

Dropped because no page uses them: `results.youtube_stream_id`,
`twitch_parent_domains`, the stream placeholder fields, `bracket_link`,
`bracket_embed_url`, `sim_racing.timeline_url`, `ui_scale`, `schedule.csv_path`.

`event-tools convert` must map every key of today's format or list it as dropped; its
test fails on a key that is neither.

### Other files

| File | Content |
|---|---|
| `teams.json` | `teams`: list of `id`, `name`, `affiliation`, `members` (names only). Public by definition. Written by the Event Manager from certified teams, or by hand |
| `bracket.json` | `title` (optional, for a bracket with no event), `format` (`cars`, `uneven`, `lfHeats`, `gfHeats`, `points`), `seeds` (team ids, best first), `structure` (text form, or `null` to generate), `order`, `timing` (`date`, `start`, `raceMin`, `heatMin`, `clock`, `breaks`), `results_source` (`csv_url`, `refresh_seconds`, `frozen`), `results` (per race id, per heat, team ids in finishing order) |
| `schedule.csv` | `Date, Start, End, Session, Group, Team, Notes`, as today |
| `gallery.json` | today's `gallery.yml` keys, as JSON |
| `pages/*.md` | front matter (`title`, `short_title`, `section`, `toc`, `numbered_headings`) and Markdown |
| `private/certification.json` | today's `certification` block (CSV paths, ticks, overrides, member edits, manual teams, email settings) |
| `private/*.csv`, `private/emails/` | Google Form exports and exported `.eml` files |

**Team ids.** A team's `id` is assigned once (today's `team_key` from
`certification.normalize_team_name`) and never changes when the team is renamed. Seeds,
schedule groups and frozen results all use ids. Team names appear only in the results
sheet, where people pick them from a dropdown, and are mapped back to ids on reading.

**Text written by the event** (`pages/*.md`, `home.format_text`, `results.intro_text`,
`registration.fee_note`, `resources.extra_markdown`) is Markdown and may use a fixed set
of placeholders: `{{ conference }}` (acronym and year), `{{ conference_full }}`,
`{{ year }}`, `{{ race_number }}`, `{{ venue }}`, `{{ contact_email }}`. Nothing else is
interpreted; an unknown placeholder is an error in `event-tools check`. Links are plain
relative addresses such as `rules.html#green-flag`. The converter rewrites today's
`{% link %}` and `{% include event/... %}` tags.

`private/` is git-ignored in the starter. Emails never leave `private/`.

## Site builder

**Input:** an event folder. **Output:** `docs/`, a complete static site.

- **Same pages and URLs as today:** `index`, `timeline`, `race_schedule`,
  `race_resources`, `roboracer_resources`, `registration`, `results`, `photos`, `rules`,
  `multi_car_sim`, `competition_rules`, `faq`, plus a new standalone `bracket.html`.
- **Relative URLs everywhere,** so the built folder opens from disk and works under any
  address.
- **Templates render, Python computes.** `context.py` turns the event files into plain
  data (resolved dates, timeline rows, flags, teams). Templates turn data into HTML. No
  HTML is assembled in Python strings. The logic comes from `RepositoryUpdater` in
  `tools/event_manager.py:3626-4320`, with `calculate_dates` (`:269`) and
  `format_date_display` (`:280`). The schedule tables may keep going through
  `schedule.render_schedule_markdown` in this version.
- **One layout.** The home page extends the same base template as every other page, so
  the navigation and footer exist once (today `index.html` duplicates them).
- **Registration buttons** for the video and hardware-list forms follow the settings
  instead of being fixed disabled buttons.
- **Markdown:** `markdown-it-py` with typographic quotes, heading anchors spelled as
  today, and a contents-list marker. One CSS rule removes the list-spacing difference
  found in the comparison.
- **Heading levels, stated exactly.** Event pages and toolkit pages shift every heading
  down two levels (`#` becomes a third-level heading). The general rules text has its
  title line removed and is shifted one level (`##` becomes third-level), which is what
  `pages/rules.md:28` nets out to today.
- **Numbered headings.** The Rules page, and any event page with
  `numbered_headings: true`, gets the numbering stylesheet from the rules submodule
  (`style.css`) with its heading selectors shifted to match, as `pages/rules.md:7` and
  `competition_rules.md:6-8` do today.
- **Banner.** The site banner is always the event's `images/banner.png`; the stylesheet
  points there (today `assets/css/main.css:3270` points at `event/images/banner.png`).
  The starter ships the banner without a logo.
- **Static files:** toolkit CSS, JS and fonts go to `docs/assets/`, Roboracer media to
  `docs/assets/roboracer/`, the event's `images/` and `maps/` to `docs/images/` and
  `docs/maps/`.
- **General rules** come from the `site/rules` submodule; the Rules page shows its
  short commit. An event freezes its rules version through its toolkit pin.
- **Writes are minimal:** the build goes to a temporary folder and is then synced into
  the output (changed files copied, stale files removed), so git diffs stay small.
- **Sources to port:** `index.html`, `_layouts/page.html`, `pages/*`, `assets/`,
  `images/Roboracer/`, and the IROS content in `examples/iros2026/`.

**Differences from today's IROS site that are intended.** Anything else must match the
reference or be reported.

1. File addresses: `event/images/...` becomes `images/...`, `images/Roboracer/...`
   becomes `assets/roboracer/...`, and addresses are relative.
2. The Results page: standings and bracket are drawn in the browser, so the static page
   holds their container and data, not the hand-written table.
3. The home page's navigation and footer come from the shared layout.
4. List items with nested lists gain a paragraph wrapper (spacing fixed in CSS).
5. Character escaping may be spelled differently (`&#39;` for `'`).

## Bracket and live results

**Part of the site, separate in the code.** The bracket is built into every event site
from the first version: when an event has a `bracket.json`, the site builder puts the
bracket and the standings on the Results page and writes the full-screen `bracket.html`,
with nothing extra for the organizer to do. In the code it is its own package beside the
site builder, which calls two functions from it. It stays separate because it must also
work with no website (a class race exports it as one HTML file), because it is
JavaScript that runs in the visitor's browser while the builder is Python templates,
and because the Event Manager reuses the same engine and view for setup.

Starting point: the draft at
`/home/ahmad/.claude/uploads/ed985a4f-67fa-479d-b065-7bbe5aff5be9/594cf1d0-RoboRacer_Bracket.html`.
It is committed to the new repo unchanged first, then refactored.

- **Engine:** the draft's `Core` (bracket generation, validation, running order,
  resolving results, standings, timing) becomes `engine.js`, stays JavaScript, and gets
  tests. Its logic is unchanged except for the tie-break below.
- **Viewer:** the draft's Bracket, Schedule and Standings views become a read-only
  viewer. It appears on the Results page and as the standalone `bracket.html` for venue
  screens. Its styles are scoped so they do not clash with the site.
- **Result-entry dialog:** the draft's dialog stays part of the viewer code as an
  optional edit mode, which the Event Manager's Bracket section switches on.
- **Kept, moved to the Event Manager:** teams and seeds, format, structure text, timing
  and breaks (with the engine's validation), and the schedule and standings CSV exports.
- **Removed from the draft:** publishing through claude.ai, the page rebuilding itself,
  the browser-storage modes, and JSON copy and import (`bracket.json` is the file). The
  presets become test data; the IROS one becomes the example.

**Tie-break in a points series: head-to-head (your ruling).** Teams level on points
are ranked by how often each finished ahead of the other tied teams across the heats of
that race; then by most heat wins, then most second places, then better seed. The draft
ranks by most heat wins first, so this is the one change to the engine's logic. It
reproduces the published IROS result: in the grand final Team 3 and Mountaineers 1 both
scored 3 points, and Mountaineers 1 finished ahead in three of the four heats. The
expected IROS order for the tests is the published one: CarBonara, Fireball,
Mountaineers 1, Team 3, Mountaineers 2, Tartan Racing, Slip Stream, UNICS, Boiler
Autonomy.

**Results sheet**

| Race | Shown as | Heat | 1st | 2nd | 3rd | 4th |
|---|---|---|---|---|---|---|
| A | Race 1, Winners round 1 | 1 | (dropdown) | (dropdown) | (dropdown) | (dropdown) |

- **Race** is the race's stable id. The viewer labels races by running order ("Race 1"),
  which changes if the order changes, so the sheet keys on the id and shows the label
  only for people.
- **Place columns** follow each race's number of cars. A losers final can have fewer
  than four; its unused cells are marked as not used.
- `event-tools bracket sheet` writes an `.xlsx` with every heat listed and team-name
  dropdowns. The organizer uploads it to Google Sheets once, shares it as "anyone with
  the link can view", and pastes the link into the Event Manager.
- **The sheet belongs to one bracket structure.** The sheet carries a short code for the
  structure it was made for. Changing seeds or structure afterwards changes the code:
  the Event Manager warns first, and the viewer ignores a sheet whose code does not
  match and says so in the organizer check view. The fix is to generate a new sheet.
- The viewer fetches the sheet as CSV every `refresh_seconds` (default 60), pauses while
  the tab is hidden, keeps the last good data if a fetch fails, and shows when it last
  updated.
- A row counts only when every place holds a valid, distinct team that belongs to that
  race. Anything else is ignored publicly and listed in the organizer check view.
- Without a sheet, results can be entered in the Event Manager and are stored in
  `bracket.json`. `bracket freeze` copies the sheet's results there after the event.
- **Standings** on the Results page come from the bracket results, with member names
  from `teams.json`. This replaces the hand-written standings table.

Verified so far: a link-shared sheet can be read as CSV from another site, uncached.
Not yet verified: that Google keeps the dropdowns when the `.xlsx` is uploaded, and how
Google treats many viewers on one network.

## Event Manager

`event-tools manage` starts a small server on `127.0.0.1` and opens the browser.

- **Server:** Python standard library only. It accepts requests only from the local
  machine, requires a one-time token, and never reads or writes outside the event folder.
- **UI:** plain HTML, CSS and JavaScript, no build step, no external requests, works
  offline. Scaling and fonts are the browser's job.
- **Forms come from the schema.** `event/schema.py` drives the forms, the validation and
  `docs/event-format.md`, so the UI cannot drift from the format.
- **Sections are plug-ins.** Each section is one Python module in `manager/sections/`
  and one script in `manager/ui/sections/`, registered in a list. Packages add sections
  without touching each other's files.
- **Saving:** an explicit Save per section, written atomically. If a file changed on
  disk since it was loaded, the manager says so instead of overwriting it. Leaving the
  page with unsaved changes asks first.
- **Files:** a browser cannot hand over a file's location, so form exports, logos and
  photos are uploaded into the event folder (`private/` for form exports). Exports
  already in `private/` are found automatically.
- **Build:** a Build button runs the site builder and shows the result in a preview.

| Section | Covers (from today's tabs) |
|---|---|
| Event | conference, venue, contact, domain, logo |
| Dates | race day, offsets, live preview of every computed date |
| Timeline | competition days, the two orientations |
| Registration | status, form links, overrides, fee note, participants list, sim racing |
| Home | race-format text, sponsors, organizers (with photo upload) |
| Results | placeholder, intro text, time-trial link |
| Resources | extra Markdown list |
| Certification | process the form exports, review candidates, link safety, ticks, overrides, member edits, manual teams, emails (compose, export, settings), publish `teams.json` |
| Schedule | practice groups, booking grid, days from timeline, preview |
| Bracket | seeds, format, structure, timing, results sheet, sheet link and check, manual results, CSV exports, freeze |
| Site | build, preview, banner (with the logo scale) |

Certification and schedule logic is reused from `tools/certification.py` and
`tools/schedule.py` unchanged. The feature list to match is in `tools/README.md`.

Tk features not carried over: **Reset to Defaults** (each field shows its default;
`event-tools new` makes a fresh event), **Load Example** (now `event-tools new --from`),
and the UI scale setting.

## What is dropped or left behind

- The Tk `tools/event_manager.py` is not moved. Its logic is ported; the file is retired
  once the browser manager covers the list above.
- `challonge_participants.py` and the Challonge embed, replaced by the bracket.
- `cairosvg`: the Roboracer icon ships pre-rendered as PNG next to its SVG, so the
  banner needs only Pillow.
- The generated-fragment layer (`_includes/event/`) and the two READMEs from the
  previous round.

## How the work is run

**Roles.** I dispatch, check and review. Opus agents implement, one work package each.
Opus review agents give an independent read of the larger packages before my final
review. Expect about 7 implementation agents and 3 review agents.

**Rules for every agent**

- It receives this plan (copied into the new repo as `PLAN.md`), its package, and the
  list of paths it owns. It changes nothing outside those paths.
- The existing `iv2027_race` tree is read-only source material.
- It does not commit, push, or edit `pyproject.toml`, `cli.py` or another package's
  files. Anything it needs there is reported, not changed.
- It never copies personal data into the toolkit, and never sends project data to an
  outside service.
- It finishes with the acceptance checks for its package, run and reported with output,
  and a list of anything that differs from this plan.

**My checks on every package.** I run the tests and the acceptance checks myself, read
the diff, confirm no file outside the owned paths changed, and look at screenshots of
anything visual. A package is accepted on what I observe, not on the agent's report.
Problems go back to the same agent.

### Seams fixed by WP1, so three packages can run at once

WP1 writes these as working stubs with final names and signatures. Later packages fill
them in and do not change them.

| Seam | Fixed as |
|---|---|
| Dependencies | all declared and locked by WP1: `jinja2`, `markdown-it-py`, `openpyxl`, `pandas`, `pillow`; groups `tracks` (`matplotlib`, `scipy`) and `dev` (`pytest`) |
| Command line | `cli.py` is complete in WP1 and calls one entry function per package |
| Event data | `event.load.load_event(dir)` returns one object with the public files, the private file and the folder paths; `save` functions per file |
| Site build | `site.build.build(event_dir, out_dir) -> report`; the stub writes a one-line `index.html` so the manager can be built against it |
| Bracket on the site | `bracket.render.results_block(event) -> str` (the HTML for the Results page) and `bracket.render.standalone_page(event) -> str` (all of `bracket.html`). Scripts, styles and data are inlined, because a page opened from disk cannot fetch a local JSON file. The site builder calls both and never reads `bracket/static/` |
| Manager sections | the section registry and the API shape for load, validate and save, defined by WP4 before WP5 and WP6 start |
| Shared modules | `certification.py` and `schedule.py` are moved by WP1 and then changed by nobody |
| Tests | one folder per package under `tests/`; the shared comparison helper lives in `tests/reference/` and belongs to WP0 |

### Order

```
WP0 groundwork (me)
 -> WP1 foundation
     -> WP2 site builder ─┐
     -> WP3 bracket       ├─ in parallel, disjoint paths
     -> WP4 manager core ─┘
         -> integration check + review A (builder, bracket)
         -> WP5 certification ─┐ in parallel
         -> WP6 schedule, bracket setup, banner ─┘
             -> review B (manager) -> WP7 docs, tracks, cleanup
                 -> final review (me) -> WP8 convert iv2027_race (needs your go-ahead)
```

### Work packages

| # | Package | Owns | Accepted when |
|---|---|---|---|
| WP0 | Groundwork (me) | safety snapshot; repo creation; `PLAN.md`; `tests/reference/`; the draft bracket file | the current tree is saved on a side branch; the repo exists; the IROS site is built with Jekyll in a scratch copy and its pages are frozen as the reference; the comparison helper runs |
| WP1 | Foundation | `pyproject.toml`, `uv.lock`, `.gitignore`, `event_tools/cli.py`, `event_tools/event/`, `event_tools/certification.py`, `event_tools/schedule.py`, `starter/`, `examples/iros2026/`, `docs/event-format.md`, `tests/event/`, the stubs in the seams table | `event-tools check` passes on the example and the starter; the converter turns today's IROS config into the example and its test fails on an unmapped key; schema, loader and dates have tests; the example holds no private data; every command exists (stubs fail clearly) |
| WP2 | Site builder | `event_tools/site/`, `tests/site/` | building the IROS example into a temporary folder produces all pages; words, headings and anchors, links and images match the reference apart from the five intended differences; numbered headings and the banner show in screenshots of the rules, competition rules, FAQ, schedule and home pages; every local link and asset resolves; the site opens from disk; the starter event builds with no errors |
| WP3 | Bracket | `event_tools/bracket/`, `tests/bracket/` | engine tests pass in headless Chrome, including the IROS results giving the nine published places and a short losers final; the viewer renders the IROS bracket; a local CSV standing in for the sheet updates the page without a reload; bad rows and a wrong structure code are ignored and reported; reading the `.xlsx` back shows every heat and a dropdown rule on every place cell; export is one file that opens from disk |
| WP4 | Manager core | `event_tools/manager/` except the WP5 and WP6 section files, `tests/manager/` | every settings section loads, validates and saves; a save changes only the intended file; a changed-on-disk file is not overwritten; a request without the token is refused; a path outside the event folder is refused; Build works against the stub builder |
| WP5 | Certification | `manager/sections/certification.py`, `manager/ui/sections/certification.js`, their tests | with synthetic form exports: upload, process, review, tick, override, edit members, add a manual team, compose and export emails, publish `teams.json`; state survives a restart; no email address appears outside `private/` |
| WP6 | Schedule, bracket setup, banner | `manager/sections/{schedule,bracket,site}.py`, the matching `ui/sections/*.js`, `event_tools/banner/`, their tests | groups, booking grid and preview work; bracket setup round-trips through `bracket.json`; changing seeds after a sheet exists warns; the sheet check works against a public sheet; freeze works; the banner without a logo is pixel-identical to today's `event/images/banner.png` |
| WP7 | Docs, tracks, cleanup | `README.md`, `docs/`, `event_tools/tracks/`, `starter/README.md` | a new organizer can follow the README from nothing to a built site; `tube_layout.py` runs; `PLAN.md` is replaced by `docs/design.md` |
| WP8 | Convert `iv2027_race` | the event repo | see below |

**WP8, only on your go-ahead.** It removes the old site tree from `iv2027_race`. The
repo is then laid out as an event: the IV 2027 values you entered (IV, IEEE Intelligent
Vehicles Symposium, 33rd, 2027), the toolkit as a submodule once it has a remote
address, and a built `docs/`.

## Verification

Run from `roboracer_event_tools/` unless noted.

- `uv run pytest`: schema, loader, dates, converter, builder, bracket, manager API.
- Build the IROS example into a temporary folder, then compare against
  `tests/reference/iros2026/`: words, headings and anchors, links and images per page.
- Link check over the built site; open `index.html` from disk in headless Chrome and
  screenshot the home, timeline, rules, competition rules, FAQ, schedule, results and
  bracket pages.
- Bracket: engine tests in headless Chrome (Node is not installed here); a served CSV
  that changes between two reads; one read of Google's public sample sheet.
- Manager: API tests for save, validation, token and path confinement; a screenshot of
  each section.
- Integration, after WP2 to WP4: the manager's Build runs the real builder, and the
  Results page shows the real bracket.
- Privacy: the only email addresses in the toolkit repo and in a built site are the
  event's `contact_email` and addresses the event itself publishes in its pages.
- Toolkit untouched: build and manage an event, then `git status` of the toolkit is
  clean.
- Fresh start: `event-tools new`, fill in four fields, build, open.

## Defaults I chose, and what approval covers

- **One safety snapshot in `iv2027_race`.** The whole refactor from the earlier rounds
  exists only as staged, uncommitted changes, and it is the source the agents read. In
  WP0 I save it as one commit on a local side branch. Your current branch, staged files
  and working files stay exactly as they are, and nothing is pushed.
- **Local commits in the new repo.** I commit each package in `roboracer_event_tools/`
  after it passes my checks. Nothing is pushed.
- **`private/` is git-ignored** in the starter. Organizers who keep their event repo
  private can remove that line to share certification state through git.
- **Tested on Linux only.** The wrapper for Windows is written but not run.

## Needs your input later (not blocking)

1. A license for the new repo. The site design stays under HTML5 UP's CC BY 3.0.
2. The dropdown check needs one upload to Google Sheets: either you do it, or you let me
   use the Google Drive connector for one test file.
3. The IROS example lists the same members for 1st and 2nd place. I carry the data over
   as it is unless you give me the correct names.
4. A GitHub address for the new repo, needed before it can be added as a submodule.

## Later, not in this plan

- Qualifying results read from a sheet and turned into seeds.
- Entering results from the public page.
- The race schedule read live from a sheet.
- Replacing pandas in the certification code.

---

# Addenda (decisions made after approval)

## A1. Small changes made while dispatching

- `pyyaml` is a dependency; only the converter uses it (old `gallery.yml`).
- `bracket.json` has an optional `scores` map (team id to the qualifying score shown
  beside a seed).
- **The bracket structure is stored.** `bracket.json` holds `structure` as the engine's
  text form. Python parses it (for the results sheet) and never generates it; the
  engine's generator proposes a structure in the browser during setup.
- On the Results page the "Final Standings" heading and the intro text are static;
  only the table and the bracket are drawn in the browser.
- Build and preview belong to the manager core (WP4).

## A2. Branding: full restyle in roboracer.ai's design language (user's ruling)

The event site, the bracket and the Event Manager use Roboracer's colours, fonts and
logo, taken from https://roboracer.ai/. The event site is restyled completely: the
HTML5 UP "Massively" theme, its scripts and its credit are removed. Pages, content and
addresses stay exactly as they are.

**Tokens** (from roboracer.ai's stylesheet; these are the source of truth)

| Group | Values |
|---|---|
| Paper (ground) | `#fbfbfd`, `#f3f4f8`, `#e6e8f0` |
| Ink (dark surfaces) | `#07070d`, `#0e0f1a`, `#171a2b`, `#242841` |
| Text | strong `#0b0c14`, body `#3b3f55`, muted `#62677f`; on ink `#f5f5fa`, muted on ink `#a8acc4` |
| Accents | violet `#7c3aed` (primary buttons), deep violet `#6d28d9`, cyan `#00d1da`, magenta `#d946ef`, bright magenta `#e879f9`, deep magenta `#a21caf`, race amber `#f59e0b` |
| Gradient | `linear-gradient(90deg, #00d1da, #fb00ff, #6d28d9)`; the logo mark runs `#00d1da` to `#fc00ff` |
| Fonts | display: Space Grotesk (500, 600); text: Manrope (400, 600, 700); figures and small labels: JetBrains Mono (400, 600) |
| Type | display sizes with tight tracking (`-0.03em` to `-0.015em`) and line height near 1; body `1rem/1.6`; eyebrow `0.75rem`, tracking `0.14em`, mono, upper case |
| Shape | radius `0.25rem` for buttons and cards, `0.375rem` for media, pill `999px` |
| Shadow | card `0 1px 2px #0b0c140f, 0 4px 12px #0b0c140f`; nav `0 2px 8px #0b0c1414` |
| Motion | fast `.18s`, base `.42s`; ease `cubic-bezier(.16,1,.3,1)`; honour reduced motion |

**One shared brand layer**: `event_tools/brand/` holds `tokens.css` (the values above
as CSS custom properties), the fonts as `.woff2` files with their licences (all three
are under the SIL Open Font License), and the logo (wordmark for dark and light
grounds, the square mark, the favicon). The site, the bracket and the Event Manager
all take colours, fonts and logo from there and define none of their own.

**Rules**

- No page fetches a font or any other asset from another host. Everything is bundled,
  so the site and the manager look right with no network.
- The site's layout follows roboracer.ai: an ink top bar with the wordmark, the event
  label and the page links; on the home page a dark hero (the event's photo under an
  ink overlay, eyebrow line, display heading); content on paper; an ink footer.
- **Logos are page elements, not baked into a picture.** The hero background is the
  event's `images/banner.png`, a plain photo, and the conference logo is shown as an
  image. The banner composer is therefore dropped: the `event-tools banner` command,
  `event.banner_logo_scale` and the manager's banner section are removed, and the
  starter ships the base photo.
- Text contrast meets WCAG AA; focus is visible; layouts work from phone width up.
- The reference comparison now covers the main content of each page. Navigation,
  hero and footer are new by design and are checked by screenshot instead.

**Work package WP-B (branding)** owns `event_tools/brand/`, the site's stylesheets,
scripts and templates, the bracket's stylesheet, the manager's shared stylesheet, and
the removal of the banner command, field and stub. It runs after WP2, WP3 and WP4 are
accepted. WP6 no longer includes the banner.
