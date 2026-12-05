// The Event Manager application: loads the event, builds the navigation from the
// sections the server reports, and mounts each section's script on first visit.
// The contract between this file and section scripts is in sections/README.md.

import { api, onUnauthorized, startSession, token } from "./api.js";
import * as forms from "./forms.js";

const { h } = forms;
const $ = (sel) => document.querySelector(sel);

const app = {
  state: null,          // GET /api/state
  panes: new Map(),     // section id -> {sec, pane, heading, body, listeners}
  dirty: new Set(),     // ids of sections with unsaved changes
  folders: new Map(),   // folder -> Promise of GET /api/files
  current: null,
  saving: Promise.resolve(),   // saves of event.json run one after the other
};

// What the shared form renderer needs from the application.
const env = {
  get schema() { return app.state.schema; },
  get uploads() { return app.state.uploads; },
  api,
  message,
  fileUrl: contentUrl,
  contentUrl,
  listFolder(folder) {
    if (!app.folders.has(folder)) {
      app.folders.set(folder, api.get("/api/files", { dir: folder })
        .catch((e) => ({ dir: folder, exists: false, files: [], error: e.message })));
    }
    return app.folders.get(folder);
  },
  invalidateFolder(folder) { app.folders.delete(folder); },
};

// The address of an event file (images/..., maps/..., docs/...) on the content origin:
// another port, which serves event files sandboxed and never sees the token.
function contentUrl(path) {
  const c = app.state.content;
  const rel = String(path).replace(/^\/+/, "").split("/").map(encodeURIComponent).join("/");
  return `${location.protocol}//${location.hostname}:${c.port}/${c.prefix}/${rel}`;
}

// ---------------------------------------------------------------------------
// Messages, notices, dialogs
// ---------------------------------------------------------------------------

function message(text, kind = "info") {
  const close = h("button", { type: "button", class: "toast-close", "aria-label": "Dismiss" }, "×");
  const el = h("div", { class: `toast ${kind}` }, h("span", {}, text), close);
  close.addEventListener("click", () => el.remove());
  $("#messages").append(el);
  if (kind !== "error") setTimeout(() => el.remove(), 6000);
}

function notice(title, text, { error = false, action = null } = {}) {
  const main = $("#main");
  main.replaceChildren(h("div", { class: `notice${error ? " error" : ""}` },
    h("h1", {}, title), h("p", {}, forms.richText(text)), action));
  $("#nav").replaceChildren();
}

function showNoAccess() {
  if (app.noAccess) return;
  app.noAccess = true;
  app.dirty.clear();
  notice("Open the address from the terminal",
    "This page needs the address that `event-tools manage` printed when it started; that " +
    "address holds a one-time access key. Open it again (or restart `event-tools manage`).",
    { error: true });
}

function showConflict(file = "event.json") {
  const names = [...app.dirty].map(titleOf);
  $("#conflict-text").textContent =
    `${file} changed on disk since the Event Manager loaded it, so nothing was saved. ` +
    "Reload to see the current version." +
    (names.length ? ` Unsaved changes in ${names.join(", ")} will be lost.` : "");
  const dlg = $("#conflict");
  if (!dlg.open) dlg.showModal();
}

function titleOf(id) {
  const s = app.state.sections.find((x) => x.id === id);
  return s ? s.title : id;
}

// ---------------------------------------------------------------------------
// Header and navigation
// ---------------------------------------------------------------------------

function renderHeader() {
  const ev = (app.state.settings && app.state.settings.event) || {};
  const name = [ev.conference_name, ev.year].filter(Boolean).join(" ");
  $("#event-name").textContent = [name, ev.race_number && `${ev.race_number} Roboracer race`].filter(Boolean).join(" · ");
  $("#event-dir").textContent = app.state.event_dir;
  updateDirtyMarks();
}

function renderNav() {
  const nav = $("#nav");
  nav.replaceChildren();
  for (const sec of app.state.sections) {
    const a = h("a", { href: `#${sec.id}`, dataset: { id: sec.id }, class: sec.error ? "broken" : null,
      title: sec.error ? `This section has a problem: ${sec.error}` : null },
      h("span", {}, sec.title));
    nav.append(h("li", {}, a));
  }
  updateDirtyMarks();
}

