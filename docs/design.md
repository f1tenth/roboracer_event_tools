# How the toolkit is built

This document describes `roboracer_event_tools` as it is built, and the decisions behind
it. The README says how to use it; [event-format.md](event-format.md) lists every file
and setting of an event folder; [race-day.md](race-day.md) covers live results.

## The idea

Each race website used to be made by copying the previous event's repository, so fixes
never flowed back and every copy drifted. This toolkit is the opposite: one repository
of tools (site builder, Event Manager, bracket, track tools) and, per event, one small
repository that holds only that event's data and its built site. The event cannot
change the toolkit, because the toolkit is a program the event runs; the event pins it
as a git submodule, so a toolkit change reaches an event only when that event updates
its pin.

### Three rules

1. **The event folder is the contract.** Every tool reads and writes files in the event
   folder; no tool calls another tool's internals to exchange event data. Everything an
   event is can be read, diffed and committed as plain files.
2. **The toolkit is never written to by using it.** Building, managing or scoring an
   event leaves the toolkit's `git status` clean. Every command that writes (`new`,
   `convert`, `manage`, `build`, `bracket sheet`, `bracket freeze`, `bracket export`,
   `tube_layout`) refuses a folder or file inside the toolkit with one message, from
   `event.load.refuse_inside_toolkit`, that points to
   `event-tools new my-event --from iros2026`. Commands that only read (`check`, `serve`,
   `build --out <temporary folder>`) work on the bundled example in place.
3. **Each tool is usable alone.** The site builder needs only `event.json`. The bracket
   needs only `teams.json` and `bracket.json`, and exports as one self-contained HTML
   file for a race with no website, such as a class race.

### Two repositories

```
roboracer_event_tools/            the toolkit
  event_tools/                    the Python package; one command, event-tools (cli.py)
    event/                        the event folder format: schema, loader, dates, converter
    site/                         site builder: build, context, markdown, templates, static
      rules/                      git submodule: f1tenth/roboracer_rules
    bracket/                      engine.js, view.js, bracket.css; render, sheet, structure
    manager/                      Event Manager: server, api, files, content, registry
      sections/                   one Python module per section
      ui/                         the browser side: HTML, CSS, JavaScript, sections/*.js
    brand/                        RoboRacer colours, fonts and logo, shared by everything
    tracks/                       tube_layout.py; track_designer/ (git submodule)
    certification.py  schedule.py the logic of the former tools, unchanged
  starter/                        the blank event `event-tools new` copies
  examples/iros2026/              a complete event, public data only
  tests/                          one folder per package; reference/ holds the old IROS pages
  docs/

my-event/                         an event repository
  event.json  teams.json  schedule.csv  bracket.json  gallery.json
  pages/  images/  maps/          content; images/ and maps/ are published as they are
  tracks/                         working files for the track, not published
  private/                        git-ignored: certification state, form exports, emails
  docs/                           the built site, served by GitHub Pages
  roboracer_event_tools/          the toolkit, a submodule pinned to one commit
  event-tools  event-tools.cmd    wrappers: uv run --project roboracer_event_tools event-tools
  README.md  .gitignore
```

The built site goes to `docs/` because GitHub Pages serves only a branch's root or its
`/docs` folder. Only `uv` needs installing: it supplies Python 3.11 or newer and the
locked dependencies (`jinja2`, `markdown-it-py`, `openpyxl`, `pandas`, `pillow`,
`pyyaml`; the `tracks` group adds `matplotlib` and `scipy`).

## The event folder

The format is defined once, in `event_tools/event/schema.py`: every setting of
`event.json` with its key, type, default, label, help text and section. The same
definition validates the files (`event-tools check`), draws the Event Manager's forms,
and generates `docs/event-format.md` (a test fails when the document is stale). A
missing setting takes its default; an unknown key is an error, so a typo is never
silently ignored. `format_version` is 1.

`event_tools/event/load.py` reads an event and writes its data files:
`load_event(dir)` returns one object with the public files, `private/certification.json`
and the modification time of each file; one `save_*` function per file writes it
atomically (a temporary file in the same folder, then a rename), and, given the
modification time the caller loaded, refuses to overwrite a file that changed since
(`ChangedOnDisk`).

