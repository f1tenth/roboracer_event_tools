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
import, exits at import, or breaks the contract still appears in the navigation, in
red, with its error, and the rest of the manager keeps working.

The sections of the core package are Event (10), Dates (20), Timeline (30),
Registration (40), Home (50), Results (60), Resources (70) and Site (120). Planned:
Certification 80, Schedule 90, Bracket 100, Banner 110.

**Two origins.** The manager page and its JSON API live on one port (the manager
origin); they never serve a byte the event controls. The event's `images/`, `maps/` and
built `docs/` are served sandboxed from a second port (the content origin), behind a
random path prefix, without the token. The token exists only in the manager page's
memory and travels only in the `X-Event-Tools-Token` header. Sections keep it that way
by following the rules in sections 2 and 4.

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
| `SETTINGS` | no | Further settings keys the section saves without listing them in `FORM` (section 3). |
| `ROUTES` | no | API routes of the section (section 2). |
| `STATIC_DIR` | no | A folder of toolkit files (scripts, styles, images) served without the token at `/static/<ID>/<path>`, e.g. the bracket engine. Only for toolkit code, never for event data. |

## 2. Routes

```text
ROUTES = [(method, path, handler), ...]
```

* `method` is `"GET"` or `"POST"`. Use POST for anything that changes a file.
* `path` is lower-case words separated by `/` (`candidates`, `emails/export`). A final
  `/*` matches any rest of the address (`files/*`); the handler gets that rest in
  `req.rest`.
* The route answers at `/api/sections/<ID>/<path>`.
* `handler(req)` receives a `Request` (from `event_tools.manager.api`) and returns a
  `dict`, `list`, `str`, number or `None` (answered as JSON, `None` as `{}`), or a
  `Response` for anything else (a file, a CSV download, another status).

The access checks (token, Host, Origin) have been done before a handler runs. POST
handlers of all sections run one at a time, together with the manager's own writes
(settings, uploads, build); GET handlers run in parallel. Keep handlers short. A
request body may be at most `max_upload_bytes` (50 MB) and must arrive within the
request timeout.

`Request` fields:

| Field | Meaning |
|---|---|
| `req.method` | `"GET"` or `"POST"` |
| `req.path` | the path after `/api/sections/<ID>/` |
| `req.rest` | what a trailing `/*` matched, else `""`: text, see below |
| `req.query` | query string as `{name: value}` (last value wins) |
| `req.headers` | request headers |
| `req.body` | raw body (`bytes`) |
| `req.json()` | the body parsed as JSON, `{}` when empty; answers 400 when it is not JSON or holds NaN, Infinity or a number too large |
| `req.event()` | `event.load.load_event(...)`, fresh: settings, teams, bracket, gallery, pages, private, mtimes |
| `req.event_dir` | absolute `Path` of the event folder; do not build file paths from it, use `req.files` |
| `req.files` | confined file access, below |

**`req.rest` is text, not a checked path.** It holds no `..` or hidden name, but it
may name a symlink, or a file in `private/`. Never join `req.rest` to `req.event_dir`
(or to any folder) yourself: resolve it through `req.files`, which follows symlinks
and refuses whatever leaves the event or enters `private/` without `private=True`:

```text
target = req.files.path(f"maps/{req.rest}")          # a real Path, after every check
text = req.files.read_text(f"maps/{req.rest}")       # the same checks, then read
```

Errors become answers:

| Raise | Answer |
|---|---|
| `ApiError(status, message, **extra)` (from `event_tools.manager.api`) | `status`, `{"error": message, **extra}` |
| `PathRefused` (a path that leaves the event or enters `private/` without leave) | 403 or 400, `{"error"}` |
| `event.load.ChangedOnDisk` | 409, `{"error", "file"}` (`file` relative to the event folder) |
| `FileNotFoundError` | 404 |
| anything else, `sys.exit` included | 500, `{"error", "detail"}` (the traceback) |

### What a route may send to the browser

Everything a section returns passes through `api.secure` before it leaves the manager:

* **Private data travels only as JSON under the token**: as the JSON answer of a route
  (which needs the header), never as a file, a URL, a query string or a cookie.
* **JSON, plain text, CSV and raster images** (PNG, JPEG, GIF, WebP, AVIF) are sent as
  they are. **Anything else** (HTML, SVG, XML, scripts, unknown types) is forced to be
  an `attachment`: the browser saves it and never renders it on the manager origin.
* Every answer gets `X-Content-Type-Options: nosniff` and
  `Content-Security-Policy: sandbox; default-src 'none'`, set by the manager; a section
  cannot change them, and `Set-Cookie` and `Access-Control-*` headers are dropped.
