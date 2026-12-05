# Race day: the bracket and live results

For the organizer and the race officials: how the results of the multi-car races get
from the track to the event's Results page during the races, and into the event's
files afterwards. The officials' part is also a printable page of its own,
[officials.md](officials.md).

Commands are written as run in the event folder through its wrapper (`./event-tools`;
`event-tools.cmd` on Windows).

## How it works

The bracket (which teams race in which race, and in what order) is set up in the
Event Manager and stored in `bracket.json`. Every build puts it on the Results page,
with the standings, and in `bracket.html`, the full-screen bracket for screens at the
venue.

During the races, officials type each heat's finishing order into a Google Sheet,
picking the team names from dropdowns. The Results page and `bracket.html` read that
sheet directly from Google, in the visitor's browser, about once a minute. Nothing is
rebuilt or republished during the event. The sheet holds results only: race, heat and
team names, never a person's name or address.

After the event, the sheet's results are frozen into `bracket.json`, and the archived
site no longer depends on Google.

## Before race day

### 1. Set up the bracket

You need `teams.json` with the teams that race: publish the certified teams from the
Event Manager's Certification section, or write the file by hand. Then, in the Event
Manager's **Bracket** section:

1. **Teams and seeds**: the teams that race, best first (usually by the qualification
   time trial), with their qualifying scores if you want them shown.
2. **Format**: cars per race, what happens when the teams do not divide evenly, heats in
   the losers final and in the grand final, points per place.
3. **Structure**: **Generate** lays the bracket out from the format; you may edit the
   text. Then the running order.
4. **Timing and title**: date, start of the first race, minutes per race and per heat,
   breaks.
5. **Save bracket setup**.

### 2. Make the results sheet

In the Bracket section, **Download the results sheet (.xlsx)**, or run
`./event-tools bracket sheet`, which writes `results_sheet.xlsx` into the event folder
(`--out <file>` writes it elsewhere). Either way the sheet is made from the saved
bracket, so save the setup first; a bracket without a valid structure has no sheet.

The sheet has two tabs:

- **Results**: one row per heat, in running order, with the columns
  - **Race**: the race's id (`A`, `B`, ...), which the bracket keys on;
  - **Shown as**: the race's label for people, such as `Race 3, Winners round 2`. The
    heats of a final are numbered like races: in the IROS bracket the grand final
    (race `J`) is `Race 13` to `Race 16`, heats 1 to 4;
  - **Heat**: the heat's number within its race;
  - **1st**, **2nd**, ...: a dropdown of the teams in each place cell. A race with fewer
    cars than the others has its unused place cells greyed out, with a dash;
  - a last header cell `bracket:<code>`: the code of the bracket the sheet was made for.
- **Teams**: the team names the dropdowns offer.

Making the sheet also records the names it offers in `bracket.json`
(`results_source.sheet_names`). The sheet's rows keep counting when a team is renamed
afterwards. Downloading the sheet again for the same seeds and structure keeps the
names recorded before and adds the current ones, so rows typed with an old name still
count. It refuses, naming both teams, when one name would stand for two teams.

**The sheet belongs to these seeds and this structure.** The code in its header is
computed from them. Change the seeds or the structure afterwards and the pages ignore
the old sheet: you need a new one (download it, upload it, paste its new link). Once
the sheet's link is saved, or results exist, the Event Manager asks before saving such
a change. Changing the running order, the timing or a team's name needs no new sheet:
the sheet keys on race ids and on the names it was made with. A new running order only
puts its **Shown as** labels out of date.

### 3. Put it on Google Sheets

1. In Google Sheets, create a blank spreadsheet, then **File > Import > Upload**, choose
   the `.xlsx`, and pick **Replace spreadsheet**. The result must be a Google Sheet; an
   `.xlsx` file kept as it is in Google Drive cannot be read by the pages.
2. Check that the place cells (1st, 2nd, ...) offer the team names as a dropdown. If they
   do not, select every place cell of the Results tab and set
   **Data > Data validation > Dropdown (from a range)** to `Teams!A2:A<last row>`.
3. **Share**: under General access choose **Anyone with the link**, role **Viewer**.
   Add the officials who will type the results as editors, with their Google accounts.
4. Open the **Results** tab and copy the address from the browser's address bar. It ends
   with `gid=<number>`, which names the tab; the share dialog's link does not.

### 4. Give the link to the bracket