function updateDirtyMarks() {
  for (const a of document.querySelectorAll("#nav a")) {
    const dirty = app.dirty.has(a.dataset.id);
    let mark = a.querySelector(".dirty-mark");
    if (dirty && !mark) a.append(h("span", { class: "dirty-mark" }, "unsaved"));
    if (!dirty && mark) mark.remove();
    a.setAttribute("aria-current", a.dataset.id === app.current ? "page" : "false");
  }
  const summary = $("#unsaved-summary");
  const names = [...app.dirty].map(titleOf);
  summary.hidden = names.length === 0;
  summary.textContent = names.length ? `Unsaved changes: ${names.join(", ")}` : "";
  const sec = app.state && app.state.sections.find((s) => s.id === app.current);
  document.title = `${names.length ? "• " : ""}${sec ? `${sec.title} – ` : ""}Event Manager`;
}

function setDirty(id, flag) {
  const had = app.dirty.has(id);
  if (flag) app.dirty.add(id); else app.dirty.delete(id);
  if (had !== !!flag) updateDirtyMarks();
}

// ---------------------------------------------------------------------------
// Sections
// ---------------------------------------------------------------------------

function sectionPath(sec, path) {
  return `/api/sections/${sec.id}/${String(path).replace(/^\/+/, "")}`;
}

// Saves wait for the one before: each sends the modification time the previous one
// returned, so two quick saves never look like a change on disk.
function saveSettings(sec, values) {
  const run = app.saving.then(() => saveNow(sec, values));
  app.saving = run.catch(() => {});
  return run;
}

async function saveNow(sec, values) {
  try {
    const res = await api.post("/api/settings", {
      section: sec.id,
      values,
      expected_mtime: app.state.mtimes["event.json"] ?? null,
    });
    app.state.settings = res.settings;
    app.state.computed_dates = res.computed_dates;
    app.state.problems = res.problems;
    app.state.mtimes["event.json"] = res.mtime;
    stateChanged();
    message(`Saved ${sec.title}.`, "success");
    return { ok: true, warnings: res.warnings || [] };
  } catch (e) {
    if (e.status === 409) {
      showConflict(e.data.file || "event.json");
      return { ok: false, conflict: true };
    }
    if (e.status === 422) {
      message(`${sec.title} was not saved: fix the marked fields.`, "error");
      return { ok: false, problems: e.data.problems || [] };
    }
    message(`${sec.title} was not saved: ${e.message}`, "error");
    return { ok: false };
  }
}

function stateChanged() {
  renderHeader();
  for (const p of app.panes.values()) {
    for (const cb of p.listeners) {
      try { cb(app.state); } catch (e) { console.error(e); }
    }
  }
}

function makeContext(sec, pane) {
  const context = {
    section: sec,
    get state() { return app.state; },
    api,
    route: {
      get: (path, query) => api.get(sectionPath(sec, path), query),
      post: (path, body, query) => api.post(sectionPath(sec, path), body, query),
      download: (path, query, filename) => api.download(sectionPath(sec, path), query, filename),
      url: (path, query) => api.url(sectionPath(sec, path), query),
    },
    download: (path, query, filename) => api.download(path, query, filename),
    setDirty: (flag) => setDirty(sec.id, flag),
    isDirty: () => app.dirty.has(sec.id),
    message,
    saveSettings: (values) => saveSettings(sec, values),
    showConflict,
    onStateChange: (callback) => { pane.listeners.add(callback); },
    contentUrl,
    fileUrl: contentUrl,
    reload: (options) => reload(options),
    forms: {
      h,
      richText: forms.richText,
      getPath: forms.getPath,
      renderFields: (element, entries, values, options) => forms.renderFields(env, element, entries, values, options),
      settingsForm: (element, options) => forms.settingsForm(env, context, element, options),
    },
  };
  return context;
}

function createPane(sec) {
  const headingId = `pane-title-${sec.id}`;
  const heading = h("h1", { id: headingId, tabindex: "-1" }, sec.title);
  const body = h("div", { class: "pane-body" });
  const pane = h("section", { class: "pane", id: `pane-${sec.id}`, "aria-labelledby": headingId, hidden: true },
    h("div", { class: "pane-head" }, heading, sec.help ? h("p", { class: "pane-help" }, forms.richText(sec.help)) : null),
    body);
  $("#main").append(pane);
  return { sec, pane, heading, body, listeners: new Set() };
}