**Team ids.** A team's `id` is assigned once, from its name, and never changes when the
team is renamed. Seeds, practice groups and results refer to teams by id. Team names
appear only where people read or pick them.

**Text written by the event** (the pages and the Markdown settings) is Markdown with a
fixed set of placeholders: `{{ conference }}`, `{{ conference_full }}`, `{{ year }}`,
`{{ race_number }}`, `{{ venue }}`, `{{ contact_email }}`. Nothing else is interpreted;
an unknown placeholder or a leftover Jekyll tag is an error in `check`. Placeholders are
expanded on the parsed Markdown, as plain text, never inside code. Links between pages
are plain relative addresses (`rules.html#green-flag`).

**Pages.** `pages/<name>.md` becomes `<name>.html`. Front matter (`title`,
`short_title`, `section`, `toc`, `numbered_headings`) is parsed by the toolkit's own
reader: `key: value` lines, nothing else. A page may not reuse the name of a page the
toolkit provides.

**Symbolic links** in the event folder are never followed: `check` reports them as
errors and the builder skips them with a warning, so a link can never publish a file
from elsewhere, `private/` included.

**Converting old events.** `event-tools convert` reads the old site's `event/` folder.
Every key of the old `event_config.json` is mapped, handled specially, or listed as
dropped with a reason; a key that is none of these stops the conversion before it writes
anything, and its test fails on such a key. So no setting is lost silently.

## The site builder

`site.build.build(event_dir, out_dir)`: an event folder in, a complete static site out.

- **Pages.** The toolkit provides `index`, `timeline`, `race_schedule`,
  `race_resources`, `roboracer_resources`, `registration`, `results`, `photos`, `rules`
  and `multi_car_sim`; the event adds its own pages (`competition_rules`, `faq`, ...);
  with a `bracket.json` there is also `bracket.html`. The addresses are those of the
  former sites, so old links keep working.
- **Relative addresses everywhere**, so the built folder opens from disk and works
  under any address. A page address starting with `/` is a build warning.
- **Templates render, Python computes.** `context.py` turns the event's files into plain
  data (resolved dates, timeline rows, flags, teams, schedule tables); the Jinja2
  templates turn data into HTML, with autoescaping on. No HTML is assembled in Python
  strings, except the bracket block, which the bracket package returns. Everything that
  comes from the event is checked in `context.py`: addresses other than `http`, `https`
  and `mailto` are dropped with a warning, images must be files of the published
  folders, team names stay plain text.
- **One layout.** Every page, the home page included, extends the same base template,
  so the navigation and the footer exist once.
- **Markdown** is `markdown-it-py`, with typographic quotes and dashes, heading anchors
  spelled as the former sites spelled them, and a `[[toc]]` contents list.
- **Heading levels.** Event pages and toolkit pages move every heading down two levels
  (`#` becomes a third-level heading). The general rules have their title line removed
  and move down one level (`##` becomes a third-level heading). Either way the first
  numbered level is a third-level heading.
- **Numbered headings.** The Rules page, and any page with `numbered_headings: true`,
  gets the numbering stylesheet of the rules submodule (`style.css`) with its heading
  selectors shifted to the site's heading levels.
- **The general rules** come from the `site/rules` submodule; the Rules page shows its
  short commit. An event freezes its rules version through its toolkit pin. Without the
  submodule checked out, the build warns and the Rules page links to the rules
  repository instead.
- **Files.** The site's stylesheets, scripts and RoboRacer media go to `docs/assets/`,
  the brand layer to `docs/assets/brand/`, the favicon to the root, the event's `images/`
  and `maps/` as they are. `.nojekyll` tells GitHub Pages to serve the files unchanged;
  `CNAME` is written when `event.domain` is set.
