# The event folder format

<!-- Generated from event_tools/event/schema.py by `uv run python -m event_tools.event.schema`. Do not edit by hand. -->

An event is a folder. Every tool of the toolkit reads and writes files in it, and `event-tools check` validates it.

| File | Content |
|---|---|
| `event.json` | public settings, described below |
| `teams.json` | public team list |
| `schedule.csv` | race schedule: Date, Start, End, Session, Group, Team, Notes |
| `bracket.json` | bracket format, seeds, timing, results source and results (optional) |
| `gallery.json` | photos and videos of the Photos page (optional) |
| `pages/*.md` | the event's own pages, e.g. `competition_rules.md` and `faq.md` |
| `images/, maps/` | published as they are; `images/banner.jpg` (or `images/banner.png`) is the photo behind the home page's hero when the hero video is off (`home.hero_video`): a plain photo, no logos on it |
| `private/` | never published: `certification.json`, form exports, emails |
| `tracks/` | working files for planning the track, not published |
| `docs/` | the built site, output of `event-tools build` |

## `event.json`

Public settings, as one JSON object. `format_version` is 1. A missing setting takes its default; an unknown key is an error. Paths are relative to the event folder.

Types: **text**: one line of text; **markdown**: Markdown text; may use the placeholders; **url**: web address (or `mailto:`), empty for none; **email**: email address; **path**: file path relative to the event folder, empty for none; **date**: date as `YYYY-MM-DD`; **domain**: domain name without `https://`, empty for none; **choice**: one of a fixed set of words; **int**: whole number; **float**: number; **bool**: `true` or `false`; **list**: list of objects; **map**: object mapping text to text.

### `format_version`: Format version

Version of the event folder format. This toolkit reads version 1.

| Key | Type | Default | Description |
|---|---|---|---|
| `format_version` | int | `1` | **Format version.** Always 1 for this toolkit. |

### `event`: Event

The conference that hosts the race, its venue, and how to reach the organizers.

| Key | Type | Default | Description |
|---|---|---|---|
| `event.conference_name` | text | `"CONF"` | **Conference acronym.** e.g. IROS. With the year it forms `{{ conference }}`. |
| `event.conference_full_name` | text | `"Conference Full Name"` | **Conference full name.** Without the year, e.g. IEEE/RSJ International Conference on Intelligent Robots and Systems. |
| `event.year` | text | (empty) | **Year.** e.g. 2026. |
| `event.race_number` | text | `"Nth"` | **Race number.** Which RoboRacer race this is, e.g. 31st. |
| `event.conference_dates` | text | `"Month Day - Day"` | **Conference dates.** As shown on the home page, without the year, e.g. September 27th - 30th. |
| `event.conference_url` | url | (empty) | **Conference website.** |
| `event.conference_logo` | path | (empty) | **Conference logo.** Shown on the home page, over the hero photo, e.g. `images/IROS.png`. |
| `event.venue_name` | text | `"Venue Name"` | **Venue.** |
| `event.location` | text | `"City, Country"` | **Location.** City and country of the venue. |
| `event.venue_url` | url | (empty) | **Venue website.** |
| `event.contact_email` | email | `"contact@roboracer.ai"` | **Contact email.** Shown in the navigation and on the Registration page. |
| `event.domain` | domain | (empty) | **Domain.** Custom domain of the built site, e.g. iros2026-race.roboracer.ai. Written to `docs/CNAME`; empty for none. |

### `home`: Home page

The hero video, the introduction, the race-format text, its picture and the sponsors shown on the home page.