async function mountPane(p) {
  const sec = p.sec;
  p.body.replaceChildren();
  p.listeners = new Set();
  if (sec.error) {
    p.body.append(h("div", { class: "notice error" }, h("p", {}, "This section could not be loaded:"),
      h("pre", { class: "detail" }, sec.error)));
    return;
  }
  try {
    const mod = await import(`/ui/sections/${sec.script}`);
    if (typeof mod.mount !== "function") throw new Error(`ui/sections/${sec.script} does not export mount(element, context)`);
    await mod.mount(p.body, makeContext(sec, p));
  } catch (e) {
    console.error(e);
    p.body.append(h("div", { class: "notice error" }, h("p", {}, `This section failed: ${e.message}`)));
  }
}

async function show(id, { initial = false } = {}) {
  const sections = app.state.sections;
  const sec = sections.find((s) => s.id === id) || sections.find((s) => !s.error) || sections[0];
  if (!sec) return;
  app.current = sec.id;
  if (!initial && location.hash !== `#${sec.id}`) history.replaceState(null, "", `#${sec.id}`);
  let p = app.panes.get(sec.id);
  for (const other of app.panes.values()) other.pane.hidden = other !== p;
  if (!p) {
    p = createPane(sec);
    app.panes.set(sec.id, p);
    await mountPane(p);
  }
  for (const other of app.panes.values()) other.pane.hidden = other !== p;
  updateDirtyMarks();
  if (!initial) p.heading.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

function renderLoadError() {
  const old = document.getElementById("load-error");
  if (old) old.remove();
  const st = app.state;
  if (!st.load_error) return;
  const box = h("div", { class: "notice error", id: "load-error", role: "alert" },
    h("h1", {}, st.settings ? "Some of the event's files cannot be read" : "event.json cannot be read"),
    h("p", {}, st.load_error),
    h("p", {}, st.settings
      ? "The sections below still work. Fix the file in an editor, then reload."
      : "Fix event.json in an editor, then reload. Nothing can be edited until it can be read."),
    h("button", { type: "button", class: "btn", onclick: () => (st.settings ? reload() : location.reload()) },
      "Reload from disk"));
  $("#main").prepend(box);
}

async function reload({ ask = true } = {}) {
  if (ask && app.dirty.size && !window.confirm("Reload the event from disk? Unsaved changes will be lost.")) return;
  try {
    app.state = await api.get("/api/state");
  } catch (e) {
    message(`Could not reload: ${e.message}`, "error");
    return;
  }
  app.folders.clear();
  app.dirty.clear();
  if (!app.state.settings) {
    location.reload();
    return;
  }
  renderHeader();
  renderLoadError();
  for (const p of app.panes.values()) {
    const sec = app.state.sections.find((s) => s.id === p.sec.id);
    if (sec) { p.sec = sec; await mountPane(p); }
  }
  updateDirtyMarks();
  message("Reloaded the event from disk.", "info");
}

// ---------------------------------------------------------------------------
// Start
// ---------------------------------------------------------------------------

async function boot() {
  onUnauthorized(showNoAccess);
  await startSession();
  if (!token()) {
    showNoAccess();
    return;
  }
  try {
    app.state = await api.get("/api/state");
  } catch (e) {
    if (e.status === 401 || e.status === 403) showNoAccess();
    else {
      notice("The event could not be loaded", e.message, {
        error: true,
        action: h("button", { type: "button", class: "btn", onclick: () => location.reload() }, "Try again"),
      });
    }
    return;
  }
  $("#main").replaceChildren();
  renderHeader();
  if (!app.state.settings) {
    renderLoadError();
    return;
  }
  renderNav();
  renderLoadError();
  $("#conflict").addEventListener("close", () => {
    if ($("#conflict").returnValue === "reload") reload({ ask: false });
  });
  window.addEventListener("hashchange", () => show(decodeURIComponent(location.hash.slice(1))));
  window.addEventListener("beforeunload", (ev) => {
    if (app.dirty.size && !app.noAccess) {
      ev.preventDefault();
      ev.returnValue = "";
    }
  });
  await show(decodeURIComponent(location.hash.slice(1)), { initial: true });
}

boot();
