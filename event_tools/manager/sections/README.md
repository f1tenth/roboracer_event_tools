# Writing a section of the Event Manager

A section is one item of the Event Manager's navigation. It is made of exactly two
files, and adding them is all it takes; no other file of the manager changes:

| File | What it is |
|---|---|
| `event_tools/manager/sections/<name>.py` | Python module: id, title, position, optional form and API routes |
| `event_tools/manager/ui/sections/<script>.js` | ES module that draws the section in the browser |

The server imports every module of this folder when it starts (`registry.discover`);
restart `event-tools manage` to pick up a new one. A module whose name starts with `_`
is not a section, so `_helpers.py` can hold shared code. A module that fails to
import or breaks the contract still appears in the navigation, in red, with its error,
and the rest of the manager keeps working.

The sections of the core package are Event (10), Dates (20), Timeline (30),
Registration (40), Home (50), Results (60), Resources (70) and Site (120). Planned:
Certification 80, Schedule 90, Bracket 100, Banner 110.

## 1. The Python module

Module-level names the manager reads:

| Name | Required | Meaning |
|---|---|---|
| `ID` | no (defaults to the module name) | Unique id: lower-case letters, digits, `-`, `_`, at most 40 characters. It is the address of the section (`#<ID>`) and the prefix of its routes. Set it explicitly. |
| `TITLE` | yes | Text of the navigation item and the section's heading. |
| `ORDER` | yes | A number; the navigation is sorted by it (then by `ID`). |
| `SCRIPT` | no (defaults to `<ID>.js`) | File name of the UI script in `ui/sections/` (`[A-Za-z0-9_-]+.js`). It must exist. Several sections may share one script. |
| `HELP` | no | One or two sentences shown under the heading. `` `backticks` `` become code. |
| `FORM` | no | Settings of `event.json` the section edits with the shared form (section 3). |
| `ROUTES` | no | API routes of the section (section 2). |
| `STATIC_DIR` | no | A folder of toolkit files (scripts, styles, images) served without the token at `/static/<ID>/<path>`, e.g. the bracket engine. Only for toolkit code, never for event data. |

## 2. Routes

```text
ROUTES = [(method, path, handler), ...]
```

* `method` is `"GET"` or `"POST"`. Use POST for anything that changes a file.
* `path` is lower-case words separated by `/` (`candidates`, `emails/export`). A final
  `/*` matches any rest of the address (`files/*`); the handler gets that rest in
  `req.rest`, already checked like a relative path (no `..`, no hidden names).
* The route answers at `/api/sections/<ID>/<path>`.
* `handler(req)` receives a `Request` (from `event_tools.manager.api`) and returns a
  `dict`, `list`, `str`, number or `None` (answered as JSON, `None` as `{}`), or a
  `Response` for anything else (a file, a CSV download, another status).

The access checks (token, Host, Origin) have been done before a handler runs. Never
add CORS headers. POST handlers of all sections run one at a time, together with the
manager's own writes (settings, uploads, build); GET handlers run in parallel. Keep
handlers short.

`Request` fields:

| Field | Meaning |
|---|---|
| `req.method` | `"GET"` or `"POST"` |
| `req.path` | the path after `/api/sections/<ID>/` |
| `req.rest` | what a trailing `/*` matched, else `""` |
| `req.query` | query string as `{name: value}` (last value wins) |
| `req.headers` | request headers |
| `req.body` | raw body (`bytes`) |
| `req.json()` | the body parsed as JSON, `{}` when empty; answers 400 when it is not JSON |
| `req.event()` | `event.load.load_event(...)`, fresh: settings, teams, bracket, gallery, pages, private, mtimes |
| `req.event_dir` | absolute `Path` of the event folder |
| `req.files` | confined file access, below |

Errors become answers:

| Raise | Answer |
|---|---|
| `ApiError(status, message, **extra)` (from `event_tools.manager.api`) | `status`, `{"error": message, **extra}` |
| `PathRefused` (a path that leaves the event or enters `private/` without leave) | 403 or 400, `{"error"}` |
| `event.load.ChangedOnDisk` | 409, `{"error", "file"}` |
| `FileNotFoundError` | 404 |
| anything else | 500, `{"error", "detail"}` (the traceback) |

`Response` (from `event_tools.manager.api`): `Response.json(data, status=200)`,
`Response.text(text, status=200, content_type=...)`, `Response.file(path,
content_type=None, download_name=None)` (with `download_name` the browser saves it),
`Response.redirect(location)`, or `Response(status, body_bytes, content_type, headers)`.

### Files of the event

`req.files` is an `EventFiles` (from `event_tools.manager.files`). Every method takes a
path relative to the event folder and refuses (`PathRefused`) absolute paths, `..`,
hidden names and symlinks that lead outside. Paths in `private/` need `private=True`;
without it they are refused, so private data is never reached by accident.