| Key | Type | Default | Description |
|---|---|---|---|
| `home.hero_video` | bool | `true` | **Hero video.** Play roboracer.ai's hero clips behind the title, in the quality the visitor's screen and connection can carry (from roboracer.ai's media storage); off: the photo `images/banner.jpg` (or `.png`) instead. |
| `home.intro` | markdown | (empty) | **Introduction.** The first sentences of the home page, in large type. Empty: "**Fast cars, no drivers.** Teams build a 1:10 scale autonomous race car, program it themselves and race it at {{ conference }}. The goal is simple: be the fastest, and don't crash." |
| `home.format_text` | markdown | (empty) | **Race format.** The text about the race format on the home page, under the introduction. |
| `home.about_image` | path | (empty) | **Picture.** Picture beside the race format, e.g. `images/car.png`. Empty: a RoboRacer car. |
| `home.about_image_alt` | text | (empty) | **Picture description.** What the picture shows, for screen readers. |
| `home.sponsors` | list | `[]` | **Sponsors.** Logos shown under "Sponsored By" on the home page; none hides the section. |

Each element of `home.sponsors`:

| Key | Type | Default | Description |
|---|---|---|---|
| `name` | text | (empty) | **Name.** Used as the logo's alternative text. |
| `logo` | path | (empty) | **Logo.** e.g. `images/sponsors/name.png`. |
| `url` | url | (empty) | **Link.** |

### `dates`: Dates

The race day and how many days before it every other date falls. The timeline shows the dates computed from these.

| Key | Type | Default | Description |
|---|---|---|---|
| `dates.race_day` | date | (empty) | **Race day.** The day of the head-to-head race. Every other date is computed from it. |
| `dates.offsets.qualification` | int | `-1` | **Qualification.** Days relative to the race day (negative = before). From -3650 to 3650. |
| `dates.offsets.team_training` | int | `-2` | **Team training.** Days relative to the race day (negative = before). From -3650 to 3650. |
| `dates.offsets.track_setup` | int | `-3` | **Track setup.** Days relative to the race day (negative = before). From -3650 to 3650. |
| `dates.offsets.orientation_2` | int | `-38` | **Orientation 2.** Days relative to the race day (negative = before). From -3650 to 3650. |
| `dates.offsets.registration_closes` | int | `-40` | **Registration closes.** Days relative to the race day (negative = before). From -3650 to 3650. |
| `dates.offsets.orientation_1` | int | `-66` | **Orientation 1.** Days relative to the race day (negative = before). From -3650 to 3650. |
| `dates.offsets.registration_open` | int | `-113` | **Registration opens.** Days relative to the race day (negative = before). From -3650 to 3650. |

### `competition_days`: Competition days

The four days of the in-person competition, as rows of the timeline. Each date is the race day plus its offset unless overridden.

| Key | Type | Default | Description |
|---|---|---|---|
| `competition_days.track_setup.enabled` | bool | `true` | **Track setup: shown.** Show the "Teams on-site registration and training/practice sessions" row on the timeline. |
| `competition_days.track_setup.date_override` | text | (empty) | **Track setup: date override.** Free text that replaces the computed date. |
| `competition_days.track_setup.time_display` | text | (empty) | **Track setup: time.** Shown after the date when set. |
| `competition_days.team_training.enabled` | bool | `true` | **Team training: shown.** Show the "Training/practice sessions" row on the timeline. |
| `competition_days.team_training.date_override` | text | (empty) | **Team training: date override.** Free text that replaces the computed date. |
| `competition_days.team_training.time_display` | text | (empty) | **Team training: time.** Shown after the date when set. |
| `competition_days.qualification.enabled` | bool | `true` | **Qualification: shown.** Show the "Qualification Time Trials" row on the timeline. |
| `competition_days.qualification.date_override` | text | (empty) | **Qualification: date override.** Free text that replaces the computed date. |
| `competition_days.qualification.time_display` | text | (empty) | **Qualification: time.** Shown after the date when set. |
| `competition_days.race.enabled` | bool | `true` | **Race: shown.** Show the "Head-to-Head Tournament & Award Ceremony" row on the timeline. |
| `competition_days.race.date_override` | text | (empty) | **Race: date override.** Free text that replaces the computed date. |
| `competition_days.race.time_display` | text | (empty) | **Race: time.** Shown after the date when set. |

### `orientation_1`: Orientation 1

The first online orientation session (competition rules overview).

| Key | Type | Default | Description |
|---|---|---|---|
| `orientation_1.description` | text | `"Roboracer Orientation 1 ( Competition Rules overview )"` | **Description.** Title of the session on the timeline. |
| `orientation_1.date_override` | text | (empty) | **Date override.** Free text such as `August 28th`. When set, the computed date is shown struck through next to it. |
| `orientation_1.time_display` | text | `"11:00AM - 12:00PM ET"` | **Time.** Shown after the date, e.g. `11:00 AM - 12:00 PM ET`. |
| `orientation_1.zoom_link` | url | (empty) | **Meeting link.** When set, the session title links to it. |
| `orientation_1.slides_link` | url | (empty) | **Slides link.** Slides of orientation 1, once the session has happened. |
| `orientation_1.video_link` | url | (empty) | **Recording link.** Recording of orientation 1. If it equals the slides link, the timeline links the folder once. |

### `orientation_2`: Orientation 2

The second online orientation session (venue, track, run-of-show).

| Key | Type | Default | Description |
|---|---|---|---|
| `orientation_2.description` | text | `"Roboracer Orientation 2 ( Track set up, Track overview for in-person competition, Teams Training )"` | **Description.** Title of the session on the timeline. |
| `orientation_2.date_override` | text | (empty) | **Date override.** Free text such as `August 28th`. When set, the computed date is shown struck through next to it. |
| `orientation_2.time_display` | text | `"11:00AM - 12:00PM ET"` | **Time.** Shown after the date, e.g. `11:00 AM - 12:00 PM ET`. |
| `orientation_2.zoom_link` | url | (empty) | **Meeting link.** When set, the session title links to it. |
| `orientation_2.slides_link` | url | (empty) | **Slides link.** Slides of orientation 2, once the session has happened. |
| `orientation_2.video_link` | url | (empty) | **Recording link.** Recording of orientation 2. If it equals the slides link, the timeline links the folder once. |

### `registration`: Registration

The registration status, the form links and the participants list.

| Key | Type | Default | Description |
|---|---|---|---|
| `registration.status` | choice: `open`, `closed` | `"closed"` | **Status.** `open` shows a live registration button (when the form link is set). |
| `registration.form_link` | url | (empty) | **Registration form.** |
| `registration.video_demo_form_link` | url | (empty) | **Video demonstration form.** When set, the timeline and the Registration page link to it. |
| `registration.hardware_list_form_link` | url | (empty) | **Hardware list form.** When set, the timeline and the Registration page link to it. |
| `registration.open_date_override` | text | (empty) | **Opening date override.** Free text such as `August 11th`; the computed date is shown struck through. |
| `registration.close_date_override` | text | (empty) | **Closing date override.** Free text such as `September 18th`; the computed date is shown struck through. |
| `registration.fee_note` | markdown | (empty) | **Fee note.** Optional sentence about fees or subsidies on the Registration page. |
| `registration.show_participants` | bool | `true` | **Show participants.** List the teams of `teams.json` on the Registration page. |

### `sim_racing`: Sim Racing League

The simulated racing series that runs alongside the in-person race.

| Key | Type | Default | Description |
|---|---|---|---|
| `sim_racing.enabled` | bool | `false` | **Sim Racing League runs.** Mention the league on the home, Registration and Getting Started pages. |
| `sim_racing.edition` | text | (empty) | **Edition.** e.g. 6th. |
| `sim_racing.website_url` | url | (empty) | **League website.** |
| `sim_racing.registration_url` | url | (empty) | **League registration.** |

### `results`: Results

The Results page. Standings and bracket come from `bracket.json`.

| Key | Type | Default | Description |
|---|---|---|---|
| `results.show_placeholder` | bool | `true` | **Show placeholder.** Show the placeholder text on the Results page. |
| `results.placeholder_text` | text | `"Results will be posted after the competition."` | **Placeholder text.** |
| `results.time_trial_sheet_link` | url | (empty) | **Time trial sheet.** When set, the Results page links to it. |
| `results.intro_text` | markdown | (empty) | **Standings introduction.** Paragraph under "Final Standings" on the Results page. |

### `resources`: Race resources

Extra entries for the list on the Race Resources page.

| Key | Type | Default | Description |
|---|---|---|---|
| `resources.extra_markdown` | markdown | (empty) | **Extra resources.** Markdown list items appended to the list on the Race Resources page. |

### `organizers`: Organizers

The organizers shown on the home page, four per row.

| Key | Type | Default | Description |
|---|---|---|---|
| `organizers` | list | `[]` | **Organizers.** |

Each element of `organizers`:

| Key | Type | Default | Description |
|---|---|---|---|
| `name` | text | (empty) | **Name.** |
| `image` | path | (empty) | **Photo.** Square photo, e.g. `images/organizers/name.jpg`. |
| `profile_url` | url | (empty) | **Profile link.** Personal or institutional page. |
| `title` | text | (empty) | **Title.** e.g. Associate Professor. |
| `department` | text | (empty) | **Department.** |
| `institution` | text | (empty) | **Institution.** |

### `schedule`: Schedule

Settings of the Schedule page. The timetable itself is `schedule.csv`.

| Key | Type | Default | Description |
|---|---|---|---|
| `schedule.timezone_label` | text | `"ET"` | **Time zone label.** Shown in the time column headings. |
| `schedule.group_size` | int | `4` | **Group size.** Teams per practice group when groups are assigned automatically. From 1 to 100. |
| `schedule.groups` | map | `{}` | **Practice groups.** Team id -> group label. |
| `schedule.days` | list | `[]` | **Days.** Ordered days of the Schedule page, shown even before sessions are listed. |

Each element of `schedule.days`:

| Key | Type | Default | Description |
|---|---|---|---|
| `date` | date | (empty) | **Date.** |
| `label` | text | (empty) | **Label.** e.g. Race Day; shown before the day's heading. |

## Placeholders

Text written by the event (`pages/*.md` and the Markdown settings above) may use these placeholders, written as `{{ name }}`. Nothing else is interpreted, and an unknown name is an error. Placeholders inside code are left as they are.

| Placeholder | Replaced with |
|---|---|
| `{{ conference }}` | conference acronym and year, e.g. `IROS 2026` |
| `{{ conference_full }}` | year and full conference name, e.g. `2026 IEEE/RSJ International Conference on Intelligent Robots and Systems` |
| `{{ year }}` | the year, e.g. `2026` |
| `{{ race_number }}` | the race number, e.g. `31st` |
| `{{ venue }}` | the venue name |
| `{{ contact_email }}` | the contact email address |

Links between pages are plain relative addresses such as `rules.html#green-flag` or `competition_rules.html`.

## `pages/*.md`

Each file is one page of the site: `pages/faq.md` becomes `faq.html`. It starts with front matter, a block of `key: value` lines between two `---` lines, followed by the page in Markdown. Headings start at `#`. A page may not reuse the name of a page the toolkit provides (`index`, `timeline`, `race_schedule`, `race_resources`, `roboracer_resources`, `registration`, `results`, `photos`, `rules`, `multi_car_sim`, `bracket`).

| Key | Type | Default | Description |
|---|---|---|---|
| `title` | text | (empty) | Heading of the page and part of the browser title. Required. |
| `short_title` | text | (empty) | Shorter name for the browser title; defaults to the title. |
| `section` | choice | `race` | Navigation item shown as active: `about`, `timeline`, `schedule`, `race`, `f1tenth`, `reg`, `results`, `photos`. |
| `toc` | bool | `false` | The page has a contents list, placed where a line holds only `[[toc]]`. |
| `numbered_headings` | bool | `false` | Headings are numbered like the general rules. |

## `teams.json`

`{"teams": [...]}`, one object per team. Public by definition: names only, never emails.

| Key | Type | Description |
|---|---|---|
| `id` | text | Stable id, assigned once from the name and never changed. Seeds, practice groups and results refer to teams by id. |
| `name` | text | Team name as published. |
| `affiliation` | text | University or organization; may be empty. |
| `members` | list of text | Member names (never emails). |

## `bracket.json`

Optional. When present, the Results page shows the bracket and the standings, and the site gets a full-screen `bracket.html`.

| Key | Type | Description |
|---|---|---|
| `title` | text | Name of the race, for a bracket used without an event. Optional. |
| `format` | object | `cars` (cars per race), `uneven` (`topup` or `bye`), `lfHeats` and `gfHeats` (heats in the losers and grand final), `points` (points per finishing place). |
| `seeds` | list of text | Team ids, best seed first. |
| `scores` | object | Team id -> qualifying score shown beside the seed. Optional. |
| `structure` | text or null | Bracket structure in text form, or `null` to generate it. |
| `order` | list of text or null | Running order of the race ids, or `null` for the default. |
| `timing` | object | `date`, `start` (`HH:MM`), `raceMin`, `heatMin`, `clock` (`12` or `24`), `breaks` (list of `after`, `min`, `label`). |
| `results_source` | object | `csv_url` (the published results sheet as CSV), `refresh_seconds` (15 to 3600), `frozen` (results are final and stored below), `sheet_names` (optional: team name as written in the sheet -> team id), `sheet_code` (optional: the structure code those names belong to, 8 hex digits). |
| `results` | object | Race id -> list of heats, each a list of team ids in finishing order. |

## `gallery.json`

Optional. The Photos page lists these photos and videos.

| Key | Type | Description |
|---|---|---|
| `intro` | text | Sentence above the gallery. |
| `alt` | text | Alternative text of the photos, numbered automatically. |
| `credit` | text | Photo credit under the gallery. |
| `base_url` | url | Where full-size photos (`photos/view/`, `photos/original/`) and full videos (`videos/`) are served from. |
| `zip` | object or null | `file` and `size_mb` of a download of all photos. |
| `videos` | list | `file`, `stem`, `duration`, `size_mb`. The poster and loop are `images/gallery/video/<stem>_poster.jpg` and `<stem>_preview.mp4`. |
| `photos` | list | `file`, `w`, `h`, `size_mb`. The thumbnail is `images/gallery/thumbs/<file>`. |

## `schedule.csv`

Columns `Date, Start, End, Session, Group, Team, Notes`. A row with `Team` filled is a bookable slot; a row without is a shared block. A blank `Date` repeats the day above.
