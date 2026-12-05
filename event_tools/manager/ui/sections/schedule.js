// Schedule: practice groups, the Schedule page's days and time zone, the timetable
// sheet (schedule.csv), booking grids and a preview of the page.
//
// Groups, group size, days and the time zone label are settings of event.json, saved
// with context.saveSettings. The sheet, the grid and the preview are routes of
// sections/schedule.py.

const STYLE = new URL("./schedule.css", import.meta.url).pathname;
// app.css takes its values from the brand tokens, so they go into the frame first.
const PREVIEW_STYLES = ["/brand/tokens.css", "/ui/app.css", STYLE];

export async function mount(element, context) {
  const { h } = context.forms;
  useStyle(h, STYLE);

  const sch = () => (context.state.settings.schedule || {});
  let teams = [];
  let groups = { ...(sch().groups || {}) };
  let saved = null;            // snapshot of the saved settings this section edits
  let sheetState = null;

  // -------------------------------------------------------------------------
  // Practice groups
  // -------------------------------------------------------------------------

  const sizeInput = h("input", { type: "number", id: "sched-group-size", min: "1", step: "1", inputmode: "numeric", class: "sched-size" });
  const autoBtn = h("button", { type: "button", class: "btn" }, "Auto-assign groups");
  const refreshBtn = h("button", { type: "button", class: "btn" }, "Refresh teams");
  const clearBtn = h("button", { type: "button", class: "btn" }, "Clear groups");
  const groupSummary = h("p", { class: "sched-summary", "aria-live": "polite" });
  const groupBody = h("tbody");
  const groupTable = h("table", { class: "sched-table sched-groups" },
    h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Team"), h("th", { scope: "col" }, "Affiliation"),
      h("th", { scope: "col", class: "sched-group-col" }, "Group"))),
    groupBody);
  const noTeams = h("p", { class: "notice sched-empty", hidden: true },
    "teams.json lists no teams yet. Publish them from the Certification section (or add them to ",
    h("code", {}, "teams.json"), " by hand), then press Refresh teams.");
  const orphans = h("div", { class: "sched-orphans", hidden: true });
  const datalist = h("datalist", { id: "sched-group-labels" });
  const groupProblems = h("ul", { class: "problem-list", hidden: true });

  element.append(h("section", { class: "card", "aria-labelledby": "sched-groups-title" },
    h("h2", { id: "sched-groups-title" }, "Practice groups"),
    h("p", { class: "muted" }, "Teams come from ", h("code", {}, "teams.json"), ". Groups share the open-practice blocks of the "
      + "schedule; the Schedule page lists each group's teams. Auto-assign splits the teams, in name order, into groups of the size below; "
      + "change any team's group in its row."),
    h("div", { class: "sched-controls" },
      h("label", { class: "label", for: sizeInput.id }, "Teams per group"), sizeInput, autoBtn, refreshBtn, clearBtn),
    groupSummary, noTeams, groupProblems,
    h("div", { class: "sched-scroll" }, groupTable), datalist, orphans));

  // -------------------------------------------------------------------------
  // Schedule page: time zone and days (shared field renderer)
  // -------------------------------------------------------------------------

  const fieldSets = [];
  const importBtn = h("button", { type: "button", class: "btn" }, "Import days from timeline");
  const importNote = h("div", { class: "sched-note", "aria-live": "polite" });
  const pageCard = h("section", { class: "card", "aria-labelledby": "sched-page-title" },
    h("h2", { id: "sched-page-title" }, "Schedule page"),
    h("p", { class: "muted" }, "The page's day sections are shown even before the sheet lists sessions for them. "
      + "Import days from timeline takes the enabled competition days with their computed dates."));
  for (const g of context.section.form || []) {
    const grid = h("div", { class: "fields sched-page-fields" });
    const keys = g.fields.map((e) => (typeof e === "string" ? e : e.key));
    if (keys.includes("schedule.days")) pageCard.append(h("div", { class: "actions sched-import" }, importBtn), importNote);
    pageCard.append(grid);
    fieldSets.push(context.forms.renderFields(grid, g.fields,
      Object.fromEntries(keys.map((k) => [k, context.forms.getPath(context.state.settings, k)]))));
  }
  element.append(pageCard);

  // Save bar for the settings above
  const saveBtn = h("button", { type: "button", class: "btn primary" }, "Save schedule settings");
  const discardBtn = h("button", { type: "button", class: "btn", disabled: true }, "Discard changes");
  const saveStatus = h("span", { class: "save-status", "aria-live": "polite" });
  const formSummary = h("div", { class: "form-summary", role: "alert", tabindex: "-1", hidden: true });
  element.append(formSummary, h("div", { class: "form-actions sched-save" }, saveBtn, discardBtn, saveStatus));

  // -------------------------------------------------------------------------
  // The schedule sheet
  // -------------------------------------------------------------------------

  const sheetInfo = h("p", { class: "sched-sheet-info" });
  const downloadLink = h("button", { type: "button", class: "btn" }, "Download schedule.csv");
  const fileInput = h("input", { type: "file", accept: ".csv,text/csv", hidden: true, tabindex: "-1" });
  const uploadBtn = h("button", { type: "button", class: "btn" }, "Upload a replacement…");
  const gridBtn = h("button", { type: "button", class: "btn" }, "Generate booking grid…");
  const sheetProblems = h("div", { "aria-live": "polite" });
  const sheetBody = h("tbody");
  const sheetTable = h("table", { class: "sched-table sched-sheet" },
    h("thead", {}, h("tr", {}, ...["Line", "Date", "Time", "Session", "Group", "Team", "Notes"].map((t) => h("th", { scope: "col" }, t)))),
    sheetBody);
  element.append(h("section", { class: "card", "aria-labelledby": "sched-sheet-title" },
    h("h2", { id: "sched-sheet-title" }, "Schedule sheet"),
    h("p", { class: "muted" }, "The timetable is ", h("code", {}, "schedule.csv"), ", kept in a spreadsheet with the columns ",
      h("code", {}, "Date, Start, End, Session, Group, Team, Notes"), ". A row with a Team is a booked slot, a row without one "
      + "is a shared block; a blank Date repeats the day above and a blank Start and End mean all day. Times are 24-hour (09:40)."),
    sheetInfo,
    h("div", { class: "actions" }, downloadLink, uploadBtn, fileInput, gridBtn),
    sheetProblems,
    h("div", { class: "sched-scroll tall" }, sheetTable)));

  // -------------------------------------------------------------------------
  // Preview
  // -------------------------------------------------------------------------

  const previewBtn = h("button", { type: "button", class: "btn" }, "Update preview");
  const previewNote = h("p", { class: "muted sched-preview-note", "aria-live": "polite" });
  // The preview is HTML made from the organizer's text and team names: it is shown only in
  // a frame with every sandbox restriction (no scripts, an origin of its own), filled
  // through srcdoc with its stylesheets inlined. It should move to the core's content
  // origin once the core offers one.
  const frame = h("iframe", { class: "sched-preview-frame", title: "Preview of the Schedule page", sandbox: "" });
  element.append(h("section", { class: "card", "aria-labelledby": "sched-preview-title" },
    h("h2", { id: "sched-preview-title" }, "Preview"),
    h("p", { class: "muted" }, "The rosters and the timetable as the Schedule page shows them, rendered by the site builder, "
      + "with the unsaved groups and days above."),
    h("div", { class: "actions" }, previewBtn), previewNote, h("div", { class: "sched-preview-box" }, frame)));

  const gridDialog = makeGridDialog();
  element.append(gridDialog.el);

  // -------------------------------------------------------------------------
  // Behaviour
  // -------------------------------------------------------------------------

  function settingsValues() {
    const out = { "schedule.group_size": readSize(), "schedule.groups": cleanGroups() };
    for (const fs of fieldSets) Object.assign(out, fs.values());
    return out;
  }

  function readSize() {
    const n = Number(sizeInput.value);
    return Number.isInteger(n) && n >= 1 ? n : sizeInput.value;
  }

  function cleanGroups() {
    const out = {};
    for (const [k, v] of Object.entries(groups)) {
      const label = String(v ?? "").trim();
      if (label) out[k] = label;
    }
    return out;
  }

  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  let savedAt = "";

  function refreshDirty() {
    const dirty = saved !== null && !same(settingsValues(), saved);
    context.setDirty(dirty);
    discardBtn.disabled = !dirty;
    saveStatus.className = `save-status${dirty ? " dirty" : savedAt ? " saved" : ""}`;
    saveStatus.textContent = dirty ? "Unsaved changes" : savedAt ? `Saved at ${savedAt}` : "";
  }

  let previewTimer = null;
  function changed() {
    refreshDirty();
    clearTimeout(previewTimer);
    previewTimer = setTimeout(updatePreview, 500);
  }

  function renderGroups() {
    const known = new Set(teams.map((t) => t.id));
    noTeams.hidden = teams.length > 0;
    groupTable.hidden = teams.length === 0;
    put(groupBody);
    for (const t of teams) {
      const input = h("input", { type: "text", class: "sched-group-input", list: datalist.id, value: groups[t.id] || "",
        "aria-label": `Group of ${t.name}`, autocomplete: "off", dataset: { team: t.id } });
      input.addEventListener("input", () => {
        groups[t.id] = input.value;
        updateSummary();
        changed();
      });
      groupBody.append(h("tr", {}, h("td", { class: "sched-team" }, t.name), h("td", { class: "muted" }, t.affiliation || ""),
        h("td", { class: "sched-group-col" }, input)));
    }
    const lost = Object.entries(cleanGroups()).filter(([k]) => !known.has(k));
    orphans.hidden = lost.length === 0;
    put(orphans);
    if (lost.length) {
      const removeAll = h("button", { type: "button", class: "btn small" }, "Remove them");
      removeAll.addEventListener("click", () => {
        for (const [k] of lost) delete groups[k];
        renderGroups();
        changed();
      });
      orphans.append(h("p", { class: "sched-warn" },
        `${lost.length} group entr${lost.length === 1 ? "y names a team" : "ies name teams"} that teams.json no longer lists; `
        + "the Schedule page would show the id instead of a name: ",
        lost.map(([k, v], i) => [i ? ", " : "", h("code", {}, k), ` (group ${v})`]), " ", removeAll));
    }
    updateSummary();
  }

  function updateSummary() {
    const labels = new Set(["1", "2", "3", "4", "5", "6", "7", "8"]);
    const counts = new Map();
    let none = 0;
    for (const t of teams) {
      const g = String(groups[t.id] || "").trim();
      if (!g) { none += 1; continue; }
      labels.add(g);
      counts.set(g, (counts.get(g) || 0) + 1);
    }
    put(datalist, ...[...labels].sort(groupSort).map((l) => h("option", { value: l })));
    const parts = [...counts.keys()].sort(groupSort).map((g) => `Group ${g}: ${counts.get(g)}`);
    groupSummary.textContent = teams.length
      ? `${teams.length} team${teams.length === 1 ? "" : "s"}. ${parts.length ? parts.join(" · ") : "No groups yet."}`
        + (none && parts.length ? ` · ${none} without a group` : "")
      : "";
  }

  async function loadTeams(announce = false) {
    try {
      teams = (await context.route.get("teams")).teams;
    } catch (e) {
      context.message(`Could not read teams.json: ${e.message}`, "error");
      return;
    }
    renderGroups();
    if (announce) context.message(`Read ${teams.length} team${teams.length === 1 ? "" : "s"} from teams.json.`, "info");
  }

  function setFromSettings() {
    const s = sch();
    groups = { ...(s.groups || {}) };
    sizeInput.value = s.group_size ?? 4;
    saved = null;
  }

  autoBtn.addEventListener("click", async () => {
    const size = readSize();
    if (typeof size !== "number") {
      context.message("Teams per group must be a whole number of at least 1.", "error");
      sizeInput.focus();
      return;
    }
    if (!teams.length) {
      context.message("There are no teams to assign: teams.json lists none.", "warning");
      return;
    }
    if (Object.keys(cleanGroups()).length && !window.confirm("Replace every team's group with a new automatic assignment?")) return;
    try {
      const res = await context.route.post("groups/auto", { size });
      groups = { ...res.groups };
      renderGroups();
      changed();
      context.message(`Assigned ${teams.length} teams to ${new Set(Object.values(groups)).size} groups. Save to keep them.`, "info");
    } catch (e) {
      context.message(`Auto-assign failed: ${e.message}`, "error");
    }
  });
  refreshBtn.addEventListener("click", () => loadTeams(true));
  clearBtn.addEventListener("click", () => {
    groups = {};
    renderGroups();
    changed();
  });
  sizeInput.addEventListener("input", changed);
  pageCard.addEventListener("input", changed);
  pageCard.addEventListener("change", changed);

  importBtn.addEventListener("click", async () => {
    let res;
    try {
      res = await context.route.get("days/timeline");
    } catch (e) {
      context.message(`Could not read the timeline: ${e.message}`, "error");
      return;
    }
    if (!res.days.length) {
      put(importNote, h("p", { class: "sched-warn" }, "No competition day is enabled in the Timeline section."));
      return;
    }
    for (const fs of fieldSets) fs.setValues({ "schedule.days": res.days });
    put(importNote, 
      h("p", {}, `Imported ${res.days.length} day${res.days.length === 1 ? "" : "s"}: `,
        res.days.map((d, i) => [i ? ", " : "", h("strong", {}, d.label), ` (${d.date || "no date"})`]), ". Save to keep them."),
      res.notes.length ? h("ul", { class: "problem-list" }, res.notes.map((n) => h("li", { class: "warning" }, n))) : null);
    changed();
  });

  async function save() {
    for (const fs of fieldSets) fs.clearProblems();
    formSummary.hidden = true;
    groupProblems.hidden = true;
    const size = readSize();
    if (typeof size !== "number") {
      showBlocking([{ key: "schedule.group_size", message: "Teams per group must be a whole number of at least 1." }]);
      sizeInput.setAttribute("aria-invalid", "true");
      sizeInput.focus();
      return;
    }
    sizeInput.removeAttribute("aria-invalid");
    saveBtn.disabled = true;
    saveStatus.className = "save-status";
    saveStatus.textContent = "Saving…";
    const values = settingsValues();
    const result = await context.saveSettings(values);
    saveBtn.disabled = false;
    if (result.ok) {
      saved = values;
      for (const fs of fieldSets) fs.markClean();
      savedAt = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      updatePreview();
    } else if (result.problems) {
      let left = result.problems;
      for (const fs of fieldSets) left = fs.showProblems(left);
      showBlocking(left.filter((p) => p.level === "error"));
    }
    refreshDirty();
    if (!result.ok && !result.problems) {
      saveStatus.className = "save-status dirty";
      saveStatus.textContent = result.conflict ? "Not saved: event.json changed on disk" : "Not saved";
    }
  }

  function showBlocking(problems) {
    const groupOnes = problems.filter((p) => String(p.key || "").startsWith("schedule.group"));
    if (groupOnes.length) {
      put(groupProblems, ...groupOnes.map((p) => h("li", { class: "error" }, h("span", { class: "level" }, "error"), p.message)));
      groupProblems.hidden = false;
    }
    if (!problems.length) return;
    put(formSummary, h("strong", {}, `Not saved: ${problems.length} problem${problems.length === 1 ? "" : "s"}.`),
      h("ul", {}, problems.map((p) => h("li", {}, p.key ? h("code", {}, p.key) : null, ` ${p.message}`))));
    formSummary.hidden = false;
    formSummary.focus();
  }

  saveBtn.addEventListener("click", save);
  discardBtn.addEventListener("click", () => {
    setFromSettings();
    for (const fs of fieldSets) fs.reset();
    renderGroups();
    saved = settingsValues();
    formSummary.hidden = true;
    groupProblems.hidden = true;
    put(importNote);
    refreshDirty();
    updatePreview();
  });

  // ---- sheet ------------------------------------------------------------

  function timeOf(r) {
    if (!r.start && !r.end) return "All day";
    return r.start && r.end ? `${r.start} – ${r.end}` : (r.start || r.end);
  }

  function renderSheet(st) {
    sheetState = st;
    downloadLink.hidden = !st.exists;
    if (!st.exists) {
      put(sheetInfo, h("span", { class: "muted" }, "There is no ", h("code", {}, "schedule.csv"), " yet. Upload one exported from your spreadsheet."));
    } else {
      const when = new Date(st.mtime * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
      put(sheetInfo, h("code", {}, "schedule.csv"), ` · ${st.rows.length} row${st.rows.length === 1 ? "" : "s"}`
        + `${st.skipped ? ` (${st.skipped} empty skipped)` : ""} · changed ${when}`);
    }
    const byLine = new Map();
    for (const p of st.problems) {
      if (p.line == null) continue;
      if (!byLine.has(p.line)) byLine.set(p.line, []);
      byLine.get(p.line).push(p);
    }
    const listed = st.problems.filter((p) => p.level !== "note");
    put(sheetProblems, ...problemList(listed));
    put(sheetBody);
    if (st.exists && !st.rows.length) {
      sheetBody.append(h("tr", {}, h("td", { colspan: "7", class: "muted" }, st.readable ? "The sheet has no rows yet." : "The sheet cannot be read.")));
    }
    for (const r of st.rows) {
      const marks = byLine.get(r.line) || [];
      const level = marks.some((m) => m.level === "error") ? "error" : marks.some((m) => m.level === "warning") ? "warning" : "";
      const flagged = (col) => marks.some((m) => m.column === col && m.level !== "note");
      const noted = (col) => marks.some((m) => m.column === col && m.level === "note");
      const tip = marks.map((m) => m.message).join("; ");
      const team = r.team ? [r.team_name || r.team, r.team_name && r.team_name !== r.team ? h("span", { class: "muted" }, ` (${r.team})`) : null] : "";
      sheetBody.append(h("tr", { class: `kind-${r.kind.replace(" ", "-")}${level ? ` has-${level}` : ""}`, title: tip || null },
        h("td", { class: "num" }, r.line ?? ""),
        h("td", { class: `nowrap${flagged("Date") ? " flag" : ""}` }, r.date),
        h("td", { class: `nowrap${flagged("Start") || flagged("End") ? " flag" : noted("Start") || noted("End") ? " noted" : ""}` }, timeOf(r)),
        h("td", {}, r.session, r.kind === "slot" ? h("span", { class: "sched-kind" }, "slot") : null),
        h("td", {}, r.group),
        h("td", {}, team),
        h("td", { class: "muted" }, r.notes)));
    }
  }

  function problemList(list, limit = 12) {
    if (!list.length) return [];
    const shown = list.slice(0, limit);
    const ul = h("ul", { class: "problem-list" }, shown.map((p) => h("li", { class: p.level === "error" ? "error" : "warning" },
      h("span", { class: "level" }, p.level), p.line ? `Line ${p.line}${p.column ? ` (${p.column})` : ""}: ` : "", p.message)));
    return [ul, list.length > limit ? h("p", { class: "muted" }, `and ${list.length - limit} more`) : null].filter(Boolean);
  }

  async function loadSheet() {
    try {
      renderSheet(await context.route.get("sheet"));
    } catch (e) {
      put(sheetProblems, h("p", { class: "report-line fail" }, `Could not read schedule.csv: ${e.message}`));
    }
  }

  downloadLink.addEventListener("click", async () => {
    try {
      downloadText(h, "schedule.csv", await context.route.get("sheet/download"));
    } catch (e) {
      context.message(`Could not download schedule.csv: ${e.message}`, "error");
    }
  });
  uploadBtn.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", async () => {
    const file = fileInput.files[0];
    fileInput.value = "";
    if (!file) return;
    if (file.size > 2 * 1048576) {
      context.message(`${file.name} is larger than 2 MB; is it the schedule sheet?`, "error");
      return;
    }
    const text = await file.text();
    uploadBtn.disabled = true;
    try {
      const st = await context.route.post("sheet", { text, mtime: sheetState ? sheetState.mtime : null });
      renderSheet(st);
      context.message(`Replaced schedule.csv with ${file.name} (${st.rows.length} rows).`, "success");
      updatePreview();
    } catch (e) {
      if (e.status === 409) {
        context.message("schedule.csv changed on disk since it was shown, so it was not replaced. The current file is shown now; upload again to replace it.", "warning");
        await loadSheet();
      } else if (e.status === 422) {
        put(sheetProblems, h("p", { class: "report-line fail" }, `${file.name} was not used: it is not a schedule sheet the site can read.`),
          ...problemList((e.data.problems || []).filter((p) => p.level !== "note")));
        context.message(`${file.name} was not used.`, "error");
      } else {
        context.message(`Upload failed: ${e.message}`, "error");
      }
    } finally {
      uploadBtn.disabled = false;
    }
  });

  // ---- booking grid -------------------------------------------------------

  function makeGridDialog() {
    const f = (name, label, attrs = {}, help = "") => {
      const id = `sched-grid-${name}`;
      const input = h("input", { id, name, type: "text", autocomplete: "off", ...attrs });
      return { input, el: h("div", { class: "field" }, h("label", { class: "label", for: id }, label), input,
        help ? h("p", { class: "help" }, help) : null) };
    };
    const dates = h("datalist", { id: "sched-grid-dates" });
    const fields = {
      session: f("session", "Session", { value: "Regulated Practice" }),
      date: f("date", "Date", { list: dates.id, placeholder: "YYYY-MM-DD" }),
      start: f("start", "Start", { value: "11:00", placeholder: "HH:MM", class: "mono" }),
      end: f("end", "End", { value: "13:00", placeholder: "HH:MM", class: "mono" }, "Optional when a slot count is given."),
      slot: f("slot", "Slot minutes", { type: "number", min: "1", step: "1", value: "10" }),
      count: f("count", "Slot count", { type: "number", min: "1", step: "1" }, "Optional when an end is given."),
      switch: f("switch", "Switch buffer minutes", { type: "number", min: "0", step: "0", value: "0" }, "Time between two slots."),
      group: f("group", "Group", {}, "Optional: for a group's own booking table."),
    };
    fields.switch.input.step = "1";
    const result = h("div", { class: "sched-grid-result", "aria-live": "polite" });
    const genBtn = h("button", { type: "submit", class: "btn primary" }, "Generate");
    const dlBtn = h("button", { type: "button", class: "btn", disabled: true }, "Download booking_grid.csv");
    const closeBtn = h("button", { type: "button", class: "btn" }, "Close");
    const form = h("form", { novalidate: true },
      h("h2", { id: "sched-grid-title" }, "Generate booking grid"),
      h("p", { class: "muted" }, "Empty slots of a bookable session, as CSV rows to paste into the schedule sheet; teams then fill "
        + "the Team column. Nothing is written to the event folder."),
      h("div", { class: "fields sched-grid-fields" }, Object.values(fields).map((x) => x.el)), dates,
      result,
      h("div", { class: "dialog-actions" }, genBtn, dlBtn, closeBtn));
    const el = h("dialog", { class: "sched-grid-dialog", "aria-labelledby": "sched-grid-title" }, form);
    let csv = "";

    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const body = Object.fromEntries(Object.entries(fields).map(([k, x]) => [k, x.input.value]));
      genBtn.disabled = true;
      try {
        const res = await context.route.post("grid", body);
        csv = res.csv;
        dlBtn.disabled = false;
        const first = res.rows[0], last = res.rows[res.rows.length - 1];
        put(result, 
          h("p", { class: "report-line ok" }, `${res.count} slot${res.count === 1 ? "" : "s"}, ${first.start} to ${last.end}${first.date ? ` on ${first.date}` : ""}.`),
          h("div", { class: "sched-scroll" }, h("table", { class: "sched-table" },
            h("thead", {}, h("tr", {}, ...["Date", "Start", "End", "Session", "Group", "Team"].map((t) => h("th", { scope: "col" }, t)))),
            h("tbody", {}, res.rows.map((r) => h("tr", {}, h("td", {}, r.date), h("td", {}, r.start), h("td", {}, r.end),
              h("td", {}, r.session), h("td", {}, r.group), h("td", { class: "muted" }, "(empty)")))))));
      } catch (e) {
        csv = "";
        dlBtn.disabled = true;
        put(result, h("p", { class: "report-line fail" }, e.message));
      } finally {
        genBtn.disabled = false;
      }
    });
    form.addEventListener("input", () => { dlBtn.disabled = true; });
    dlBtn.addEventListener("click", () => {
      if (csv) downloadText(h, "booking_grid.csv", csv);
    });
    closeBtn.addEventListener("click", () => el.close());

    return {
      el,
      async open() {
        const options = new Set();
        for (const fs of fieldSets) for (const d of (fs.values()["schedule.days"] || [])) if (d.date) options.add(d.date);
        try {
          for (const d of (await context.route.get("days/timeline")).days) if (d.date) options.add(d.date);
        } catch { /* the list is a convenience */ }
        put(dates, ...[...options].sort().map((d) => h("option", { value: d })));
        if (!fields.date.input.value && options.size) fields.date.input.value = [...options].sort()[0];
        el.showModal();
        fields.session.input.focus();
      },
    };
  }

  gridBtn.addEventListener("click", () => gridDialog.open());

  // ---- preview ----------------------------------------------------------

  let previewSeq = 0;
  async function updatePreview() {
    const mine = ++previewSeq;
    const values = settingsValues();
    const overrides = {
      groups: typeof values["schedule.groups"] === "object" ? values["schedule.groups"] : {},
      days: values["schedule.days"] || [],
      timezone_label: values["schedule.timezone_label"] ?? "",
    };
    let res;
    try {
      res = await context.route.post("preview", { overrides });
    } catch (e) {
      if (mine === previewSeq) previewNote.textContent = `The preview failed: ${e.message}`;
      return;
    }
    if (mine !== previewSeq) return;
    previewNote.textContent = res.warnings.length ? res.warnings.join(" ") : "";
    const css = await previewStyles();
    if (mine !== previewSeq) return;
    frame.srcdoc = `<!doctype html><html lang="en"><head><meta charset="utf-8"><style>${css}</style></head>`
      + `<body class="sched-preview-doc"><div class="sched-preview-content">${res.html}</div></body></html>`;
  }

  // The sandboxed frame cannot load the manager's stylesheets itself, so they are inlined.
  let previewCss = null;
  async function previewStyles() {
    if (previewCss === null) {
      const texts = await Promise.all(PREVIEW_STYLES.map((u) => fetch(u, { cache: "no-store" })
        .then((r) => (r.ok ? r.text() : "")).catch(() => "")));
      previewCss = texts.join("\n").replace(/<\/style/gi, "");
    }
    return previewCss;
  }
  previewBtn.addEventListener("click", updatePreview);

  // -------------------------------------------------------------------------
  // Start
  // -------------------------------------------------------------------------

  setFromSettings();
  await Promise.all([loadTeams(), loadSheet()]);
  saved = settingsValues();
  refreshDirty();
  updatePreview();
}

function groupSort(a, b) {
  const na = /^\d+$/.test(a), nb = /^\d+$/.test(b);
  if (na && nb) return Number(a) - Number(b);
  if (na !== nb) return na ? -1 : 1;
  return a.toLowerCase() < b.toLowerCase() ? -1 : a.toLowerCase() > b.toLowerCase() ? 1 : 0;
}

function useStyle(h, href) {
  if ([...document.querySelectorAll("link[rel=stylesheet]")].some((l) => l.getAttribute("href") === href)) return;
  document.head.append(h("link", { rel: "stylesheet", href }));
}

function downloadText(h, name, text) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const a = h("a", { href: url, download: name, hidden: true });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/** element.replaceChildren without the null, undefined and false children (which it would
 *  write out as text). */
function put(element, ...children) {
  element.replaceChildren(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
}
