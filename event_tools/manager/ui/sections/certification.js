// Certification: the three Google Form exports in private/, the team list with each
// team's submissions, link safety, ticks and overrides, emails, and publishing the
// certified teams to teams.json.
//
// The page keeps a working copy of private/certification.json. Every decision is sent
// with that copy to the section's `apply` route, which answers with the changed copy and
// the processed result; nothing is written until Save. Export and Publish use the saved
// state, so they wait until the changes are saved.
//
// Names and email addresses arrive only as JSON from this section's routes and are put
// into the page as text nodes, never as HTML.

const FORMS = [
  { id: "registration", label: "Registration form", what: "registrations" },
  { id: "video", label: "Video submission form", what: "video submissions" },
  { id: "hardware", label: "Hardware list form", what: "hardware lists" },
];
const STATUS = {
  waiting: { label: "Waiting", group: "Waiting for review" },
  certified: { label: "Certified", group: "Certified" },
  not_considered: { label: "Not considered", group: "Not considered" },
};
const GROUPS = ["waiting", "certified", "not_considered"];
const WAITING = { registration: "registration match", video: "video tick", hardware: "hardware tick" };
const LINK = { ok: "OK", suspicious: "Suspicious", blocked: "Blocked", no_link: "No link" };
const MATCH = {
  exact: "exact team name", member_email: "member email", member_name: "member name",
  fuzzy: "fuzzy team name", manual: "manual link", none: "no registration match",
};
const REQ = { confirmed: "confirmed", pending: "received, under review", missing: "not received" };
const REQ_LABEL = { registration: "Registration", video: "Video demo", hardware: "Hardware list" };
const EMAIL_FIELDS = [
  ["signature", "Signature", "input", "The name under every email."],
  ["conference_registration_url", "Conference registration address", "input",
    "Where team members register for the conference itself."],
  ["conference_registration_note", "Conference registration note", "textarea",
    "For example the registration category to choose. Shown before the address."],
  ["confirmation_extra", "Extra paragraph for the confirmation", "textarea",
    "For example the prize pool or a travel stipend."],
  ["reminder_extra", "Extra paragraph for the reminder", "textarea", ""],
];

const STYLESHEET = "/ui/sections/certification.css";

function ensureStyles() {
  if (document.querySelector("link[data-cert-css]")) return;
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = STYLESHEET;
  link.dataset.certCss = "1";
  document.head.append(link);
}