In the Bracket section, paste the address into **Sheet link** and **Save the link**.
**Read every (seconds)** is how often the pages read the sheet: 60 by default, from 15
to 3600. Then press **Check the sheet**: the Event Manager reads the sheet now and lists
every row with what the Results page will make of it. On an empty sheet it answers that
the code matches and that 0 heats count, and lists every row as "Not run yet".

### 5. Build and publish

In the **Results** section, untick **Show placeholder**, or the page keeps saying
"Results will be posted after the competition." above the live results. Then build
(Site section, or `./event-tools build`), commit and push. The published pages carry the
sheet's address from this build on.

### 6. Try it

Before the page with the link is public, or while nobody watches: run
`./event-tools serve`, open `http://127.0.0.1:8000/results.html?check`, type one heat's
result into the sheet, and watch it appear within a minute and the check view count it.
Then clear the row again.

## The race schedule

The Schedule page is made from `schedule.csv`, which you keep in a spreadsheet and
upload in the Event Manager's Schedule section; a change reaches the public page with
the next build and push. Dates in `schedule.csv` are never guessed. Write them as
`2026-10-05`. A date such as 05/10/2026 that could be read two ways is shown as written
and reported as a problem in the Schedule section and by `event-tools check`.

## During the races: filling in the sheet

The officials' rules, also in [officials.md](officials.md):

- **One row per heat.** Find the row by its Race and Heat (the **Shown as** column gives
  the race number of the schedule), and pick each team from the dropdown in finishing
  order: 1st, 2nd, and so on.
- **Fill every place of the heat**, each with a different team: a row with an empty
  place does not count. Place every car, also one that did not finish, where the rules
  put it.
- **A heat not run yet** keeps its places empty.
- **Never retype the header row** (Race, Shown as, Heat, 1st, 2nd, ..., `bracket:<code>`),
  never change the Race or Heat of an existing row, and never edit the Teams tab. Do not
  sort the sheet: which row comes last decides which one counts.
- **Leave the greyed cells with a dash alone.**

**Which row counts.** For one race and heat, the row that counts is the last complete
row: a known race and heat, every place the race uses filled from the dropdown, all
teams different. If that row names a team that is not one of the cars of that race, the
heat shows no result until a corrected row is added below it, and the `?check` view
names the row and the team; an earlier row never takes its place. So an official
corrects a mistake by adding a new, complete row for the same race and heat below the
old one (copying the old row keeps the dropdowns), or by fixing the cells of the old
row. The live page and the frozen archive always show the same results.

## What the public sees

- **Results page** (`results.html`): the standings table (place, team, team members,
  seed, where the team finished; a place not decided yet reads "Open"), then
  **Bracket** with two tabs, the bracket and the running order with start times, and a
  link to the full-screen bracket.
- **`bracket.html`**: full screen for screens at the venue, with the title, the date and
  three tabs, Bracket, Schedule and Standings. The tab is part of the address
  (`bracket.html#schedule`), so a screen can be set to one.
- **A status note**: "Live results" until the first read, then "Live · updated 14:05"
  with the time of the last good read. When a read fails it says
  "Could not update · last update 14:05", and the page keeps showing the last good
  results.
- **How often**: once when the page opens, then every **Read every** seconds (60 by
  default) plus up to 10% at random, so that many screens do not ask at the same
  moment. A page in a hidden tab does not read; it reads again as soon as it is shown.
  A read with no answer within 20 seconds counts as failed.
- **What counts**: a heat that does not count is left out on its own; the races that
  depend on it wait for it, and the rest of the bracket is drawn. Once the sheet has been
  read, the page shows the sheet's results only, in place of any results stored in
  `bracket.json`.

## The check view: `?check`

Add `?check` to the address of the Results page or of `bracket.html`:
`https://<site>/results.html?check`, or `bracket.html?check#schedule` with a tab. An
**Organizer check** panel appears above the bracket. It is not secret (anyone who adds
`?check` sees it), but nobody else sees it by chance.

The panel's lines:

| Line | Means |
|---|---|
| This bracket's sheet code: `bracket:<code>` | the code the sheet's header must carry |
| No results sheet is set: results come from bracket.json. | the build has no sheet link: results are those stored in `bracket.json` |
| Results are frozen: the sheet is not read. | after freezing; results are those stored in `bracket.json` |
| Reading the sheet is switched off here. | only in the Event Manager's own bracket, which never reads the sheet |
| Sheet: `<address>` | the CSV address being read |
| Not read yet. | the first read has not answered yet |
| Last good read 14:05: 12 heats counted. | the time of the last read that worked, and how many heats counted |
| Read failed. *reason* (14:06) | the last read failed; the page shows the results of the last good read |
| Code mismatch. *reason* (14:06) | the sheet was made for another bracket, or has lost its code |
| Every filled-in row counted. | nothing to fix |