* A route must **never build HTML from names or other event data** for the manager's
  page to insert. Return the data as JSON and build elements with
  `context.forms.h` in the script (section 4). HTML that must be shown as HTML (a page
  preview) goes into a frame, never into the manager's page.

`Response` (from `event_tools.manager.api`): `Response.json(data, status=200)`,
`Response.text(text, status=200, content_type=...)`, `Response.file(path,
content_type=None, download_name=None)` (typed by its extension; anything but the
types above, or any file given a `download_name`, is an attachment),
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
| `delete(rel, private=False, expected_mtime=None)` | remove a file, with the checks of a write; a symlink is removed itself, never its target; a folder is refused; returns `False` when nothing was there |
| `list(rel="", private=False)` | entries `{name, path, type: "file"/"dir", size, mtime}` |

`expected_mtime` says what the file must be like for the write to happen:

| `expected_mtime` | The write happens when |
|---|---|
| a number (the mtime you or the UI read) | the file still has that modification time |
| `req.files.ABSENT` (also `files.ABSENT`) | the file does not exist yet (a create, never an overwrite) |
| `None` | always: use it only for files nobody else writes |

Otherwise it raises `ChangedOnDisk` and writes nothing. When the UI loaded a file that
did not exist yet, it holds `null`: map that to `ABSENT`, never to `None`, or two tabs
would overwrite each other (see the example). Folders and files written in `private/`,
`private/` itself included, are readable by their owner only (modes 0700 and 0600)
where the platform has file modes. For the event's known files prefer the functions
of `event.load`: `save_teams`, `save_bracket`, `save_gallery`, `save_private`
(`private/certification.json`), `save_page`, each with `expected_mtime`;
`req.event().mtimes` holds the loaded times (keys like `"teams.json"`).

### Uploads and downloads

The browser cannot hand over a file's location, so files come in by upload. The UI
calls `context.api.upload("private/<name>.csv", file)` (allowed folders: `images/`,
`maps/`, `private/`; the extensions each takes are in `context.state.uploads`), and a
route then reads `req.files.read_bytes("private/<name>.csv", private=True)`. A file
that exists answers 409 unless `{overwrite: true}` is passed.

For a download, return `Response.file(path, download_name="x.csv")` or
`Response(200, data, "text/csv; charset=utf-8", {"Content-Disposition": 'attachment;
filename="x.csv"'})` from a GET route, and save it from the script with
`context.route.download("export")`, which sends the token. A plain link
(`<a href>`, `<img src>`, `<iframe src>`) to a manager route carries no token and is
refused.

## 3. Settings of `event.json`

A section never writes `event.json` itself. It lists the settings it edits in `FORM`
(and, if it saves others without the shared form, in `SETTINGS`) and saves them with
`context.forms.settingsForm(element)` or `context.saveSettings(values)`.

**Each setting belongs to one section.** The registry marks broken a section that
claims a setting (in `FORM` or `SETTINGS`) that a section with a lower `ORDER` already
claims. `POST /api/settings` names its section (`{"section": id, "values": ...,
"expected_mtime": ...}`; `context.saveSettings` adds it) and refuses, with 422, any
key that is not that section's. Saves from the UI are sent one at a time.