| Method | Does |
|---|---|
| `path(rel, private=False)` | the real `Path`, after the checks |
| `exists(rel, private=False)` | `True` when it exists |
| `mtime(rel, private=False)` | modification time, or `None` when missing |
| `read_bytes / read_text / read_json(rel, private=False)` | read (UTF-8 for text) |
| `write_bytes / write_text(rel, data, private=False, expected_mtime=None)` | atomic write; returns the new mtime |
| `write_json(rel, data, private=False, expected_mtime=None)` | written like every event file (`load.dump_json`) |
| `list(rel="", private=False)` | entries `{name, path, type: "file"/"dir", size, mtime}` |

Pass `expected_mtime` (the mtime you or the UI read) to every write of a file that
someone may also edit by hand: a file that changed since raises `ChangedOnDisk` and is
not overwritten. Files written in `private/` are readable by their owner only. For
the event's known files prefer the functions of `event.load`: `save_teams`,
`save_bracket`, `save_gallery`, `save_private` (`private/certification.json`),
`save_page`, each with `expected_mtime`; `req.event().mtimes` holds the loaded times
(keys like `"teams.json"`, `"private/certification.json"`).

Rules for private data: nothing in `private/` is ever served as a file. A route may
return what the UI needs to show (names, ticks, an email draft); it never writes
private data outside `private/`.

### Uploads and downloads

The browser cannot hand over a file's location, so files come in by upload. The UI
calls `context.api.upload("private/<name>.csv", file)` (allowed folders: `images/`,
`maps/`, `private/`; the extensions each takes are in `context.state.uploads`), and a
route then reads `req.files.read_bytes("private/<name>.csv", private=True)`. A file
that exists answers 409 unless `{overwrite: true}` is passed.

For a download, return `Response.file(path, download_name="x.csv")` or
`Response(200, data, "text/csv; charset=utf-8", {"Content-Disposition": 'attachment;
filename="x.csv"'})` from a GET route, and link to it with
`<a href="${context.route.url("export")}">` (the cookie authorises it).

## 3. Settings of `event.json`

A section never writes `event.json` itself. It lists the settings it edits in
`FORM` and draws them with `context.forms.settingsForm(element)`, or saves values with
`context.saveSettings(values)`. Each setting belongs to one section only, so saves of
different sections never overwrite each other.

```text
FORM = [
    ("Group title", ["schedule.timezone_label", "schedule.group_size"]),
    {"title": "Days", "help": "Shown above the field.", "fields": [
        {"key": "schedule.days", "item_label": "day"},
    ]},
]
```

A group is `(title, [entries])` or `{"title", "help", "fields"}`. An entry is a
settings key of `event/schema.py` (`FIELDS`) or a dict with `"key"` and any of:

| Option | Meaning |
|---|---|
| `label` | replaces the schema's label |
| `help` | replaces the schema's help (`""` for none; the default is still shown) |
| `folder` | for a `path` field, or a `list` whose items have one: the folder its file chooser lists and uploads into, e.g. `"images/sponsors"` |
| `date` | name of a computed date (`race`, `qualification`, `track_setup`, ...): the field shows it as a hint |
| `item_label` | for a `list`: the word for one item (`"Add organizer"`) |

The server checks every key at start; an unknown key or option marks the section
broken.

## 4. The UI script

`ui/sections/<SCRIPT>` is an ES module served at `/ui/sections/<SCRIPT>`. It must export

```text
export function mount(element, context)    // may be async
```

`mount` is called once, the first time the section is opened, with an empty `<div>`
under the section's heading. After the event is reloaded from disk it is called again
with the same, emptied element (listeners registered through `onStateChange` are
dropped first). The script may import other files of `ui/sections/` with relative
imports and its own static files from `/static/<ID>/...`. It may not load anything
from another host (the page's Content-Security-Policy blocks it, and the manager must
work offline). Build elements with `context.forms.h`; never put event data into
`innerHTML`.

### `context`