Below the lines, two tables appear when they have something to show:

**Rows of the sheet that do not count** (Row, Race, Heat, Not counted because). The row
number is the sheet's own. The reasons:

| Reason | What to do |
|---|---|
| No race id in the Race column. | put the race's id back (it is on the original row) |
| There is no race X in this bracket. | the Race cell holds a wrong id: correct it |
| Race X has heats 1 to 4, not "5". / Race X has one heat, not "2". | correct the Heat cell |
| Not complete: 3rd, 4th are empty. | fill in the missing places |
| "Name" (2nd) is not a team of this bracket. | pick the name from the dropdown instead of typing it |
| "Name" is named twice. | one team holds two places: correct the row |
| "Name" is not in race X. | this complete row names a team that is not one of the race's cars. If it is the heat's last complete row, the heat shows no result, and no earlier row takes its place: add a corrected row below it, or fix its cells. Check the race and heat, and the results of the races before it. |
| The cars of race X are not known yet: a result before it is missing or did not count. | enter or fix the races that feed race X first; the row then counts by itself |
| Replaced by row N. | a later complete row for the same race and heat, row N, is the one that counts (whether or not row N itself names the right cars) |

**Stored results that do not count** (Race, Heat, Left out because): results stored in
`bracket.json` (entered in the Event Manager, or frozen) that the bracket cannot use.
Besides the reasons above, "It places 3 of the 4 cars." and "The places are not
distinct places from 1 to 4." appear here. Correct them in the Event Manager's Bracket
section, then build and publish.

## When the sheet cannot be read

A read that fails leaves the page on the last good results with "Could not update".
`?check` gives the reason. In the Event Manager, **Check the sheet** (Bracket section)
reads the sheet from your computer and judges it row by row by the same rules.

| Reason in the check view | Cause, and what to do |
|---|---|
| The sheet could not be fetched (offline, blocked, or not shared publicly). | The sheet is not shared as "Anyone with the link: Viewer", or this computer has no internet access. Fix the sharing; check the network. |
| The sheet answered with HTTP 401, 403 or 404. | Not shared, or the address is wrong or the sheet deleted. Fix the sharing, or paste the right address and rebuild. |
| The sheet did not answer within 20 seconds. | Google or the network is slow; the page tries again at the next read. |
| The address answered with a web page (HTML), not CSV ... | The link is not a sheet's address (a Drive file link, for example), or the sheet is not shared and Google answered with its sign-in page. Fix the sharing, or paste the sheet's own address, save the link, rebuild, publish. |
| The sheet has no header row with "Race", "Heat" and "1st" columns. | The header was damaged, or the address names the Teams tab: copy the address with the Results tab open. |
| The header row has no "3rd" column, which this bracket needs. Was a header cell typed over? | Restore the header: **File > Version history** in Google Sheets, or retype exactly `3rd`. |
| (Code mismatch) The sheet has no "bracket:\<code>" cell in its header row ... | The code cell was deleted: restore it from the version history. |
| (Code mismatch) The sheet was made for another bracket: its code is bracket:A, this bracket's is bracket:B. ... | The seeds or the structure changed after the sheet was made. Make a new sheet, upload it, paste its link, rebuild, publish; or go back to the seeds and structure the sheet was made for. |
| None of the 5 filled-in rows counted (see the list below), so the last good results stay up. | Every filled-in row has a problem: see the table of rows. |
| The results address is not a web address (http or https). | The saved link is not an address: paste the sheet's address and save the link. |

**If Google cannot be reached for the rest of the event** (the venue's network, for
example), switch to entering results by hand:

1. In the Bracket section, **Freeze the results** if your computer can still read the
   sheet: the sheet's results go into `bracket.json`, and the pages stop reading the
   sheet. If it cannot, clear **Sheet link** and **Save the link** instead; the results
   then come from `bracket.json` alone, so enter the races already run again.
2. Enter each race's result by hand (next section), and build, commit and push after
   each race or as often as you can.
3. If the sheet comes back, **Unfreeze** (in the Bracket section) only after typing the
   results entered by hand into the sheet too: once the pages read the sheet again,
   its results replace the stored ones.

## Results entered in the Event Manager