- **Minimal writes.** The site is rendered into a temporary folder and then synced into
  the output: changed files are copied, identical ones left alone, stale ones removed,
  so a rebuild's git diff shows only what changed. The output folder must be empty, or
  carry the `.event-tools-build` marker an earlier build left; any other folder is
  refused, and so is any folder inside the toolkit or inside a folder the build reads.
  `.git` in the output is never touched. Nothing outside the output is written.
- **`serve`** builds into a temporary folder, serves it on 127.0.0.1 and rebuilds when a
  file changes; it never changes `docs/`.

### Intended differences from the former site

`tests/reference/iros2026/` holds the IROS 2026 pages as Jekyll built them from the
former site, frozen once. `tests/reference/compare.py` checks that the site built from
`examples/iros2026/` has the same title, words, headings and anchors, links and media
on every page, apart from these intended differences:

1. **File addresses:** `event/images/...` is now `images/...`, `event/maps/...` is
   `maps/...`, `images/Roboracer/...` is `assets/roboracer/...`, and addresses are
   relative instead of starting with `/`.
2. **The Results page:** the hand-written standings table is replaced by the bracket and
   the standings drawn in the browser. The "Final Standings" heading and the paragraph
   under it stay static and must match.
3. **The home page's navigation and footer** come from the shared layout.
4. **List items with nested lists** gain a paragraph around their text (a CSS rule keeps
   the spacing as it was).
5. **Character escaping** may be spelled differently (`&#39;` for `'`).
6. **Navigation, home-page hero and footer** follow roboracer.ai's design (see the brand
   layer). A built page marks its main content, and only that is compared; the rest is
   checked by screenshot.
7. **Letter case:** the former theme set headings, buttons and the navigation in
   capitals with CSS; the new design shows text as written and spells the name
   "RoboRacer", as roboracer.ai does. Words, heading texts and titles are compared
   without regard to case; anchors and addresses exactly.
8. **The conference logo** moved from below the race description into the home page's
   hero.
9. **Typos** in the toolkit's own text are corrected (`CORRECTIONS` in `compare.py`).
10. **The About page follows the IV 2027 race site:** a short introduction and a picture
    of the car replace the long introduction and the FPV clip, and the section headings
    lose their colons.

## The bracket and live results

**Part of the site, separate in the code.** When an event has a `bracket.json`, the
Results page shows the standings and the bracket, and the site gets the full-screen
`bracket.html`, with nothing extra for the organizer to do. In the code the bracket is a
package of its own, `event_tools/bracket/`, because it must also work with no website,
because it is JavaScript that runs in the visitor's browser while the builder is
Python, and because the Event Manager reuses the same engine and viewer for setting up
the bracket and entering results. The builder calls exactly two of its functions,
`render.results_block(event)` and `render.standalone_page(event)`, and never reads the
bracket's static files itself. Both carry the viewer inline (its stylesheet, the data
and the scripts), because a page opened from disk cannot fetch a local file; the file
`bracket export` writes also carries the brand's tokens and fonts, so it stands alone.

**Engine** (`static/engine.js`, global `RRCore`): pure functions. It generates a
bracket for a number of teams and a format, validates a structure, works out the
running order, resolves results (who is in each race once the races before it are
run), the standings and the timing. The format is multi-car double elimination: the
last car of a winners race drops to the losers side, the last of a losers race is out,
and the losers final and the grand final may be points series over several heats.

**Viewer** (`static/view.js`, `RRBracket`): the Bracket, Schedule and Standings views,
read-only by default, with styles scoped under the class `rrb`. The Results page embeds
it; `bracket.html` shows it full screen. The result-entry dialog is part of it, as an
edit mode the Event Manager switches on.

**The structure is stored.** `bracket.json` holds the structure as the engine's text
form, one race per line (`C W2: A2 A3 B2 B3`: race C, winners round 2, fed by the 2nd and
3rd of races A and B). Python never generates a structure: the engine proposes one in
the browser during setup, the organizer may edit it, and the stored text is what every
tool reads. `bracket/structure.py` parses the same text with the same ASCII grammar as
the engine (both are tested against one list of awkward inputs), which is all Python
needs to write and read the results sheet.

