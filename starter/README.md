# RoboRacer race: event repository

This repository is one RoboRacer race event: its settings, its teams, its pages and
pictures, and its website, built into `docs/` and served by GitHub Pages. The tools
that build and manage it are the RoboRacer event toolkit, in `roboracer_event_tools/`,
a git submodule pinned to one commit.

## What is here

| File or folder | What it is |
|---|---|
| `event.json` | the event's settings: conference, venue, dates, registration, home page, results page, organizers, schedule settings |
| `teams.json` | the teams, published: name, affiliation, member names |
| `schedule.csv` | the race schedule: `Date, Start, End, Session, Group, Team, Notes` |
| `bracket.json` | the multi-car bracket and its results, once the bracket is set up |
| `gallery.json` | the Photos page's photos and videos, when there are any |
| `pages/` | the event's own pages in Markdown, such as `competition_rules.md` and `faq.md` |
| `images/` | pictures, published as they are; `images/banner.jpg` (or `.png`) is the photo behind the home page's title when its hero video is off (`home.hero_video`), a plain photo with no logos on it |
| `maps/` | track maps, published as they are |
| `tracks/` | working files for planning the track: floor plans, designs, tube layouts; not published |
| `private/` | names and emails: Google Form exports, certification decisions, exported emails; never published, kept out of git |
| `docs/` | the built website; `./event-tools build` rewrites it, so never edit it by hand |
| `roboracer_event_tools/` | the toolkit (a git submodule) |
| `event-tools`, `event-tools.cmd` | the wrappers that run the toolkit on this event |

Every file and setting is described in
`roboracer_event_tools/docs/event-format.md`.

## Running the tools

You need [uv](https://docs.astral.sh/uv/) and git; `uv` fetches Python and everything
else on the first run. After cloning this repository, fetch the toolkit:

```sh
git submodule update --init --recursive
```

(or clone with `git clone --recurse-submodules`). Then, in this folder:

```sh
./event-tools manage     # the Event Manager, in your browser
./event-tools check      # validate every file of the event
./event-tools build      # build the website into docs/
./event-tools serve      # preview the website locally, rebuilding on change
```

On Windows, use `event-tools.cmd` instead of `./event-tools`. `./event-tools -h` lists
every command.

## Public and private

- **The website** is `docs/`: what the pages show, built from the files above.
  `tracks/` and `private/` never reach it.
- **The repository** holds every file except `private/`; when the repository is
  public, all of that is public too. `teams.json` holds team names, affiliations and
  member names, never an email address.
- **`private/`** holds participants' names and email addresses. `.gitignore` keeps it
  out of git, so it exists only on the computer where the Event Manager wrote it: back
  it up yourself. If this repository is private and you want to share the
  certification work through git, you can remove `private/` from `.gitignore`.

## Publishing

After a change:

```sh
./event-tools build
git add .
git commit -m "Describe the change"
git push
```

GitHub Pages serves `docs/` of the `main` branch (**Settings > Pages**: Deploy from a
branch, `main`, `/docs`). A custom domain is set in the Event Manager (Event > Domain):
the build writes it to `docs/CNAME`, and the same domain goes under
**Settings > Pages > Custom domain**.

## Race day

`roboracer_event_tools/docs/race-day.md` explains the results sheet, live results and
freezing the results afterwards; `roboracer_event_tools/docs/officials.md` is a page to
print for the race officials.

## Updating the toolkit

```sh
git submodule update --remote roboracer_event_tools
git -C roboracer_event_tools submodule update --init --recursive
./event-tools build
git add roboracer_event_tools docs
git commit -m "Update the toolkit"
git push
```

The toolkit's own documentation starts at `roboracer_event_tools/README.md`.