With no sheet (a small race, or no internet at the venue), results are entered in the
Event Manager and stored in `bracket.json`. In the Bracket section, under **Results**,
click a race in the bracket or the running order, then give each car its place with the
place buttons; **Done** closes the race, **Clear** empties it. A heat is saved to
`bracket.json` as soon as every car has its place ("Results saved at 14:05:12").
Changing an earlier race clears the later results whose cars change. The buttons
**Schedule (CSV)** and **Standings (CSV)** download the running order and the standings.

The published pages show these results only after a build, a commit and a push: the
pages hold `bracket.json` as it was at the build. While a sheet link is saved and the
results are not frozen, the pages read the sheet and its results replace these; the
Event Manager says so above the bracket. Enter results there when there is no sheet,
or after freezing.

## After the event: freeze

1. In the Bracket section, **Freeze the results** (or run `./event-tools bracket freeze`).
   The sheet is read one last time, its results replace the results in `bracket.json`,
   and `results_source.frozen` becomes true: the pages stop reading the sheet. The
   Event Manager lists the rows it skipped; the command only prints how many races it
   stored, so prefer the Event Manager. Freezing is refused, and nothing is changed,
   when the sheet cannot be read, does not match the bracket, or none of its filled-in
   rows counts. It stores exactly what the sheet holds: freeze a sheet that holds every
   result.
2. For each race and heat, freezing keeps the row the live page uses, the last complete
   row, so the frozen page shows the same results as the live one. A heat whose last
   complete row names a team that is not one of the race's cars shows no result on
   either: fix it in the sheet before freezing (`?check` names the row and the team), or
   afterwards in the Event Manager. After freezing, open the built Results page with
   `?check`: the table **Stored results that do not count** must be absent.
3. If you like, write the **Standings introduction** in the Results section: it appears
   under a "Final Standings" heading above the table.
4. Build, commit and push. Until this build is published, the public pages still read
   the sheet; once it is, the sheet can be deleted from Google, and the site stands on
   its own.

**Unfreeze** in the Bracket section makes the pages read the sheet again (after a build
and a push).

## A race without a website (class races)

The bracket works on its own, for a race with no event site such as a class race. The
commands below take the race's folder as their last argument; run them from the toolkit
folder with `uv run` in front (`uv run event-tools bracket serve ~/race3`), or from
anywhere with `uv run --project <toolkit folder> event-tools ...`.

1. **The folder** holds two files. `teams.json` lists the teams; an id is fixed once
   (seeds and results use it) and may simply be the lower-case name:

   ```json
   {"teams": [
     {"id": "team 1", "name": "Team 1"},
     {"id": "team 2", "name": "Team 2"}
   ]}
   ```

   `bracket.json` can start as `{}`. `event-tools check <folder>` warns that there is no
   `event.json`; that is expected.
2. **Set up the bracket**: `event-tools manage <folder>` opens the Event Manager, whose
   Bracket section works on such a folder: seeds (best first), format, structure and
   timing, as in [Set up the bracket](#1-set-up-the-bracket).
3. **The results sheet**: `event-tools bracket sheet <folder>` writes
   `results_sheet.xlsx` into the folder. Upload it and share it as in
   [Put it on Google Sheets](#3-put-it-on-google-sheets): General access **Anyone with
   the link**, role **Viewer**, and the officials as editors. Paste the Results tab's
   address into the Bracket section's **Sheet link**, **Save the link**, and **Check the
   sheet**.
4. **The screen**: on the laptop that drives the screen, run
   `event-tools bracket serve <folder>`. It opens the bracket at
   <http://127.0.0.1:8000/>; press F11 for full screen and leave the command running
   (Ctrl+C stops it). The page reads the sheet about once a minute, and shows changes to
   `bracket.json` on reload. Do not use a `bracket.html` opened as a file for live
   results: such a page cannot read the sheet, and says "Live results cannot be read by
   a page opened as a file. Run `event-tools bracket serve` and open the address it
   prints." With `--host 0.0.0.0`, phones on the same network can watch too, at the
   network address the command prints; anyone on that network can then see the page.
   Add `?check` to the address for the [check view](#the-check-view-check).
5. **During the races** the officials type each heat into the sheet, as in
   [During the races](#during-the-races-filling-in-the-sheet) and on
   [officials.md](officials.md).
6. **Afterwards**: `event-tools bracket freeze <folder>` stores the sheet's results in
   `bracket.json`, and `event-tools bracket export <folder> --out results.html` writes the
   final bracket as one file to keep or send.