**The structure code.** A results sheet carries a short code of the bracket it was made
for: FNV-1a over the canonical structure text and the seed ids, as eight hex digits,
computed identically by `structure.py` and `engine.js`. A sheet whose code differs from
the bracket's is ignored as a whole, because its rows would name the wrong races.
Changing the seeds or the structure therefore needs a new sheet, and the Event Manager
asks before saving such a change once a sheet link or results exist. The running order,
the timing and the team names are not part of the code.

**The results sheet.** `bracket/sheet.py` writes an `.xlsx`: one row per heat in running
order (`Race`, `Shown as`, `Heat`, `1st`, `2nd`, ..., and a `bracket:<code>` header
cell), a dropdown of the bracket's team names on every place cell, unused place cells
greyed, and every cell written as text so a name starting with `=` is not a formula. The
organizer uploads it to Google Sheets once and shares it as "anyone with the link can
view". The sheet keys on the race's id, not on its running number, because the number
changes when the order does.

**Names are bound when the sheet is written.** Writing the sheet records the names its
dropdown offers in `bracket.json` (`results_source.sheet_names`, name to team id). A
cell is looked up there first and among the current team names second, so renaming a
team after the sheet exists does not void its rows. Writing the sheet again for the same
structure code merges into that mapping (`results_source.sheet_code` records the code it
belongs to) and refuses a name that would stand for two teams; a new code starts afresh.

**Reading the sheet.** The viewer fetches the sheet's CSV export (a share link is turned
into that address) every `refresh_seconds` (60 by default, clamped to 15 to 3600) with
up to 10% random jitter, never while the tab is hidden, and aborts a request after 20
seconds. A failed read keeps the last good results; the public sees a quiet "could not
update", the check view the reason. The header row is found by its `Race`, `Heat` and
`1st` cells, and columns by their names. For one race and heat, the row that counts is
the last complete row: a known race and heat, every place the race uses holding a
distinct team of the bracket. If its teams are not the cars of that race as the engine
resolves it, the heat has no result until a corrected row is added below it, and the
check view names the row and the team; an earlier row never takes its place, so the
live page and the frozen archive always show the same results. A row whose places are
all empty is a heat not run yet. A damaged header, or filled-in rows none of which
counts, make the whole read fail rather than blank the bracket. Results are checked
heat by heat in bracket order: a bad heat is left out on its own and only the races that
depend on it wait. `?check` in the page's address shows the organizer every row that
does not count, and why.

**Freezing.** After the event, `bracket freeze` (or the Event Manager) reads the sheet
once more on the organizer's computer, stores its results in `bracket.json` and sets
`results_source.frozen`; the published pages then never contact Google. Python applies
every check it can make without the engine; the viewer applies the rest and lists what
fails in its check view. Downloads accept `https` (plain `http` only for this computer),
follow redirects under the same rule, and stop at 2 MB.

**Without a sheet**, results are entered in the Event Manager's edit mode and stored in
`bracket.json`.