```text
FORM = [
    ("Group title", ["schedule.timezone_label", "schedule.group_size"]),
    {"title": "Days", "help": "Shown above the field.", "fields": [
        {"key": "schedule.days", "item_label": "day"},
    ]},
]
SETTINGS = ["schedule.groups"]      # saved by the section's own controls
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
work offline).

Rules that keep the token safe:

* Build elements with `context.forms.h`; **never put event data into `innerHTML`**,
  `insertAdjacentHTML` or `document.write`.
* **HTML made from event content is never inserted into the manager's page.** It is
  shown in a frame served from the **content origin**: `context.contentUrl("docs/...")`
  for the built site, in an `<iframe sandbox="allow-scripts ...">` that leaves out
  `allow-same-origin`. A generated preview with no file under `docs/` may use
  `<iframe sandbox="" srcdoc="...">` (an empty sandbox: no scripts, an opaque origin).
* Images and other files of the event: `context.contentUrl("images/...")` (also
  `maps/...`), never a manager address.
* Never store, log, or put the token into a URL; the API helpers send it.

**A stylesheet of its own.** A section may ship `ui/sections/<name>.css`; it is served
like the section scripts (without the token, as `text/css`) and the page's
Content-Security-Policy allows it (`style-src 'self'`). The script adds it once, at the
start of `mount`; this is the one way to declare a stylesheet:

```text
const href = new URL("./notes.css", import.meta.url).pathname;     // /ui/sections/notes.css
if (!document.querySelector(`link[rel="stylesheet"][href="${href}"]`)) {
  document.head.append(context.forms.h("link", { rel: "stylesheet", href }));
}
```

Prefix its selectors with the section's own class or id: every section shares the page.

### `context`

| Member | What it is |
|---|---|
| `section` | this section as the server lists it: `{id, title, order, script, help, form, routes, static, settings, error}` |
| `state` | the loaded state (`GET /api/state`, see `api.py`): `settings` (event.json with defaults), `load_error`, `schema`, `sections`, `mtimes`, `computed_dates`, `problems`, `uploads`, `built`, `content`, `event_dir`. It is replaced on reload; read it when needed instead of keeping a copy. |
| `api.get(path, query)` / `api.post(path, body, query)` | JSON requests to any route (`"/api/files"`); they send the token and resolve to the answer's JSON |
| `api.upload(target, file, {overwrite})` | upload a `File`/`Blob` to `target` in the event folder; resolves to `{path, size, mtime}` |
| `api.download(path, query, filename)` / `download(...)` | GET with the token and save the answer as a file |
| `api.url(path, query)` | an address string; it carries no token, so the manager answers it only through the helpers above |
| `route.get(path, query)` / `route.post(path, body, query)` / `route.download(path, query, filename)` / `route.url(path, query)` | the same, relative to `/api/sections/<ID>/` |
| `contentUrl(path)` | the address of an event file on the content origin: `images/...`, `maps/...` or `docs/...` (`fileUrl` is the same function) |
| `setDirty(flag)` / `isDirty()` | mark the section as having unsaved changes (shown in the navigation; leaving the page then asks first). Set it back to `false` after saving. |
| `message(text, kind)` | a short message at the bottom right; `kind` is `"info"`, `"success"`, `"warning"` or `"error"` (errors stay until closed) |
| `saveSettings(values)` | save `{settings key: value}` (keys of this section only) into `event.json`; waits for any save before it; resolves to `{ok: true, warnings}`, `{ok: false, problems}` (422: show them), `{ok: false, conflict: true}` (409: the reload dialog is already open) or `{ok: false}` |
| `showConflict(file)` | open the "changed on disk, reload?" dialog, e.g. when your route answers 409 |
| `onStateChange(callback)` | `callback(state)` after any section saved settings (new `settings`, `computed_dates`, `problems`) |
| `reload()` | reload the event from disk and remount every opened section (asks first when something is unsaved) |
| `forms.h(tag, attrs, ...children)` | create an element; `attrs` may hold `class`, `dataset`, `on<event>` functions; `true` sets a boolean attribute |
| `forms.richText(text)` | nodes for a text with `` `code` `` |
| `forms.getPath(object, "a.b.c")` | the value at a dotted key |
| `forms.renderFields(element, entries, values, {onChange})` | draw fields (entries as in `FORM`, `values` as `{key: value}`); returns a field set |
| `forms.settingsForm(element, {groups, onChange, saveLabel})` | a complete form with Save and Discard, unsaved-changes tracking and 409/422 handling; Save sends only the settings that changed; `groups` default to the section's `FORM`; returns `{element, values(), changedValues(), isDirty(), save(), reset(), showProblems(list), clearProblems()}` |

A field set has `values()` (`{key: value}`), `changedValues()` (only the keys whose
value differs from the one loaded), `setValues(values)`, `isDirty()`, `markClean()`,
`reset()`, `showProblems(problems)` (each `{key, level, message}`; returns the ones that
fit no field), `clearProblems()` and `setDates(computed)`. It draws every field type of
the schema: one-line inputs, Markdown text areas, choices, numbers, check boxes, image
paths with a file chooser, upload button and thumbnail, lists with add, remove and
reorder, and maps. A stored value of the wrong type (the text `"true"` for a check
box, a list entry that is not an object) is shown as a problem on its field, and
`values()` gives it back unchanged until the organizer changes that field; prefer
`changedValues()` when saving, so such values are never rewritten.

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
`state()`, `save(values, section=...)` and `content(rel)` for the content origin),
`client` (the IROS copy, running), `chrome` (a DOM dump) and `browser` (a Chrome tab
driven through the DevTools protocol: `goto`, `eval`, `wait`). Open the UI with
`client.server.url + "#<ID>"`.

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
    # null: the page loaded no file, so the file must still not exist
    loaded = body.get("mtime")
    expected = req.files.ABSENT if loaded is None else loaded
    mtime = req.files.write_text(NOTES, body["text"], private=True, expected_mtime=expected)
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
