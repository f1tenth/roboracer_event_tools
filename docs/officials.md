# Entering race results: a sheet for the officials

The results go into a Google Sheet. The event's Results page and the screens at the
venue read it about once a minute, so what you type is public within a minute or two.

**The Results tab has one row per heat**, in running order:

| Race | Shown as | Heat | 1st | 2nd | 3rd | 4th | bracket:… |
|---|---|---|---|---|---|---|---|
| A | Race 1, Winners round 1 | 1 | *team* | *team* | *team* | *team* | |
| J | Race 13, Grand final | 1 | *team* | *team* | *team* | *team* | |
| J | Race 14, Grand final | 2 | | | | | |

**Shown as** is the race number of the schedule and the screens. A final run as several
heats has one row per heat; each heat has a race number of its own.

## After each heat

1. Find the heat's row: its **Shown as** race number, or its **Race** and **Heat**.
2. Pick the teams from the dropdowns in finishing order: 1st, 2nd, 3rd, ...
3. Fill **every** place of the heat, each with a **different** team. Every car gets a
   place, also one that did not finish: place it as the rules say.
4. Grey cells with a dash are not used in that race: leave them.
5. Look at the screen: within about a minute the heat shows, and the next races get
   their cars.

## Which row counts, and how to correct a heat

For one race and heat, the row that counts is the **last complete row**: a known race
and heat, every place the race uses filled from the dropdown, all teams different. If
that row names a team that is not one of the cars of that race, the heat shows no result
until a corrected row is added below it; an earlier row never takes its place.

So to correct a mistake, either add a new, complete row for the same race and heat
**below** the old one (copy the old row there, which keeps the dropdowns, and pick the
right places), or fix the cells of the old row.

## Never

- type a team's name by hand: always pick it from the dropdown;
- change the header row (Race, Shown as, Heat, 1st, 2nd, ..., `bracket:…`);
- change the Race or Heat of a row that is there;
- edit the **Teams** tab;
- sort or filter the sheet, or insert rows above the header.

## If a heat does not show up

Tell the organizer. Adding `?check` to the page's address
(`.../results.html?check`) lists every row that does not count and why: a place left
empty, a team named twice, a team that is not in that race (it names the row and the
team), or a race before it that is missing.

## If you also keep the schedule sheet

Write its dates as `2026-10-05`. Dates are never guessed: one such as 05/10/2026, which
could be read two ways, is shown as written and reported as a problem.