**Tie-break: head-to-head** (the owner's ruling). In a points series, teams level on
points are ranked by how often each finished ahead of the other tied teams across that
race's heats; then by most heat wins, most second places, better seed. The prototype
bracket page this engine was cut from (the "draft" its comments mention) ranked by heat
wins first. Head-to-head reproduces the published IROS 2026 result: in the grand final
Team 3 and Mountaineers 1 both scored 3 points, and Mountaineers 1 finished ahead in
three of the four heats. The engine's tests check the nine published places. The only
other change to the prototype's logic: a break inside a multi-heat race falls after the
heat it names, not at the end of the series.

## The Event Manager

`event-tools manage` starts a server on 127.0.0.1 written with the Python standard
library only, and opens the browser on it. The interface is plain HTML, CSS and
JavaScript with no build step and no request to another host, so it works offline.

**Sections are plug-ins.** Each section is one Python module in `manager/sections/`
and one script in `manager/ui/sections/`; the server discovers them at start, sorted by
their `ORDER`. A broken section shows in red with its error while the rest keeps
working. The settings sections (Event, Dates, Timeline, Registration, Home, Results,
Resources) are forms drawn from the schema, so they cannot drift from the format; each
setting belongs to exactly one section, and a save may only write its own section's
settings. Certification, Schedule and Bracket have their own routes and scripts; Site
builds and previews. How to write a section, and the rules a section must keep, is in
[`event_tools/manager/sections/README.md`](../event_tools/manager/sections/README.md).

**Saving.** Each section has an explicit Save, written atomically. A save first computes
everything that can fail, then writes; a file changed on disk since the page loaded it
is not overwritten (the page offers to reload); a page with unsaved changes asks before
it is left. Files (form exports, logos, photos) arrive by upload, because a browser
cannot hand over a file's location; uploads go only to `images/`, `maps/` and `private/`,
each with its own list of file types.

### Security model

The manager runs on the organizer's computer and edits files that hold personal data.
It must not be reachable by other people, by other web pages the organizer has open, or
by pages of the event's own site. It listens on 127.0.0.1 only, so other computers
cannot reach it; the rest of the model keeps the browser's other pages out.

- **Two origins.** The manager origin (`http://127.0.0.1:<port>`) serves only the
  toolkit's own UI files and the JSON API; it never serves a byte the event controls.
  A second listening socket, the content origin, serves the event's `images/`, `maps/`
  and built `docs/` behind a random path prefix, sandboxed by its
  Content-Security-Policy, with content types fixed by extension and `nosniff`. Built
  pages run in an opaque origin and only the manager may frame them. A script in an
  event page can therefore never reach the API.
- **The token.** A random token is made for every run. Every API request must carry it
  in the `X-Event-Tools-Token` header; no cookie, query string or other carrier is
  accepted, so another page cannot make the browser send it. The page keeps it in the
  tab's `sessionStorage`.
- **The launch code.** The browser that `manage` opens gets a one-time code that expires
  after two minutes, which the page exchanges for the token; the token itself never
  appears on a command line, where other users of the machine could see it. The address
  the terminal prints carries the token, for opening by hand.
- **Host and Origin.** Every request must name the server as `127.0.0.1:<port>` or
  `localhost:<port>` (this defeats DNS rebinding), and a POST with an Origin header must
  come from the manager itself.
- **Answers** are sandboxed and never render as documents on the manager origin:
  anything but JSON, text, CSV and raster images is sent as an attachment. Every answer
  carries `nosniff`, `no-referrer` and `Cache-Control: no-store`.
- **Paths.** Every path in a request is confined to the event folder (no absolute path,
  `..`, hidden name or symbolic link out of it). Request bodies and times are limited.
- **`private/`** is never served as a file. Its content leaves the server only as JSON
  answers under the token, to the sections that need it. Folders and files the manager
  creates in it are readable by their owner only.

## Privacy

Participants' names and email addresses are personal data; the public part of an event
holds only what the event publishes.

- **`private/`** holds the Google Form exports, the exported emails and
  `private/certification.json` (the certification decisions and email settings). The
  starter's `.gitignore` keeps `private/` out of git. Organizers who keep their event
  repository private may remove that line to share the certification state.
- **`teams.json` is public by definition:** team id, name, affiliation and member names,
  never an email address. The Certification section writes it after showing exactly what
  becomes public, with member names optional; `check` reports an email address in it as
  an error.
- **The site builder never reads `private/`** and never follows a symbolic link, so
  nothing private can reach `docs/`.
- **The results sheet** holds team names only, and the viewer receives only each
  team's id, name and members.
- **The toolkit** holds no personal data: the example has public data only, its tests'
  form data is invented, and a test checks that the only email addresses in the
  bundled events are ones the published pages show.

## The brand layer

The site, the bracket and the Event Manager use RoboRacer's design language, taken from
roboracer.ai (the owner's ruling): ink and paper grounds, violet, cyan and magenta
accents, the cyan-to-magenta gradient, and three fonts (Space Grotesk for display,
Manrope for text, JetBrains Mono for figures and labels). `event_tools/brand/` defines
them once: `tokens.css` as CSS custom properties, the fonts as `.woff2` files with their
licences (all three under the SIL Open Font License), and the logos (the wordmark for
dark and light grounds, the square mark, the favicon). The site, the bracket and the
Event Manager take colours, fonts and logo from there and define none of their own.
[`event_tools/brand/README.md`](../event_tools/brand/README.md) gives the source of
every value.

**The tokens**, from roboracer.ai's stylesheet, are the source of truth:

| Group | Values |
|---|---|
| Paper (ground) | `#fbfbfd`, `#f3f4f8`, `#e6e8f0` |
| Ink (dark surfaces) | `#07070d`, `#0e0f1a`, `#171a2b`, `#242841` |
| Text | strong `#0b0c14`, body `#3b3f55`, muted `#62677f`; on ink `#f5f5fa`, muted on ink `#a8acc4` |
| Accents | violet `#7c3aed` (primary buttons), deep violet `#6d28d9`, cyan `#00d1da`, magenta `#d946ef`, bright magenta `#e879f9`, deep magenta `#a21caf`, race amber `#f59e0b` |
| Gradient | `linear-gradient(90deg, #00d1da, #fb00ff, #6d28d9)`; the logo mark runs `#00d1da` to `#fc00ff` |
| Fonts | display: Space Grotesk (500, 600); text: Manrope (400, 600, 700); figures and small labels: JetBrains Mono (400, 600) |
| Type | display sizes up to `clamp(2.75rem, 6vw, 5.5rem)`, with tight tracking (`-0.03em` to `-0.015em`) and line height near 1; body `1rem/1.6`; eyebrow `0.75rem`, tracking `0.14em`, mono, upper case |
| Shape | radius `0.25rem` for buttons and cards, `0.375rem` for media, pill `999px` |
| Shadow | card `0 1px 2px #0b0c140f, 0 4px 12px #0b0c140f`; nav `0 2px 8px #0b0c1414` |
| Motion | fast `.18s`, base `.42s`; ease `cubic-bezier(.16,1,.3,1)`; reduced motion honoured |

**The rules:**

- No page fetches a font or any other asset from another host. Everything is bundled,
  so the site and the manager look right with no network. The one exception is media in
  the content: the home page's hero video streams roboracer.ai's clips from its media
  storage (Cloudflare R2), over a bundled poster that shows with no network.
- The site's layout follows roboracer.ai: an ink top bar with the wordmark, the event
  label and the page links; on the home page a dark hero (the event's photo under an ink
  overlay, an eyebrow line, a display heading); content on paper; an ink footer.
- The About page (the home page) follows the IV 2027 race site
  (iv2027-race.roboracer.ai): roboracer.ai's hero clips behind the title, the big
  stacked RoboRacer logo above the conference logo, a short introduction in large type,
  a picture of the car beside the race format, larger type throughout (IV's sizes: that
  site's root is 18 px), and its labels in Red Hat Text. The top bar and footer stay as
  on every page.
- The hero video (`assets/js/hero.js`, ported from roboracer.ai's `HeroChapter.tsx` and
  `lib/media.ts`) plays the same clips as roboracer.ai, in turn with a crossfade, and
  picks each clip's encode (960 to 2560 px) for the screen and for the connection it
  measures, stepping down after a stall. Reduced motion keeps the poster; a button
  pauses it. `home.hero_video: false` shows the event's photo instead.
- Logos are page elements, not baked into a picture. Without the video, the hero's
  background is the event's `images/banner.jpg` (or `.png`), a plain photo, and the
  conference logo is shown as an image. The banner composer is gone with it: there is no `event-tools banner`
  command, no `event.banner_logo_scale` setting and no banner section in the Event
  Manager, and the starter ships the plain photo.
- The former site's theme, HTML5 UP's "Massively", is removed with its scripts and its
  credit; pages, content and addresses stay as they were.
- Text contrast meets WCAG AA, focus is visible, and layouts work from phone width up.

## Track tools

`event_tools/tracks/` holds `tube_layout.py`, which reads a track design from the
event's `tracks/generated/`, shares one line of tubes where two walls touch, and writes
a numbered picture into the event's `tracks/`; and the track designer, a separate Tk
program kept as a git submodule (the `freehand-drawing-and-editing` branch of
`cedrichld/track_designer`) with its own dependencies. The designer saves the design as
JSON beside its occupancy grid; the organizer moves the files into the event's
`tracks/generated/`, where `tube_layout` finds the newest. Both are optional:
`tube_layout` needs the `tracks` dependency group, and like every command that writes it
refuses an event folder inside the toolkit. See
[`event_tools/tracks/README.md`](../event_tools/tracks/README.md).

## Decisions and why

| Decision | Why |
|---|---|
| A toolkit that events run, not a template that events copy | Copies drift and fixes never flow back; a template that holds the event's data in its own folders has to be edited to be used. |
| The toolkit is a git submodule of the event, pinned to a commit | An event's site changes only when the event decides; the archived event keeps the exact toolkit, and rules version, it was built with. |
| The built site is a folder of the event repository, served by GitHub Pages as it is | The simplest publishing that works, with no build service; `docs/` because Pages serves only the root or `/docs`. |
| Python for every tool, no Ruby or Jekyll | One language and one installer (`uv`) for everything. |
| `markdown-it-py` and Jinja2 | Standard, maintained libraries; the Markdown reproduces the former sites' anchors and typography. |
| The Event Manager is a web page served locally, not Tk | The former Tk tool depended on the system's Tk and its fonts (tiny, unscalable text with uv's Python); a browser scales, works on every platform, and lets the manager reuse the bracket's JavaScript. |
| Forms come from the schema | The forms, the validation and the format document cannot disagree. |
| An own bracket instead of the Challonge embed | The bracket is the event's own data, drawn by the event's own site in the race's format (multi-car heats, points-series finals), with no outside service. |
| Live results from a public Google Sheet that holds results only | Officials type into a spreadsheet with dropdowns; the page reads the sheet directly, so nothing is rebuilt or republished during the event, and no server is needed. |
| Results are frozen into the event folder afterwards | The archived site must never depend on Google. |
| Ties on points: head-to-head (the owner's ruling) | It reproduces the published IROS 2026 result, which the prototype's "most heat wins first" did not. |
| The structure is stored as text in `bracket.json` | Python cannot run the engine; with the text stored, the sheet, the freeze and the checks read the same bracket the browser draws, and the organizer can edit it. |
| The sheet carries a code of the seeds and structure | A sheet made for another bracket would put results on the wrong races; it is ignored as a whole instead. |
| Names are bound when the sheet is written | The dropdown offers the names of that moment; binding them keeps a renamed team's rows counting. |
| The last complete row of a heat counts; an earlier row never takes its place | An official corrects a heat by adding a complete row below, or by fixing the old row's cells; freezing keeps the same row, so the live page and the frozen archive always show the same results. |
| Names and emails only under `private/`, which git ignores | Event repositories and sites are public; certification needs personal data. |
| The full restyle in roboracer.ai's design language (the owner's ruling) | One look for RoboRacer's sites. The former theme (HTML5 UP "Massively"), its scripts and its credit were removed, pages, content and addresses kept. |
| Logos are page elements; the banner composer was dropped | The hero lays the conference logo over the event's plain photo, so no picture has to be composed for each event; the `banner` command, the `banner_logo_scale` setting and the manager's banner section went with it. |
| Everything bundled, nothing fetched from another host | The site and the manager must look right with no network. |
| The manager on two origins, with a header token and a launch code | A local server is reachable by every page in the browser; these keep other pages, other users of the machine and the event's own pages away from the API. |
| Each tool works alone, the event folder is the only interface | A class race needs only the bracket; the tools can change independently. |

Left for later: qualifying results read from a sheet and turned into seeds; entering
results from the public page; the race schedule read live from a sheet; replacing
pandas in the certification code.

## Open points

- The toolkit has no licence yet: its owner has not chosen one.
- It is not verified that Google Sheets keeps the dropdowns when the `.xlsx` is
  uploaded, nor how Google treats many viewers on one network reading the sheet.
- Tested on Linux only; the Windows wrapper is written but not run.