/** JSON with object keys sorted, so two copies compare equal whatever their key order. */
function stable(value) {
  if (Array.isArray(value)) return `[${value.map(stable).join(",")}]`;
  if (value && typeof value === "object") {
    return `{${Object.keys(value).sort().map((k) => `${JSON.stringify(k)}:${stable(value[k])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}
const clone = (v) => JSON.parse(JSON.stringify(v));
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
/** True for an http or https address (the only ones a submission link may open). */
function isWeb(url) {
  try {
    return ["http:", "https:"].includes(new URL(String(url)).protocol);
  } catch {
    return false;
  }
}

function safeCsvName(name) {
  const s = String(name).replace(/[\\/:*?"<>|\x00-\x1f]/g, "_").replace(/^[.\s-]+/, "").replace(/[.\s]+$/, "");
  return /\.csv$/i.test(s) ? s : "";
}

let dialogCounter = 0;

export async function mount(element, context) {
  ensureStyles();
  const { h } = context.forms;
  const ui = {
    saved: null,        // the state as saved (the baseline for "unsaved changes")
    work: null,         // the working copy
    mtime: null,        // mtime of private/certification.json when loaded or saved
    exports: [],        // .csv files of private/
    auto: {},           // form -> true when its export was found by name
    notes: [],
    result: null,       // processed result of the working copy
    selected: null,     // key of the team shown in the detail pane
    filter: "all",
    search: "",
    busy: false,
    open: new Set(),    // ids of <details> the organizer opened
    lastExport: null,
    patterns: {},       // form -> the file-name pattern its export is found by
    filesOpen: null,    // the organizer opened (true) or closed (false) the exports card
    autoSelected: false,
  };

  // ---- skeleton -----------------------------------------------------------
  const fileRows = h("div", { class: "cert-file-rows" });
  const fileNotes = h("div", { class: "cert-file-notes" });
  const filesSummary = h("span", { class: "cert-files-summary" });
  const filesHead = h("summary", {}, h("h2", { id: "cert-files-title" }, "Form exports"), filesSummary);
  // Open while an export is missing; once all are read it folds away unless opened.
  filesHead.addEventListener("click", () => { ui.filesOpen = !filesCard.open; });
  const filesCard = h("details", { class: "card cert-files" }, filesHead,
    h("p", { class: "muted" }, "Download each Google Form's responses as CSV and upload them here; they go into ",
      h("code", {}, "private/"), ", which is never published. Exports already in ", h("code", {}, "private/"),
      " with the usual names are found automatically. Columns are read by position, so keep the forms' question order."),
    fileRows, fileNotes);

  const btn = (label, cls, onclick) => h("button", { type: "button", class: `btn ${cls || ""}`.trim(), onclick }, label);
  const processBtn = btn("Process", "primary", () => busy(() => run([])));
  const saveBtn = btn("Save", "primary", () => busy(save));
  const discardBtn = btn("Discard changes", "", () => discard());
  const addTeamBtn = btn("Add manual team…", "", () => addManualTeam());
  const settingsBtn = btn("Email settings…", "", () => emailSettings());
  const exportBtn = btn("Export emails…", "", () => busy(exportEmails));
  const publishBtn = btn("Publish teams…", "", () => busy(publishPreview));
  const saveStatus = h("span", { class: "cert-save-status", "aria-live": "polite" });
  const toolbar = h("div", { class: "cert-toolbar", role: "toolbar", "aria-label": "Certification actions" },
    processBtn, saveBtn, discardBtn, h("span", { class: "cert-sep", "aria-hidden": "true" }),
    addTeamBtn, settingsBtn, exportBtn, publishBtn, saveStatus);

  const summary = h("div", { class: "cert-summary", "aria-live": "polite" });

  const filterBar = h("div", { class: "cert-filters", role: "group", "aria-label": "Show teams" });
  const search = h("input", { type: "text", class: "cert-search", placeholder: "Search teams, members, emails",
    "aria-label": "Search teams", autocomplete: "off", spellcheck: "false", "data-fk": "search" });
  search.addEventListener("input", () => { ui.search = search.value; renderItems(); });
  const items = h("div", { class: "cert-items" });
  const listCol = h("section", { class: "cert-list", "aria-label": "Teams" },
    h("div", { class: "cert-list-head" }, filterBar, search), items);
  const detailCol = h("div", { class: "cert-detail-col" });
  const root = h("div", { class: "cert" }, filesCard, toolbar, summary,
    h("div", { class: "cert-main" }, listCol, detailCol));
  element.append(root);

  // ---- requests -------------------------------------------------------------

  // Requests run one after the other, each on the working copy as the previous one
  // left it, so a click made while a request is under way is queued, not lost.
  let queue = Promise.resolve();
  let pending = 0;
  function busy(fn) {
    pending += 1;
    ui.busy = true;
    updateToolbar();
    const job = queue.then(fn).catch((e) => { fail("Not done", e); }).finally(() => {
      pending -= 1;
      ui.busy = pending > 0;
      updateToolbar();
    });
    queue = job;
    return job;
  }

  function fail(prefix, e) {
    context.message(`${prefix}: ${e.message}`, "error");
  }

  async function loadState() {
    const st = await context.route.get("state");
    ui.broken = st.broken;
    ui.mtime = st.mtime;
    if (st.broken) return;
    ui.saved = clone(st.config);
    ui.work = clone(st.config);
    ui.mtime = st.mtime;
    ui.exports = st.exports || [];
    ui.auto = st.auto || {};
    ui.notes = st.notes || [];
    ui.patterns = st.patterns || {};
  }

  /** Apply decisions to the working copy and process it (nothing is written). */
  async function run(actions) {
    let res;
    try {
      res = await context.route.post("apply", { config: ui.work, actions });
    } catch (e) {
      fail("Not done", e);
      return null;
    }
    ui.work = res.config;
    ui.result = res.result;
    if (res.select) ui.selected = res.select;
    if (ui.selected && !ui.result.teams.some((t) => t.key === ui.selected)) ui.selected = null;
    if (!ui.selected && !ui.autoSelected && ui.result.teams.length) {
      // The first time, open the first team in the list's order.
      ui.autoSelected = true;
      const first = GROUPS.map((g) => ui.result.teams.find((t) => t.status === g)).find(Boolean);
      ui.selected = first ? first.key : null;
    }
    context.setDirty(stable(ui.work) !== stable(ui.saved));
    render();
    return res;
  }

  const act = (...actions) => busy(() => run(actions));

  async function save() {
    try {
      const res = await context.route.post("save", { config: ui.work, mtime: ui.mtime });
      ui.saved = clone(res.config);
      ui.work = clone(res.config);
      ui.mtime = res.mtime;
      ui.auto = {};
      context.setDirty(false);
      render();
      context.message("Saved the certification decisions.", "success");
    } catch (e) {
      if (e.status === 409) context.showConflict(e.data.file || "private/certification.json");
      else fail("Not saved", e);
    }
  }

  function discard() {
    if (!window.confirm("Discard the unsaved certification changes?")) return;
    busy(() => {
      ui.work = clone(ui.saved);
      return run([]);
    });
  }

  // ---- rendering ------------------------------------------------------------

  function render() {
    const active = document.activeElement;
    const fk = active && root.contains(active) && active.dataset ? active.dataset.fk : null;
    renderFiles();
    renderSummary();
    renderList();
    renderDetail();
    updateToolbar();
    if (fk) {
      const again = root.querySelector(`[data-fk="${CSS.escape(fk)}"]`);
      if (again && again !== document.activeElement) again.focus({ preventScroll: true });
    }
  }

  function updateToolbar() {
    const dirty = context.isDirty();
    const processed = !!ui.result;
    processBtn.textContent = processed ? "Reprocess" : "Process";
    processBtn.disabled = ui.busy;
    saveBtn.disabled = ui.busy || !dirty;
    discardBtn.disabled = ui.busy || !dirty;
    for (const b of [addTeamBtn, settingsBtn]) b.disabled = ui.busy || !ui.work;
    for (const b of [exportBtn, publishBtn]) {
      b.disabled = ui.busy || dirty || !processed;
      b.title = dirty ? "Save first: export and publish use the saved decisions." : "";
    }
    saveStatus.className = `cert-save-status${dirty ? " dirty" : ""}`;
    saveStatus.textContent = dirty ? "Unsaved changes: export and publish wait until you save."
      : ui.mtime ? "All changes saved." : "Nothing saved yet.";
  }

  function details(id, summaryText, children, { open = false, cls = "" } = {}) {
    const el = h("details", { class: cls, open: ui.open.has(id) || open || null }, h("summary", {}, summaryText), children);
    el.addEventListener("toggle", () => { if (el.open) ui.open.add(id); else ui.open.delete(id); });
    return el;
  }

  // Form exports
  function renderFiles() {
    fileRows.replaceChildren();
    for (const f of FORMS) {
      const current = (ui.work && ui.work.csv_paths[f.id]) || "";
      const matching = ui.exports.filter((x) => x.matches.includes(f.id));
      const others = ui.exports.filter((x) => !x.matches.includes(f.id));
      const option = (x) => h("option", { value: x.path }, x.name);
      const id = `cert-file-${f.id}`;
      const select = h("select", { id, "data-fk": `file-${f.id}` },
        h("option", { value: "" }, "(no file chosen)"),
        matching.length ? h("optgroup", { label: "With the usual name" }, matching.map(option)) : null,
        others.length ? h("optgroup", { label: "Other CSV files in private/" }, others.map(option)) : null);
      if (current && !ui.exports.some((x) => x.path === current)) select.append(h("option", { value: current }, current));
      select.value = current;
      select.addEventListener("change", () => act({ type: "files", form: f.id, path: select.value }));
      const input = h("input", { type: "file", accept: ".csv,text/csv", hidden: true, tabindex: "-1" });
      input.addEventListener("change", () => {
        const file = input.files && input.files[0];
        input.value = "";
        if (file) busy(() => upload(f, file));
      });
      const uploadBtn = h("button", { type: "button", class: "btn small", "data-fk": `upload-${f.id}`,
        "aria-label": `Upload the ${f.label} export`, onclick: () => input.click() }, "Upload…");
      const entry = ui.exports.find((x) => x.path === current);
      let note;
      if (!current) note = `No file chosen. A file of private/ named like “${ui.patterns[f.id] || ""}” is found automatically.`;
      else if (ui.auto[f.id]) note = "Found automatically (saved with the next Save).";
      else note = entry ? `${(entry.size / 1024).toFixed(1)} kB, changed ${new Date(entry.mtime * 1000).toLocaleString()}` : "";
      const count = ui.result && current ? ui.result.counts[{ registration: "registrations", video: "videos", hardware: "hardware" }[f.id]] : null;
      fileRows.append(h("div", { class: "cert-file-row" },
        h("label", { class: "label", for: id }, f.label),
        select, h("span", { class: "cert-file-actions" }, uploadBtn, input),
        h("p", { class: "cert-file-note" }, count !== null ? `${plural(count, "response")} read. ` : "", note)));
    }
    fileNotes.replaceChildren(...ui.notes.map((n) => h("p", { class: "cert-note" }, n)));
    const chosen = FORMS.filter((f) => ui.work && ui.work.csv_paths[f.id]).length;
    const r = ui.result;
    filesSummary.textContent = chosen < FORMS.length
      ? `${chosen} of ${FORMS.length} chosen: ${FORMS.filter((f) => !ui.work.csv_paths[f.id]).map((f) => f.label.toLowerCase()).join(", ")} missing`
      : r && !r.error ? `${r.counts.registrations} registrations, ${r.counts.videos} video submissions, ${r.counts.hardware} hardware lists`
        : "3 of 3 chosen";
    const needed = chosen < FORMS.length || !!(r && r.error) || ui.notes.length > 0;
    filesCard.open = ui.filesOpen ?? needed;
  }

  async function upload(form, file) {
    const name = safeCsvName(file.name);
    if (!name) {
      context.message("Choose a .csv file: the form's responses downloaded as CSV.", "error");
      return;
    }
    const target = `private/${name}`;
    try {
      await context.api.upload(target, file);
    } catch (e) {
      if (e.status !== 409) { fail("Not uploaded", e); return; }
      if (!window.confirm(`${target} exists already. Replace it with the file you chose?`)) return;
      try {
        await context.api.upload(target, file, { overwrite: true });
      } catch (e2) { fail("Not uploaded", e2); return; }
    }
    try {
      ui.exports = (await context.route.get("files")).exports;
    } catch (e) { fail("Could not list private/", e); }
    await run([{ type: "files", form: form.id, path: target }]);
    context.message(`Uploaded ${target}.`, "success");
  }

  // Summary
  function renderSummary() {
    const r = ui.result;
    summary.replaceChildren();
    if (!r) {
      summary.append(h("p", { class: "muted" }, ui.busy ? "Processing…"
        : "Not processed yet. Choose the exports above, then press Process."));
      return;
    }
    if (r.error) summary.append(h("p", { class: "cert-error", role: "alert" }, r.error));
    const c = r.counts;
    summary.append(h("p", { class: "cert-summary-line" },
      h("strong", {}, `${c.registered} registered`), " · ",
      h("strong", {}, plural(c.candidates, "candidate")), " · ",
      h("strong", { class: "cert-ok" }, `${c.certified} certified`), " · ",
      `${c.waiting} waiting for review`, " · ", `${c.not_considered} not considered`));
    const missing = r.missing.map((f) => FORMS.find((x) => x.id === f).what);
    summary.append(h("p", { class: "muted cert-summary-sub" },
      `Read ${plural(c.registrations, "registration")}, ${plural(c.videos, "video submission")} and ${plural(c.hardware, "hardware list")}.`,
      missing.length ? ` No export chosen for ${missing.join(" and ")}.` : "",
      c.ignored ? ` ${plural(c.ignored, "submission")} ignored.` : "",
      " Candidates have both a video and a hardware list; a candidate is certified once both are ticked and it is matched to a registration."));
    if (r.orphans.length) summary.append(orphanCard(r.orphans));
    if (ui.lastExport) summary.append(h("p", { class: "cert-note" }, ui.lastExport));
  }

  /** Decisions whose team key matches no registered team (a team renamed in a later
   * export), with a way to attach them to the team they belong to. */
  function orphanCard(list) {
    const regs = ui.result.registrations;
    return h("div", { class: "cert-note", role: "region", "aria-label": "Decisions without a team" },
      h("p", {}, h("strong", {}, `${plural(list.length, "team key")} with decisions ${list.length === 1 ? "matches" : "match"} no registered team.`),
        " A team was probably renamed in a later export. Attach the decisions to the team they belong to: "
        + "they move there, and the team keeps the id it was published under."),
      h("ul", { class: "problem-list" }, list.map((o) => {
        const what = [];
        const ticked = ["video", "hardware"].filter((f) => o.ticks[f]);
        if (ticked.length) what.push(`ticks (${ticked.join(", ")})`);
        if (o.members.added || o.members.removed) what.push(`member edits (${o.members.added} added, ${o.members.removed} removed)`);
        if (o.links) what.push(plural(o.links, "manual link"));
        const id = `cert-attach-${o.key}`;
        const sel = h("select", { id, "data-fk": `attach-${o.key}` }, h("option", { value: "" }, "Attach to…"),
          regs.map((x) => h("option", { value: x.key }, x.name)));
        const attach = h("button", { type: "button", class: "btn small", "data-fk": `attach-btn-${o.key}` }, "Attach");
        attach.addEventListener("click", () => {
          if (!sel.value) { context.message("Choose the team first.", "warning"); return; }
          act({ type: "attach", from: o.key, to: sel.value });
        });
        return h("li", { class: "warning" }, h("code", {}, o.key), `: ${what.join(", ") || "decisions"}.`,
          h("div", { class: "cert-link-row" },
            h("label", { class: "sr-only", for: id }, `Team for the decisions of ${o.key}`), sel, attach));
      })));
  }

  // Team list
  function teamName(t) {
    return t.registered || !t.submitted_name ? t.name : t.submitted_name;
  }

  function statusText(t) {
    if (t.status === "certified") return "Certified";
    if (t.status === "waiting") {
      return `Waiting for ${t.waiting_for.map((w) => WAITING[w]).join(", ")}`
        + (t.notes.length ? " (newer submission since the tick)" : "");
    }
    return `Not considered: ${t.reason.toLowerCase()}`;
  }

  function haystack(t) {
    return [t.name, t.submitted_name, t.affiliation, t.leader.email,
      ...t.members.map((m) => `${m.name} ${m.email}`)].join(" ").toLowerCase();
  }

  function renderList() {
    const r = ui.result;
    listCol.hidden = !r;
    if (!r) return;
    const counts = { all: r.teams.length, waiting: 0, certified: 0, not_considered: 0 };
    for (const t of r.teams) counts[t.status] += 1;
    filterBar.replaceChildren(...["all", ...GROUPS].map((f) => h("button", {
      type: "button", class: "cert-filter", "aria-pressed": String(ui.filter === f), "data-fk": `filter-${f}`,
      onclick: () => { ui.filter = f; renderList(); },
    }, f === "all" ? "All" : STATUS[f].label, h("span", { class: "cert-count" }, String(counts[f])))));
    if (search.value !== ui.search) search.value = ui.search;
    renderItems();
  }

  function renderItems() {
    const r = ui.result;
    if (!r) return;
    const q = ui.search.trim().toLowerCase();
    const shown = r.teams.filter((t) => (ui.filter === "all" || t.status === ui.filter) && (!q || haystack(t).includes(q)));
    items.replaceChildren();
    if (!shown.length) {
      items.append(h("p", { class: "muted cert-none" }, r.teams.length ? "No team matches." : "No teams yet."));
      return;
    }
    for (const g of GROUPS) {
      const teams = shown.filter((t) => t.status === g);
      if (!teams.length) continue;
      items.append(h("h3", { class: "cert-group" }, `${STATUS[g].group} (${teams.length})`),
        h("ul", { class: "cert-teams" }, teams.map(teamItem)));
    }
  }

  function teamItem(t) {
    return h("li", {}, h("button", {
      type: "button", class: "cert-team", "aria-current": t.key === ui.selected ? "true" : null,
      "data-fk": `team-${t.key}`, dataset: { key: t.key }, onclick: () => select(t.key),
    },
    h("span", { class: "cert-team-top" }, h("span", { class: "cert-team-name" }, teamName(t)),
      t.manual ? h("span", { class: "cert-chip" }, "manual") : null),
    h("span", { class: "cert-team-sub" }, t.affiliation || (t.registered ? "No affiliation" : "Not matched to a registration")),
    h("span", { class: `cert-status cert-status-${t.status}` }, statusText(t))));
  }

  function select(key) {
    ui.selected = key;
    renderItems();
    renderDetail();
    if (window.matchMedia("(max-width: 64rem)").matches) detailCol.scrollIntoView({ block: "start" });
  }

  // Detail pane
  function renderDetail() {
    const r = ui.result;
    const t = r && r.teams.find((x) => x.key === ui.selected);
    if (!t) {
      detailCol.replaceChildren(r ? h("div", { class: "card cert-empty" },
        h("p", {}, r.teams.length ? "Select a team in the list to check its submissions." : "No teams yet: choose the exports, or add a manual team."),
        r.ignored.length ? ignoredCard(r.ignored) : null) : "");
      return;
    }
    detailCol.replaceChildren(h("article", { class: "card cert-detail", "aria-labelledby": "cert-detail-title" },
      header(t),
      formBlock(t, "video"),
      formBlock(t, "hardware"),
      membersBlock(t),
      emailBlock(t),
      t.manual ? h("section", { class: "cert-block" },
        h("div", { class: "actions" }, h("button", { type: "button", class: "btn danger", "data-fk": "manual-remove",
          onclick: () => removeManualTeam(t) }, "Remove manual team"))) : null));
  }

  function chip(text, cls = "") {
    return h("span", { class: `cert-chip ${cls}`.trim() }, text);
  }

  function header(t) {
    const leader = t.leader.email ? `${t.leader.name || "(no name)"} <${t.leader.email}>` : t.leader.name;
    return h("header", { class: "cert-detail-head" },
      h("div", { class: "cert-title-row" },
        h("h2", { id: "cert-detail-title", tabindex: "-1" }, teamName(t)),
        t.manual ? chip("manual") : null,
        h("span", { class: `cert-status-chip cert-status-chip-${t.status}` }, STATUS[t.status].label)),
      h("p", { class: "cert-meta" }, t.affiliation || "No affiliation", " · ",
        t.registered ? `Registered by ${leader || "(no name)"}`
          : h("strong", { class: "cert-warn" }, "Not matched to a registration")),
      h("p", { class: "cert-meta" }, statusText(t),
        !t.registered ? ". Link its submissions to a registration below, or add the team by hand." : "."),
      !t.registered && t.name !== t.submitted_name ? h("p", { class: "muted cert-meta" }, `Team key: ${t.key}`) : null);
  }

  function formBlock(t, form) {
    const label = form === "video" ? "Video demo" : "Hardware list";
    const subs = t.submissions[form];
    const ignored = t.ignored[form];
    const counted = subs.find((s) => s.counts);
    const others = subs.filter((s) => !s.counts);
    const ticked = t[`${form}_satisfied`];
    const tickId = `cert-tick-${form}`;
    const tick = h("input", { type: "checkbox", id: tickId, "data-fk": `tick-${form}`, checked: ticked || null,
      disabled: (!ticked && !subs.length && !t.manual) || null });
    tick.addEventListener("change", () => act({ type: "tick", team: t.key, form, value: tick.checked }));
    const headingId = `cert-form-${form}`;
    let stale = null;
    if (t.stale[form]) {
      const approved = [...subs, ...ignored].find((s) => s.id === t.reviewed[form]);
      stale = h("p", { class: "cert-note", role: "status" },
        `The tick approved the ${label.toLowerCase()} ${approved ? `of ${approved.when}` : "submitted earlier"}; `
        + "a newer one was submitted after the tick, so it no longer counts. Check the one that counts now and tick again "
        + "(or ignore the newer one).");
    }
    return h("section", { class: "cert-block cert-form", "aria-labelledby": headingId },
      h("div", { class: "cert-form-head" },
        h("h3", { id: headingId }, label),
        h("label", { class: `cert-tick${ticked ? " on" : ""}`, for: tickId }, tick, `${label} satisfied`)),
      stale,
      counted ? subCard(t, counted, { counted: true })
        : h("p", { class: "muted" }, t.manual ? "Added by hand: no submission needed." : `No ${label.toLowerCase()} submitted.`),
      others.length ? details(`older-${t.key}-${form}`, `${plural(others.length, "other submission")} (only one counts)`,
        others.map((s) => subCard(t, s)), { cls: "cert-more" }) : null,
      ignored.length ? details(`ignored-${t.key}-${form}`, `${plural(ignored.length, "ignored submission")}`,
        ignored.map((s) => subCard(t, s, { ignored: true })), { cls: "cert-more" }) : null);
  }

  function badge(status, reasons) {
    return h("span", { class: `cert-badge cert-badge-${status}` },
      h("strong", {}, LINK[status] || status), h("span", {}, reasons.join("; ")));
  }

  function subCard(t, s, { counted = false, ignored = false } = {}) {
    const primary = s.links[0];
    const buttons = [];
    s.links.forEach((link, i) => {
      buttons.push(h("button", { type: "button", class: "btn small", "data-fk": `open-${s.id}-${i}`,
        disabled: (!isWeb(link.url) || link.status === "blocked" || link.status === "no_link") || null,
        onclick: () => confirmOpen(link) }, s.links.length > 1 ? `Open link ${i + 1}` : "Open link"));
    });
    if (primary) {
      buttons.push(h("button", { type: "button", class: `btn small${s.malicious ? "" : " danger"}`, "data-fk": `mal-${s.id}`,
        onclick: () => act({ type: "malicious", submission: s.id, value: !s.malicious }) },
      s.malicious ? "Unmark malicious" : "Mark malicious"));
    }
    if (ignored) {
      buttons.push(h("button", { type: "button", class: "btn small", "data-fk": `ign-${s.id}`,
        onclick: () => act({ type: "ignore", submission: s.id, value: false }) }, "Restore submission"));
    } else {
      buttons.push(h("button", { type: "button", class: "btn small", "data-fk": `ign-${s.id}`,
        onclick: () => {
          if (window.confirm("Ignore this submission? It is set aside as redundant, and the next-latest submission, if any, takes over. You can restore it later.")) {
            act({ type: "ignore", submission: s.id, value: true });
          }
        } }, "Ignore submission"));
      if (!counted) {
        buttons.push(h("button", { type: "button", class: "btn small", "data-fk": `count-${s.id}`,
          onclick: () => act({ type: "choose", submission: s.id }) }, "Count this one"));
      }
    }
    const from = s.submitter_email ? `${s.submitter_name || "(no name)"} <${s.submitter_email}>` : (s.submitter_name || "(no name)");
    return h("div", { class: `cert-sub${counted ? " counted" : ""}${ignored ? " ignored" : ""}` },
      h("div", { class: "cert-sub-head" },
        counted ? chip("Counts", "cert-chip-accent") : null,
        ignored ? chip("Ignored") : null,
        h("span", { class: "cert-when" }, s.when),
        h("span", {}, `by ${from}`)),
      h("p", { class: "cert-sub-match" }, "Team as submitted: ", h("q", {}, s.team_name || "(empty)"), " · matched by ",
        h("span", { class: `cert-match cert-match-${s.match}` }, MATCH[s.match] || s.match_reason),
        s.match_reason && !["exact", "manual", "none"].includes(s.match) ? h("span", { class: "muted" }, ` (${s.match_reason})`) : null),
      h("div", { class: "cert-raw" },
        h("span", { class: "cert-raw-label" }, s.links.length ? "Submitted link" : "Submitted answer"),
        h("code", {}, s.raw || "(empty)")),
      h("div", {}, badge(s.status, s.reasons)),
      h("div", { class: "actions" }, buttons),
      ignored ? null : linkChooser(t, s));
  }

  function linkChooser(t, s) {
    const regs = ui.result.registrations;
    const id = `cert-link-${s.id}`;
    const sel = h("select", { id, "data-fk": `linksel-${s.id}` }, h("option", { value: "" }, "Choose a registration…"),
      regs.map((r) => h("option", { value: r.key }, r.name)));
    const apply = h("button", { type: "button", class: "btn small", "data-fk": `link-${s.id}`, onclick: () => {
      if (!sel.value) { context.message("Choose a registration first.", "warning"); return; }
      act({ type: "link", submission: s.id, team: sel.value });
    } }, "Link");
    const unlink = s.manual_link ? h("button", { type: "button", class: "btn small", "data-fk": `unlink-${s.id}`,
      onclick: () => act({ type: "link", submission: s.id, team: null }) }, "Remove manual link") : null;
    return details(`link-${s.id}`, "Link this submission to a registration", [
      h("div", { class: "cert-link-row" }, h("label", { class: "sr-only", for: id }, "Registration"), sel, apply, unlink)],
    { cls: "cert-link", open: s.match === "none" });
  }

  function membersBlock(t) {
    const name = h("input", { type: "text", placeholder: "Name", "aria-label": "New member's name", "data-fk": "member-name" });
    const mail = h("input", { type: "email", placeholder: "Email (optional)", "aria-label": "New member's email", "data-fk": "member-email" });
    const form = h("form", { class: "cert-member-add" }, name, mail,
      h("button", { type: "submit", class: "btn small", "data-fk": "member-add" }, "Add member"));
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      if (!name.value.trim() && !mail.value.trim()) { name.focus(); return; }
      act({ type: "member_add", team: t.key, name: name.value, email: mail.value });
    });
    return h("section", { class: "cert-block", "aria-labelledby": "cert-members-title" },
      h("h3", { id: "cert-members-title" }, `Members (${t.members.length})`),
      t.members.length ? h("ul", { class: "cert-members" }, t.members.map((m, i) => h("li", {},
        h("span", { class: "cert-member-name" }, m.name || "(no name)"),
        m.email ? h("span", { class: "muted cert-member-email" }, m.email) : null,
        m.added ? chip("added by hand") : null,
        h("button", { type: "button", class: "btn small link danger", "data-fk": `member-rm-${i}`,
          "aria-label": `Remove ${m.name || m.email}`,
          onclick: () => act({ type: "member_remove", team: t.key, name: m.name, email: m.email }) }, "Remove"))))
        : h("p", { class: "muted" }, "No members on file."),
      form);
  }

  function emailBlock(t) {
    const req = t.requirements;
    return h("section", { class: "cert-block", "aria-labelledby": "cert-email-title" },
      h("h3", { id: "cert-email-title" }, "Email to the team leader"),
      t.leader.email
        ? h("p", {}, "To ", h("strong", {}, t.leader.name ? `${t.leader.name} <${t.leader.email}>` : t.leader.email),
          ": a ", h("strong", {}, t.email_kind === "confirm" ? "confirmation" : "reminder"),
          t.email_kind === "confirm" ? "." : " naming what is outstanding.")
        : h("p", { class: "muted" }, "No team-leader email on file: the team is not matched to a registration."),
      h("ul", { class: "cert-reqs" }, ["registration", "video", "hardware"].map((k) => h("li", {},
        `${REQ_LABEL[k]}: `, h("span", { class: `cert-req cert-req-${req[k]}` }, REQ[req[k]])))),
      h("div", { class: "actions" }, h("button", { type: "button", class: "btn", "data-fk": "compose",
        disabled: !t.leader.email || null, onclick: () => busy(() => compose(t)) }, "Compose email…")));
  }

  function ignoredCard(list) {
    return details("ignored-all", `${plural(list.length, "ignored submission")}`, list.map((s) => h("div", { class: "cert-sub ignored" },
      h("div", { class: "cert-sub-head" }, h("span", { class: "cert-when" }, s.when), h("span", {}, `${s.form === "video" ? "Video" : "Hardware list"} for “${s.team_name || "(empty)"}”`)),
      h("div", { class: "actions" }, h("button", { type: "button", class: "btn small",
        onclick: () => act({ type: "ignore", submission: s.id, value: false }) }, "Restore submission")))), { cls: "cert-more" });
  }

  // ---- dialogs -------------------------------------------------------------

  function openDialog(title, body, buttons, { wide = false } = {}) {
    const id = `cert-dialog-${++dialogCounter}`;
    const dlg = h("dialog", { class: `cert-dialog${wide ? " wide" : ""}`, "aria-labelledby": id },
      h("h2", { id }, title), body, h("div", { class: "dialog-actions" }, buttons));
    dlg.addEventListener("close", () => dlg.remove());
    root.append(dlg);
    dlg.showModal();
    return dlg;
  }

  const closeBtn = (label = "Cancel") => h("button", { type: "button", class: "btn", onclick: (ev) => ev.target.closest("dialog").close() }, label);

  function confirmOpen(link) {
    if (!isWeb(link.url) || link.status === "blocked" || link.status === "no_link") return;
    const go = h("a", { class: "btn primary", href: link.url, target: "_blank", rel: "noopener noreferrer" }, "Open in a new tab");
    const dlg = openDialog("Open this link?", [
      h("p", {}, "It opens in a new tab. Check the full address before you go on:"),
      h("code", { class: "cert-url" }, link.url),
      h("p", {}, badge(link.status, link.reasons)),
      link.status === "suspicious" ? h("p", { class: "cert-warn" }, "This address looks suspicious or is not on the list of known hosts. Open it only if you trust it.") : null,
    ], [go, closeBtn()]);
    go.addEventListener("click", () => dlg.close());
  }

  async function compose(t) {
    let mail;
    try {
      mail = await context.route.post("email", { config: ui.work, team: t.key });
    } catch (e) { fail("No email", e); return; }
    const go = h("a", { class: "btn primary", href: mail.mailto }, "Open in my mail program");
    const copy = h("button", { type: "button", class: "btn" }, "Copy the text");
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(mail.body);
        context.message("Copied the email text.", "success");
      } catch {
        context.message("Could not copy: select the text and copy it instead.", "warning");
      }
    });
    const dlg = openDialog(mail.kind === "confirm" ? "Confirmation email" : "Reminder email", [
      h("p", { class: "muted" }, "Your mail program opens with this email filled in; nothing is sent from here."),
      h("dl", { class: "cert-mail-head" }, h("dt", {}, "To"), h("dd", {}, mail.to), h("dt", {}, "Subject"), h("dd", {}, mail.subject)),
      h("textarea", { class: "cert-mail-body", readonly: true, rows: "14", "aria-label": "Email text" }, mail.body),
    ], [go, copy, closeBtn("Close")], { wide: true });
    go.addEventListener("click", () => dlg.close());
  }

  function field(id, label, control, help) {
    return h("div", { class: "field" }, h("label", { class: "label", for: id }, label), control,
      help ? h("p", { class: "help" }, help) : null);
  }

  function emailSettings() {
    const em = ui.work.email;
    const controls = {};
    const body = EMAIL_FIELDS.map(([key, label, kind, help]) => {
      const id = `cert-email-${key}`;
      controls[key] = kind === "input" ? h("input", { type: "text", id, value: em[key] || "" })
        : h("textarea", { id, rows: "3" }, em[key] || "");
      return field(id, label, controls[key], help);
    });
    const applyBtn = h("button", { type: "button", class: "btn primary" }, "Apply");
    const dlg = openDialog("Email settings", [
      h("p", { class: "muted" }, "Used by Compose email and Export emails. The event's name and contact address come from the Event section, the form links from Registration."),
      h("div", { class: "cert-dialog-fields" }, body)], [applyBtn, closeBtn()], { wide: true });
    applyBtn.addEventListener("click", async () => {
      const values = Object.fromEntries(Object.entries(controls).map(([k, el]) => [k, el.value]));
      const res = await busy(() => run([{ type: "email_settings", values }]));
      if (res) {
        dlg.close();
        context.message("Email settings changed: Save to keep them.", "info");
      }
    });
  }

  function addManualTeam() {
    const ids = ["name", "affiliation", "leader_name", "leader_email", "members"];
    const c = Object.fromEntries(ids.map((k) => [k, k === "members"
      ? h("textarea", { id: `cert-mt-${k}`, rows: "4", placeholder: "Ada Quill (ada@example.org)" })
      : h("input", { type: k === "leader_email" ? "email" : "text", id: `cert-mt-${k}`, required: k === "name" || null })]));
    const error = h("p", { class: "cert-error", hidden: true, role: "alert" });
    const addBtn = h("button", { type: "button", class: "btn primary" }, "Add team");
    const dlg = openDialog("Add a manual team", [
      h("p", { class: "muted" }, "A team added by hand counts as registered and is certified by default: you vouch for it."),
      h("div", { class: "cert-dialog-fields" },
        field("cert-mt-name", "Team name", c.name),
        field("cert-mt-affiliation", "Affiliation", c.affiliation),
        field("cert-mt-leader_name", "Team leader's name", c.leader_name),
        field("cert-mt-leader_email", "Team leader's email", c.leader_email),
        field("cert-mt-members", "Other members", c.members, "One per line: Name (email). The email is optional.")),
      error], [addBtn, closeBtn()], { wide: true });
    addBtn.addEventListener("click", () => {
      if (!c.name.value.trim()) { error.hidden = false; error.textContent = "A team name is required."; c.name.focus(); return; }
      const action = { type: "manual_add", ...Object.fromEntries(ids.map((k) => [k, c[k].value])) };
      busy(async () => {
        let res;
        try {
          res = await context.route.post("apply", { config: ui.work, actions: [action] });
        } catch (e) {
          error.hidden = false;
          error.textContent = e.message;
          return;
        }
        ui.work = res.config;
        ui.result = res.result;
        ui.selected = res.select;
        context.setDirty(stable(ui.work) !== stable(ui.saved));
        render();
        dlg.close();
        context.message("Added the team: Save to keep it.", "info");
      });
    });
  }

  function removeManualTeam(t) {
    if (!window.confirm(`Remove the manual team “${t.name}”?`)) return;
    act({ type: "manual_remove", team: t.key });
  }

  async function exportEmails() {
    const where = `${context.state.event_dir}/private/emails/`;
    if (!window.confirm(`Write one .eml file per registered team into ${where}? The files of an earlier export there are replaced.`)) return;
    try {
      const res = await context.route.post("emails/export", {});
      ui.lastExport = `Exported ${plural(res.written, "email")} (${res.confirm} confirmation${res.confirm === 1 ? "" : "s"}, ${res.remind} reminder${res.remind === 1 ? "" : "s"}) to ${res.path}. Open them in your mail program to review and send.`;
      renderSummary();
      context.message(`Wrote ${plural(res.written, ".eml file")} into ${res.path}.`, "success");
    } catch (e) { fail("Not exported", e); }
  }

  async function publishPreview() {
    let pub;
    try {
      pub = await context.route.get("publish/preview");
    } catch (e) { fail("No preview", e); return; }
    if (!pub.available) {
      openDialog("Publishing is not available", [
        h("p", { class: "cert-error" }, pub.reason),
        h("p", { class: "muted" }, "teams.json is left exactly as it is."),
      ], [closeBtn("Close")]);
      return;
    }
    const allNames = h("input", { type: "checkbox", id: "cert-pub-members", checked: true });
    const takes = new Map();      // team key -> "take the registration's values" box
    const nameBoxes = new Map();  // team key -> "publish member names" box (new teams)
    const removes = new Map();    // id -> "remove" box
    const show = (f, v) => (f === "members" ? (v.length ? v.join(", ") : "(none)") : (v || "(none)"));
    const valueCell = (t, f) => {
      if (!t.existing) return h("td", {}, show(f, t.registration[f]));
      if (!t.differs.includes(f)) return h("td", {}, show(f, t.current[f]));
      return h("td", {}, h("div", {}, show(f, t.current[f])),
        h("div", { class: "muted" }, `Registration: ${show(f, t.registration[f])}`));
    };
    const rows = pub.teams.map((t) => {
      const title = (t.current && t.current.name) || t.registration.name;
      let choice;
      if (!t.existing) {
        const cb = h("input", { type: "checkbox", checked: true, "aria-label": `Publish the member names of ${title}` });
        nameBoxes.set(t.key, cb);
        allNames.addEventListener("change", () => { cb.disabled = !allNames.checked; });
        choice = h("label", { class: "cert-pub-member" }, cb, "with member names");
      } else if (t.differs.length) {
        const cb = h("input", { type: "checkbox", "aria-label": `Take the registration's values for ${title}` });
        takes.set(t.key, cb);
        choice = h("label", { class: "cert-pub-member" }, cb, `take the registration's ${t.differs.join(", ")}`);
      } else {
        choice = h("span", { class: "muted" }, "as registered");
      }
      return h("tr", {},
        h("td", {}, h("code", {}, t.id), " ", t.existing ? null : chip("new", "cert-chip-accent")),
        valueCell(t, "name"), valueCell(t, "affiliation"), valueCell(t, "members"), h("td", {}, choice));
    });
    const others = pub.others.map((o) => {
      const cb = h("input", { type: "checkbox", disabled: !o.removable || null,
        "aria-label": `Remove ${o.name || o.id} from teams.json` });
      removes.set(o.id, cb);
      return h("li", {}, h("label", {}, cb, " Remove ", h("code", {}, o.id), ` ${o.name}`),
        o.used_in.length ? h("span", { class: "cert-warn" }, ` (used in ${o.used_in.join(" and ")}: it cannot be removed here)`) : null);
    });
    const writeBtn = h("button", { type: "button", class: "btn primary" }, "Write teams.json");
    const dlg = openDialog("Publish the certified teams", [
      h("p", {}, h("code", {}, "teams.json"), " is public: the site shows it and anyone can read it. It will hold exactly "
        + "what is listed here: id, team name, affiliation and member names. Email addresses are never written."),
      h("p", { class: "muted" }, "Nothing is removed unless you tick Remove, and no id ever changes. A team already in "
        + "teams.json keeps what it says there, so a correction made by hand survives; where the registration differs, "
        + "both are shown and you may take the registration's values instead."),
      pub.teams.length ? h("p", {}, h("label", { class: "cert-tick", for: "cert-pub-members" }, allNames,
        "Publish member names (for values taken from the registration)"))
        : h("p", { class: "cert-warn" }, "No team is certified yet: no certified team is written."),
      pub.teams.length ? h("div", { class: "cert-table-wrap" }, h("table", { class: "cert-table" },
        h("thead", {}, h("tr", {}, ["Id", "Team", "Affiliation", "Members", "Publish"].map((c) => h("th", { scope: "col" }, c)))),
        h("tbody", {}, rows))) : null,
      others.length ? h("div", { class: "cert-pub-removed" },
        h("p", {}, `${plural(others.length, "team")} in teams.json ${others.length === 1 ? "is" : "are"} not certified and `
          + `${others.length === 1 ? "stays" : "stay"} unless you tick Remove:`),
        h("ul", {}, others)) : null,
    ], [writeBtn, closeBtn()], { wide: true });
    writeBtn.addEventListener("click", async () => {
      const picked = (boxes, want) => [...boxes].filter(([, cb]) => cb.checked === want).map(([k]) => k);
      const body = {
        include_members: allNames.checked,
        hide_members: picked(nameBoxes, false),
        take_registration: picked(takes, true),
        remove: picked(removes, true),
        teams_mtime: pub.teams_mtime,
        private_mtime: pub.private_mtime,
      };
      try {
        const res = await context.route.post("publish", body);
        dlg.close();
        context.message(`Wrote teams.json with ${plural(res.written, "team")}.`, "success");
      } catch (e) {
        if (e.status === 409 && e.data.file) { dlg.close(); context.showConflict(e.data.file); } else fail("Not published", e);
      }
    });
  }

  // ---- start ---------------------------------------------------------------

  try {
    await loadState();
  } catch (e) {
    root.replaceChildren(h("div", { class: "notice error" }, h("p", {}, `The certification state could not be loaded: ${e.message}`)));
    return;
  }
  if (ui.broken) {
    showBroken();
    return;
  }
  render();
  const hasFiles = FORMS.some((f) => ui.work.csv_paths[f.id]) || ui.work.manual_teams.length;
  if (hasFiles) await busy(() => run([]));

  /** The state file cannot be read: say so, and change nothing unless asked. */
  function showBroken() {
    const startOver = h("button", { type: "button", class: "btn danger" }, "Start over…");
    startOver.addEventListener("click", async () => {
      if (!window.confirm("Start over with an empty certification state? Every tick, override, member edit, "
        + "manual team and email setting is lost; the unreadable file is kept as a copy in private/.")) return;
      try {
        const res = await context.route.post("reset", { mtime: ui.mtime });
        context.message(`Started over. The unreadable file is kept as ${res.backup}.`, "success");
        context.reload({ ask: false });
      } catch (e) {
        if (e.status === 409) context.showConflict(e.data.file || "private/certification.json");
        else fail("Not started over", e);
      }
    });
    root.replaceChildren(h("div", { class: "notice error", role: "alert" },
      h("h2", {}, "The certification state cannot be read"),
      h("p", {}, ui.broken),
      h("p", {}, "Nothing has been changed, and nothing is saved over it. Fix ",
        h("code", {}, "private/certification.json"), " by hand (then reload the event), or start over "
        + "with an empty state: the unreadable file is then kept as a copy next to it."),
      h("div", { class: "actions" }, startOver)));
  }
}