| Member | What it is |
|---|---|
| `section` | this section as the server lists it: `{id, title, order, script, help, form, routes, static, error}` |
| `state` | the loaded state (`GET /api/state`, see `api.py`): `settings` (event.json with defaults), `schema`, `sections`, `mtimes`, `computed_dates`, `problems`, `uploads`, `built`, `event_dir`. It is replaced on reload; read it when needed instead of keeping a copy. |
| `api.get(path, query)` / `api.post(path, body, query)` | JSON requests to any route (`"/api/files"`); they send the token and resolve to the answer's JSON |
| `api.upload(target, file, {overwrite})` | upload a `File`/`Blob` to `target` in the event folder; resolves to `{path, size, mtime}` |
| `api.url(path, query)` | an address for `<img>`, `<a>`, `<iframe>` (the cookie carries the token) |
| `route.get(path, query)` / `route.post(path, body, query)` / `route.url(path, query)` | the same, relative to `/api/sections/<ID>/` |
| `setDirty(flag)` / `isDirty()` | mark the section as having unsaved changes (shown in the navigation; leaving the page then asks first). Set it back to `false` after saving. |
| `message(text, kind)` | a short message at the bottom right; `kind` is `"info"`, `"success"`, `"warning"` or `"error"` (errors stay until closed) |
| `saveSettings(values)` | save `{settings key: value}` into `event.json`; resolves to `{ok: true, warnings}`, `{ok: false, problems}` (422: show them), `{ok: false, conflict: true}` (409: the reload dialog is already open) or `{ok: false}` |
| `showConflict(file)` | open the "changed on disk, reload?" dialog, e.g. when your route answers 409 |
| `onStateChange(callback)` | `callback(state)` after any section saved settings (new `settings`, `computed_dates`, `problems`) |
| `fileUrl(path)` | address of a file of `images/` or `maps/` for a preview |
| `reload()` | reload the event from disk and remount every opened section (asks first when something is unsaved) |
| `forms.h(tag, attrs, ...children)` | create an element; `attrs` may hold `class`, `dataset`, `on<event>` functions; `true` sets a boolean attribute |
| `forms.richText(text)` | nodes for a text with `` `code` `` |
| `forms.getPath(object, "a.b.c")` | the value at a dotted key |
| `forms.renderFields(element, entries, values, {onChange})` | draw fields (entries as in `FORM`, `values` as `{key: value}`); returns a field set |
| `forms.settingsForm(element, {groups, onChange, saveLabel})` | a complete form with Save and Discard, unsaved-changes tracking and 409/422 handling; `groups` default to the section's `FORM`; returns `{element, values(), isDirty(), save(), reset(), showProblems(list), clearProblems()}` |

A field set has `values()` (`{key: value}`), `setValues(values)`, `isDirty()`,
`markClean()`, `reset()`, `showProblems(problems)` (each `{key, level, message}`; returns
the ones that fit no field), `clearProblems()` and `setDates(computed)`. It draws every
field type of the schema: one-line inputs, Markdown text areas, choices, numbers,
check boxes, image paths with a file chooser, upload button and thumbnail, lists with
add, remove and reorder, and maps.

Requests reject with an `ApiError` that has `.status` (0 when the manager did not
answer) and `.data` (the JSON answer, e.g. `.data.problems` on 422, `.data.file` on 409).

CSS classes to reuse: `card` (a panel), `group` (a fieldset panel), `fields` (a grid of
fields), `field`, `label`, `help`, `btn`, `btn primary`, `btn small`, `btn danger`,
`actions` (a row of buttons), `muted`, `notice`, `problem-list` with `li.error` /
`li.warning`.

## 5. Tests

Put the tests of a section next to the manager's, in `tests/manager/`; its
`conftest.py` provides `example_copy` and `starter_copy` (temporary copies of an
event), `run_manager(event_dir)` (a running server and a client with `get`, `post`,
`state()`, `save(values)`) and `client` (the IROS copy, running).

## 6. Example

A section that keeps private notes in `private/notes.txt`. These two files are the
whole section; `tests/manager/test_sections.py` drops exactly them into a copy of the
package and checks that they work.

```python
# sections/notes.py
"""Notes: free-text notes of the organizers, kept in private/notes.txt."""

from ..api import ApiError

ID = "notes"
TITLE = "Notes"
ORDER = 85
SCRIPT = "notes.js"
HELP = "Private notes of the organizers. They are never published."

NOTES = "private/notes.txt"


def read(req):
    if not req.files.exists(NOTES, private=True):
        return {"text": "", "mtime": None}
    return {"text": req.files.read_text(NOTES, private=True),
            "mtime": req.files.mtime(NOTES, private=True)}


def save(req):
    body = req.json()
    if not isinstance(body.get("text"), str):
        raise ApiError(400, "send {\"text\": ..., \"mtime\": ...}")
    mtime = req.files.write_text(NOTES, body["text"], private=True,
                                 expected_mtime=body.get("mtime"))
    return {"mtime": mtime}


ROUTES = [
    ("GET", "notes", read),
    ("POST", "notes", save),
]
```

```javascript
// ui/sections/notes.js
export async function mount(element, context) {
  const { h } = context.forms;
  let saved = await context.route.get("notes");
  const area = h("textarea", { id: "notes-text", rows: 10 }, saved.text);
  const button = h("button", { type: "button", class: "btn primary" }, "Save notes");
  element.append(h("div", { class: "card" },
    h("label", { class: "label", for: "notes-text" }, "Notes"), area,
    h("div", { class: "actions" }, button)));

  area.addEventListener("input", () => context.setDirty(area.value !== saved.text));
  button.addEventListener("click", async () => {
    try {
      const res = await context.route.post("notes", { text: area.value, mtime: saved.mtime });
      saved = { text: area.value, mtime: res.mtime };
      context.setDirty(false);
      context.message("Saved the notes.", "success");
    } catch (e) {
      if (e.status === 409) context.showConflict(e.data.file);
      else context.message(`Not saved: ${e.message}`, "error");
    }
  });
}
```
