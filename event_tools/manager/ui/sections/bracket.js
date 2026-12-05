// Bracket: the setup of bracket.json (teams and seeds, format, structure and running
// order, timing), the results sheet (download, link, check, freeze), results entered by
// hand in the viewer's edit mode, and the viewer's CSV exports.
//
// The bracket engine (RRCore), the viewer (RRBracket) and the viewer's stylesheet are the
// bracket package's own files, served at context.section.static through STATIC_DIR.
// Everything that writes goes through the routes of sections/bracket.py.

const STYLE = new URL("./bracket.css", import.meta.url).pathname;
const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
let liveViewer = null;   // the viewer of the last mount; destroyed when the section remounts

export async function mount(element, context) {
  const { h } = context.forms;
  const base = context.section.static;
  if (!base) {
    element.append(h("div", { class: "notice error" }, h("p", {}, "The bracket package (event_tools/bracket/static) is missing from this toolkit, so the bracket cannot be set up here.")));
    return;
  }
  useStyle(h, `${base}bracket.css`);
  useStyle(h, STYLE);
  try {
    if (!window.RRCore) await loadScript(h, `${base}engine.js`);
    if (!window.RRBracket) await loadScript(h, `${base}view.js`);
  } catch (e) {
    element.append(h("div", { class: "notice error" }, h("p", {}, e.message)));
    return;
  }
  const Core = window.RRCore;
  const View = window.RRBracket;
  if (liveViewer) { try { liveViewer.destroy(); } catch { /* already gone */ } liveViewer = null; }

  let st = await context.route.get("state");   // the saved bracket.json and its time
  let draft = null;                           // the setup being edited
  let started = st.exists;                    // the setup is shown (a new bracket after "Set up")
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const plural = (n, word, many = `${word}s`) => `${n} ${n === 1 ? word : many}`;

  // -------------------------------------------------------------------------
  // Setup values
  // -------------------------------------------------------------------------

  const DEFAULT_TIMING = { date: "", start: "10:00", raceMin: 10, heatMin: 10, clock: "24", breaks: [] };

  function setupOf(b) {
    b = b || {};
    const f = Core.normFormat(b.format);
    const raw = b.format && typeof b.format === "object" ? b.format : {};
    const tm = b.timing && typeof b.timing === "object" ? b.timing : {};
    return {
      title: typeof b.title === "string" ? b.title : "",
      format: {
        cars: raw.cars ?? f.cars, uneven: raw.uneven ?? f.uneven, lfHeats: raw.lfHeats ?? f.lfHeats,
        gfHeats: raw.gfHeats ?? f.gfHeats, points: (Array.isArray(raw.points) ? raw.points : f.points).join(", "),
      },
      seeds: Array.isArray(b.seeds) ? b.seeds.map(String) : [],
      scores: b.scores && typeof b.scores === "object" ? Object.fromEntries(Object.entries(b.scores).map(([k, v]) => [k, v == null ? "" : String(v)])) : {},
      // a stored null shows the structure the viewer generates for it (effectiveText)
      structure: typeof b.structure === "string" && b.structure.trim() ? b.structure : effectiveText(b),
      order: Array.isArray(b.order) ? b.order.map(String) : null,
      timing: {
        date: tm.date ?? DEFAULT_TIMING.date, start: tm.start ?? DEFAULT_TIMING.start,
        raceMin: tm.raceMin ?? DEFAULT_TIMING.raceMin, heatMin: tm.heatMin ?? tm.raceMin ?? DEFAULT_TIMING.heatMin,
        clock: String(tm.clock ?? DEFAULT_TIMING.clock) === "12" ? "12" : "24",
        breaks: (Array.isArray(tm.breaks) ? tm.breaks : []).map((x) => ({ after: x.after ?? 1, min: x.min ?? 15, label: x.label ?? "Break" })),
      },
    };
  }

  // The structure text a bracket.json runs with: the stored text when it fits the stored
  // seeds, else the one the viewer generates in its place (as RRBracket.derive does), for a
  // stored null or a text that does not fit.
  function effectiveText(b) {
    b = b || {};
    const seeds = Array.isArray(b.seeds) ? b.seeds.map(String) : [];
    const n = new Set(seeds).size;
    const text = typeof b.structure === "string" ? b.structure : "";
    if (text.trim()) {
      const p = Core.parseText(text);
      if (!p.errors.length && !Core.validate(p.races, n).length) return text;
    }
    return n >= 2 ? Core.toText(Core.generate(n, Core.normFormat(b.format))) : "";
  }

  function newSetup() {
    const s = setupOf(null);
    s.seeds = st.teams.map((t) => t.id);
    s.structure = s.seeds.length >= 2 ? Core.toText(Core.generate(s.seeds.length, Core.normFormat(formatPayload(s.format)))) : "";
    return s;
  }

  const num = (v) => {
    if (typeof v === "number") return v;
    const t = String(v ?? "").trim();
    return t !== "" && Number.isFinite(Number(t)) ? Number(t) : v;
  };

  function pointsOf(text) {
    const parts = String(text).split(/[\s,;]+/).filter(Boolean);
    const nums = parts.map(Number);
    return parts.length && nums.every(Number.isFinite) ? nums : text;
  }

  function formatPayload(f) {
    return { cars: num(f.cars), uneven: f.uneven, lfHeats: num(f.lfHeats), gfHeats: num(f.gfHeats), points: pointsOf(f.points) };
  }

  function cleanText(text) {
    return String(text || "").replace(/\r\n?/g, "\n").split("\n").map((l) => l.replace(/\s+$/, "")).join("\n").trim();
  }

  // What the server stores for a setup (so a draft can be compared with the saved one).
  function payload(s) {
    const scores = {};
    for (const id of s.seeds) {
      const v = s.scores[id];
      if (v === undefined || v === null || String(v).trim() === "") continue;
      scores[id] = num(String(v).trim());
    }
    return {
      title: s.title.trim(),
      format: formatPayload(s.format),
      seeds: s.seeds.slice(),
      scores,
      structure: cleanText(s.structure),
      order: s.order ? s.order.slice() : null,
      timing: {
        date: String(s.timing.date || "").trim(), start: String(s.timing.start || "").trim(),
        raceMin: num(s.timing.raceMin), heatMin: num(s.timing.heatMin), clock: s.timing.clock,
        breaks: s.timing.breaks.map((b) => ({ after: num(b.after), min: num(b.min), label: String(b.label || "").trim() || "Break" })),
      },
    };
  }

  const savedPayload = () => (st.exists ? payload(setupOf(st.bracket)) : null);
  const setupDirty = () => draft !== null && (!st.exists || !same(payload(draft), savedPayload()));

  function parsed(s = draft) {
    const text = s.structure || "";
    if (!text.trim()) return { races: [], errors: ["The structure is empty: press Generate, or write it."] };
    const p = Core.parseText(text);
    const errors = p.errors.length ? p.errors : Core.validate(p.races, s.seeds.length);
    return { races: p.races, errors };
  }

  const teamById = () => new Map(st.teams.map((t) => [t.id, t]));
  const savedResults = () => (st.bracket && st.bracket.results && typeof st.bracket.results === "object" ? st.bracket.results : {});
  const resultCount = () => Object.values(savedResults()).filter((heats) => Array.isArray(heats) && heats.some((x) => Array.isArray(x) && x.length)).length;
  const source = () => (st.bracket && st.bracket.results_source && typeof st.bracket.results_source === "object" ? st.bracket.results_source : {});
  const sheetSet = () => String(source().csv_url || "").trim() !== "";
  // The sheet code of what the saved bracket runs with (also for a stored null structure).
  const savedCode = () => {
    if (!st.exists) return null;
    const text = effectiveText(st.bracket);
    return text ? Core.structureCode(text, (st.bracket.seeds || []).map(String)) : null;
  };
  const storesNoStructure = () => st.exists && !(typeof st.bracket.structure === "string" && st.bracket.structure.trim());
  const draftCode = () => {
    const p = parsed();
    return p.errors.length ? null : Core.structureCode(p.races, draft.seeds);
  };

  // -------------------------------------------------------------------------
  // Layout
  // -------------------------------------------------------------------------

  const overview = h("section", { class: "card brk-overview", "aria-labelledby": "brk-overview-title" });
  const startCard = h("section", { class: "card brk-start", "aria-labelledby": "brk-start-title" });
  const setupForm = h("form", { class: "brk-setup", novalidate: true });
  const sheetCard = h("section", { class: "card", "aria-labelledby": "brk-sheet-title" });
  const resultsCard = h("section", { class: "card brk-results", "aria-labelledby": "brk-results-title" });
  const warnDialog = h("dialog", { class: "brk-dialog", "aria-labelledby": "brk-warn-title" });
  element.append(overview, startCard, setupForm, sheetCard, resultsCard, warnDialog);

  // A labelled field with a message line, like the shared form renderer draws them.
  let uid = 0;
  function field(label, input, { help = "", key = "", wide = false } = {}) {
    if (!input.id) input.id = `brk-f-${++uid}`;
    const msg = h("div", { class: "msg", hidden: true, id: `${input.id}-msg` });
    input.setAttribute("aria-describedby", msg.id);
    const el = h("div", { class: `field${wide ? " wide" : ""}`, dataset: { key } },
      h("label", { class: "label", for: input.id }, label), input, msg, help ? h("p", { class: "help" }, context.forms.richText(help)) : null);
    return { el, input, msg, key };
  }
  const fieldsByKey = new Map();
  const reg = (f) => { fieldsByKey.set(f.key, f); return f; };

  function showFieldProblems(problems) {
    for (const f of fieldsByKey.values()) { f.msg.hidden = true; put(f.msg); f.input.removeAttribute("aria-invalid"); }
    const left = [];
    for (const p of problems) {
      const key = String(p.key || "").replace(/\[\d+\].*$/, "");
      const f = fieldsByKey.get(p.key) || fieldsByKey.get(key);
      if (f && key !== "structure") {
        f.msg.append(h("p", { class: "error" }, p.message));
        f.msg.hidden = false;
        f.input.setAttribute("aria-invalid", "true");
      } else left.push(p);
    }
    return left;
  }

  // ---- teams and seeds ----------------------------------------------------

  const seedBody = h("tbody");
  const seedCount = h("span", { class: "muted" });
  const othersList = h("ul", { class: "brk-others" });
  const addAllBtn = h("button", { type: "button", class: "btn small" }, "Add all");
  const pasteArea = h("textarea", { id: "brk-paste", rows: "6", class: "mono", spellcheck: "false", placeholder: "One team per line, best first" });
  const pasteBtn = h("button", { type: "button", class: "btn" }, "Use this order");
  const pasteNote = h("div", { "aria-live": "polite" });
  const seedsMsg = h("div", { class: "msg", hidden: true });
  const teamsCard = h("section", { class: "card", "aria-labelledby": "brk-teams-title" },
    h("h2", { id: "brk-teams-title" }, "Teams and seeds"),
    h("p", { class: "muted" }, "The teams that race, best first: seed 1 is the strongest, and the bracket keeps the strongest apart "
      + "longest. Teams come from ", h("code", {}, "teams.json"), "; the qualifying score is shown beside the seed."),
    seedsMsg,
    h("div", { class: "brk-teams" },
      h("div", { class: "brk-seeds" },
        h("div", { class: "brk-subhead" }, h("h3", {}, "Racing"), seedCount),
        h("div", { class: "brk-scroll" }, h("table", { class: "brk-table brk-seed-table" },
          h("thead", {}, h("tr", {}, h("th", { scope: "col", class: "num" }, "Seed"), h("th", { scope: "col" }, "Team"),
            h("th", { scope: "col" }, "Qualifying score"), h("th", { scope: "col" }, h("span", { class: "sr-only" }, "Move or remove")))),
          seedBody))),
      h("div", { class: "brk-not-racing" },
        h("div", { class: "brk-subhead" }, h("h3", {}, "Not racing"), addAllBtn),
        othersList)),
    h("details", { class: "brk-paste" },
      h("summary", {}, "Paste an ordered list of names"),
      h("p", { class: "help" }, "One team per line, best first, as named in teams.json (ids work too). A score may follow after a tab, "
        + "as when copying two columns from a spreadsheet. Teams not listed stop racing."),
      pasteArea, h("div", { class: "actions" }, pasteBtn), pasteNote));

  function renderSeeds(focus) {
    const byId = teamById();
    put(seedBody);
    draft.seeds.forEach((id, i) => {
      const t = byId.get(id);
      const score = h("input", { type: "text", inputmode: "decimal", class: "brk-score", value: draft.scores[id] ?? "",
        "aria-label": `Qualifying score of ${t ? t.name : id}` });
      score.addEventListener("input", () => { draft.scores[id] = score.value; afterChange(); });
      const up = h("button", { type: "button", class: "btn icon", "aria-label": `Move ${t ? t.name : id} up`, disabled: i === 0 }, "↑");
      const down = h("button", { type: "button", class: "btn icon", "aria-label": `Move ${t ? t.name : id} down`, disabled: i === draft.seeds.length - 1 }, "↓");
      const remove = h("button", { type: "button", class: "btn small danger", "aria-label": `Stop ${t ? t.name : id} racing` }, "Remove");
      up.addEventListener("click", () => moveSeed(i, -1));
      down.addEventListener("click", () => moveSeed(i, 1));
      remove.addEventListener("click", () => {
        draft.seeds.splice(i, 1);
        renderSeeds({ index: Math.min(i, draft.seeds.length - 1), what: "remove" });
        seedsChanged();
      });
      seedBody.append(h("tr", { class: t ? null : "brk-unknown", dataset: { team: id } },
        h("td", { class: "num" }, String(i + 1)),
        h("td", {}, t ? t.name : [h("code", {}, id), h("span", { class: "brk-bad" }, " not in teams.json")]),
        h("td", {}, score),
        h("td", { class: "brk-tools" }, up, down, remove)));
      if (focus && focus.index === i) {
        const target = focus.what === "up" ? (i === 0 ? down : up) : focus.what === "down" ? (i === draft.seeds.length - 1 ? up : down) : remove;
        requestAnimationFrame(() => target.focus());
      }
    });
    if (!draft.seeds.length) seedBody.append(h("tr", {}, h("td", { colspan: "4", class: "muted" }, "No team races yet: add teams from the list.")));
    seedCount.textContent = plural(draft.seeds.length, "team");
    const seeded = new Set(draft.seeds);
    const others = st.teams.filter((t) => !seeded.has(t.id));
    put(othersList, ...others.map((t) => {
      const add = h("button", { type: "button", class: "btn small", "aria-label": `Add ${t.name} as seed ${draft.seeds.length + 1}` }, "Add");
      add.addEventListener("click", () => {
        draft.seeds.push(t.id);
        renderSeeds();
        seedsChanged();
      });
      return h("li", {}, h("span", {}, t.name, t.affiliation ? h("span", { class: "muted" }, ` · ${t.affiliation}`) : null), add);
    }));
    if (!others.length) othersList.append(h("li", { class: "muted" }, st.teams.length ? "Every team races." : "teams.json lists no teams."));
    addAllBtn.disabled = !others.length;
  }

  function moveSeed(i, delta) {
    const j = i + delta;
    if (j < 0 || j >= draft.seeds.length) return;
    [draft.seeds[i], draft.seeds[j]] = [draft.seeds[j], draft.seeds[i]];
    renderSeeds({ index: j, what: delta < 0 ? "up" : "down" });
    seedsChanged();
  }

  addAllBtn.addEventListener("click", () => {
    const seeded = new Set(draft.seeds);
    for (const t of st.teams) if (!seeded.has(t.id)) draft.seeds.push(t.id);
    renderSeeds();
    seedsChanged();
  });

  pasteBtn.addEventListener("click", () => {
    const loose = (s) => String(s).trim().replace(/\s+/g, " ").toLowerCase();
    const byId = new Map(st.teams.map((t) => [t.id, t]));
    const byName = new Map(st.teams.map((t) => [loose(t.name), t]));
    const seeds = [], unknown = [], twice = [];
    const scores = {};
    for (const raw of pasteArea.value.split(/\r?\n/)) {
      if (!raw.trim()) continue;
      const [namePart, scorePart] = raw.split("\t");
      const name = namePart.replace(/^\s*\d+\s*[.)]\s+/, "").trim();
      const t = byId.get(name) || byName.get(loose(name)) || byId.get(loose(name));
      if (!t) { unknown.push(name); continue; }
      if (seeds.includes(t.id)) { twice.push(t.name); continue; }
      seeds.push(t.id);
      if (scorePart !== undefined && scorePart.trim() !== "") scores[t.id] = scorePart.trim();
    }
    if (!seeds.length) {
      put(pasteNote, h("p", { class: "report-line fail" }, "No line names a team of teams.json; nothing changed."));
      return;
    }
    draft.seeds = seeds;
    for (const [id, v] of Object.entries(scores)) draft.scores[id] = v;
    renderSeeds();
    seedsChanged();
    put(pasteNote, 
      h("p", { class: "report-line ok" }, `${plural(seeds.length, "team")} now race in this order.`),
      unknown.length ? h("p", { class: "brk-warn" }, `Not teams of teams.json (left out): ${unknown.join(", ")}.`) : null,
      twice.length ? h("p", { class: "brk-warn" }, `Listed twice (kept once): ${twice.join(", ")}.`) : null);
  });

  // ---- format ---------------------------------------------------------------

  const carsIn = h("input", { type: "number", min: "2", max: "8", step: "1", inputmode: "numeric" });
  const unevenIn = h("select", {},
    h("option", { value: "topup" }, "Top-up"),
    h("option", { value: "bye" }, "Bye"));
  const lfIn = h("input", { type: "number", min: "1", max: "9", step: "1", inputmode: "numeric" });
  const gfIn = h("input", { type: "number", min: "1", max: "9", step: "1", inputmode: "numeric" });
  const pointsIn = h("input", { type: "text", class: "mono", spellcheck: "false", autocomplete: "off" });
  const formatCard = h("section", { class: "card", "aria-labelledby": "brk-format-title" },
    h("h2", { id: "brk-format-title" }, "Format"),
    h("p", { class: "muted" }, "Generate in Structure lays the bracket out with these settings; points count in the losers final and the grand final."),
    h("div", { class: "fields" },
      reg(field("Cars per race", carsIn, { key: "format.cars", help: "From 2 to 8. The last car of a winners race drops to the losers side." })).el,
      reg(field("When the teams do not divide evenly", unevenIn, { key: "format.uneven",
        help: "Top-up: the best teams race an upper heat filled with the lowest survivors. Bye: the best teams sit the round out." })).el,
      reg(field("Heats in the losers final", lfIn, { key: "format.lfHeats", help: "1 to 9; more than one makes it a points series." })).el,
      reg(field("Heats in the grand final", gfIn, { key: "format.gfHeats", help: "1 to 9." })).el,
      reg(field("Points per place", pointsIn, { key: "format.points", help: "1st place first, e.g. `3, 2, 1, 0`." })).el));

  carsIn.addEventListener("input", () => { draft.format.cars = carsIn.value; afterChange(); });
  unevenIn.addEventListener("change", () => { draft.format.uneven = unevenIn.value; afterChange(); });
  lfIn.addEventListener("input", () => { draft.format.lfHeats = lfIn.value; afterChange(); });
  gfIn.addEventListener("input", () => { draft.format.gfHeats = gfIn.value; afterChange(); });
  pointsIn.addEventListener("input", () => { draft.format.points = pointsIn.value; afterChange(); });

  // ---- structure and order ----------------------------------------------------

  const genBtn = h("button", { type: "button", class: "btn" }, "Generate");
  const genNote = h("span", { class: "muted brk-gen-note" });
  const structIn = h("textarea", { id: "brk-structure", class: "mono brk-structure", spellcheck: "false", autocomplete: "off", rows: "10" });
  const structReport = h("div", { class: "brk-struct-report", "aria-live": "polite", id: "brk-structure-report" });
  structIn.setAttribute("aria-describedby", structReport.id);
  const orderIn = h("input", { type: "text", id: "brk-order", class: "mono", spellcheck: "false", autocomplete: "off" });
  const orderReset = h("button", { type: "button", class: "btn small" }, "Reset to default");
  const orderNote = h("p", { class: "help", id: "brk-order-note" });
  const orderMsg = h("div", { class: "msg", hidden: true });
  const structCard = h("section", { class: "card", "aria-labelledby": "brk-struct-title" },
    h("h2", { id: "brk-struct-title" }, "Structure"),
    h("p", { class: "muted" }, "One race per line: its id, its side (", h("code", {}, "W1"), " winners round 1, ", h("code", {}, "L"), " losers, ",
      h("code", {}, "LF"), " losers final, ", h("code", {}, "GF"), " grand final), ", h("code", {}, "x4"), " for a series of four heats, then its cars: ",
      h("code", {}, "#3"), " is seed 3, ", h("code", {}, "A2"), " the 2nd place of race A. Generate proposes one for the teams and the format; "
      + "edit it freely, it is checked as you type."),
    h("div", { class: "actions" }, genBtn, genNote),
    h("label", { class: "label", for: structIn.id }, "Structure text"), structIn, structReport,
    h("div", { class: "brk-order" },
      h("label", { class: "label", for: orderIn.id }, "Running order"),
      h("div", { class: "brk-inline" }, orderIn, orderReset), orderMsg, orderNote));
  orderIn.setAttribute("aria-describedby", "brk-order-note");

  genBtn.addEventListener("click", () => {
    const n = draft.seeds.length;
    if (n < 2) {
      context.message("Choose at least two teams first.", "warning");
      return;
    }
    const fmt = formatPayload(draft.format);
    const races = Core.generate(n, Core.normFormat(typeof fmt.points === "string" ? { ...fmt, points: undefined } : fmt));
    draft.structure = Core.toText(races);
    draft.order = null;
    structIn.value = draft.structure;
    fitRows(structIn);
    genNote.textContent = `Generated for ${plural(n, "team")}, ${Core.normFormat(fmt).cars} cars per race: ${plural(races.length, "race")}.`;
    afterChange();
  });
  structIn.addEventListener("input", () => { draft.structure = structIn.value; fitRows(structIn); afterChange(); });
  orderIn.addEventListener("input", () => {
    const ids = orderIn.value.toUpperCase().split(/[\s,]+/).filter(Boolean);
    const p = parsed();
    draft.order = !p.errors.length && same(ids, Core.defaultOrder(p.races)) ? null : ids;
    afterChange({ keepOrderInput: true });
  });
  orderReset.addEventListener("click", () => { draft.order = null; afterChange(); });

  function fitRows(area) {
    area.rows = Math.min(28, Math.max(6, String(area.value).split("\n").length + 1));
  }

  // ---- timing and title -----------------------------------------------------

  const titleIn = h("input", { type: "text", autocomplete: "off" });
  const dateIn = h("input", { type: "text", autocomplete: "off", placeholder: "e.g. Wednesday 30/09/2026" });
  const startIn = h("input", { type: "text", class: "mono", autocomplete: "off", placeholder: "HH:MM" });
  const raceMinIn = h("input", { type: "number", min: "1", step: "1" });
  const heatMinIn = h("input", { type: "number", min: "1", step: "1" });
  const clockIn = h("select", {}, h("option", { value: "24" }, "24-hour (14:30)"), h("option", { value: "12" }, "12-hour (2:30pm)"));
  const breakBody = h("tbody");
  const addBreak = h("button", { type: "button", class: "btn small" }, "Add a break");
  const timingNote = h("p", { class: "brk-timing-note", "aria-live": "polite" });
  const timingCard = h("section", { class: "card", "aria-labelledby": "brk-timing-title" },
    h("h2", { id: "brk-timing-title" }, "Timing and title"),
    h("div", { class: "fields" },
      reg(field("Title", titleIn, { key: "title", help: "Optional. Shown in the full-screen bracket's top bar; without it the event's name is used." })).el,
      reg(field("Date", dateIn, { key: "timing.date", help: "Free text shown beside the title." })).el,
      reg(field("First race starts", startIn, { key: "timing.start", help: "e.g. `10:00`." })).el,
      reg(field("Minutes per race", raceMinIn, { key: "timing.raceMin", help: "A race of one heat." })).el,
      reg(field("Minutes per heat in a series", heatMinIn, { key: "timing.heatMin", help: "Each heat of the losers and grand finals." })).el,
      reg(field("Clock", clockIn, { key: "timing.clock" })).el),
    h("div", { class: "brk-breaks" },
      h("div", { class: "brk-subhead" }, h("h3", {}, "Breaks"), addBreak),
      h("table", { class: "brk-table brk-break-table" },
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "After race"), h("th", { scope: "col" }, "Minutes"), h("th", { scope: "col" }, "Label"),
          h("th", { scope: "col" }, h("span", { class: "sr-only" }, "Remove")))),
        breakBody)),
    timingNote);
  reg({ key: "timing.breaks", el: null, input: addBreak, msg: h("div", { class: "msg", hidden: true }) });

  titleIn.addEventListener("input", () => { draft.title = titleIn.value; afterChange(); });
  dateIn.addEventListener("input", () => { draft.timing.date = dateIn.value; afterChange(); });
  startIn.addEventListener("input", () => { draft.timing.start = startIn.value; afterChange(); });
  raceMinIn.addEventListener("input", () => { draft.timing.raceMin = raceMinIn.value; afterChange(); });
  heatMinIn.addEventListener("input", () => { draft.timing.heatMin = heatMinIn.value; afterChange(); });
  clockIn.addEventListener("change", () => { draft.timing.clock = clockIn.value; afterChange(); });
  addBreak.addEventListener("click", () => {
    const last = draft.timing.breaks[draft.timing.breaks.length - 1];
    draft.timing.breaks.push({ after: last ? Number(last.after) + 4 || 4 : 4, min: 15, label: "Break" });
    renderBreaks(true);
    afterChange();
  });

  function renderBreaks(focusLast = false) {
    put(breakBody);
    draft.timing.breaks.forEach((b, i) => {
      const after = h("input", { type: "number", min: "1", step: "1", value: b.after, "aria-label": `Break ${i + 1}: after race` });
      const min = h("input", { type: "number", min: "1", step: "1", value: b.min, "aria-label": `Break ${i + 1}: minutes` });
      const label = h("input", { type: "text", value: b.label, "aria-label": `Break ${i + 1}: label` });
      const remove = h("button", { type: "button", class: "btn small danger", "aria-label": `Remove break ${i + 1}` }, "Remove");
      after.addEventListener("input", () => { b.after = after.value; afterChange(); });
      min.addEventListener("input", () => { b.min = min.value; afterChange(); });
      label.addEventListener("input", () => { b.label = label.value; afterChange(); });
      remove.addEventListener("click", () => { draft.timing.breaks.splice(i, 1); renderBreaks(); afterChange(); addBreak.focus(); });
      breakBody.append(h("tr", {}, h("td", {}, after), h("td", {}, min), h("td", {}, label), h("td", {}, remove)));
      if (focusLast && i === draft.timing.breaks.length - 1) requestAnimationFrame(() => after.focus());
    });
    if (!draft.timing.breaks.length) breakBody.append(h("tr", {}, h("td", { colspan: "4", class: "muted" }, "No breaks.")));
  }

  // ---- save bar ----------------------------------------------------------------

  const saveBtn = h("button", { type: "submit", class: "btn primary" }, "Save bracket setup");
  const discardBtn = h("button", { type: "button", class: "btn" }, "Discard changes");
  const saveStatus = h("span", { class: "save-status", "aria-live": "polite" });
  const summary = h("div", { class: "form-summary", role: "alert", tabindex: "-1", hidden: true });
  setupForm.append(teamsCard, formatCard, structCard, timingCard, summary,
    h("div", { class: "form-actions" }, saveBtn, discardBtn, saveStatus));
  let savedAt = "";

  // -------------------------------------------------------------------------
  // Derived displays
  // -------------------------------------------------------------------------

  function afterChange({ keepOrderInput = false } = {}) {
    const p = parsed();
    // structure report
    structIn.toggleAttribute("aria-invalid", p.errors.length > 0);
    if (p.errors.length) {
      const shown = p.errors.slice(0, 8);
      const hint = p.races.length && !p.errors.some((e) => e.startsWith("Line ")) && draft.seeds.length >= 2
        ? h("p", { class: "help" }, `The structure must fit the ${plural(draft.seeds.length, "seeded team")}; press Generate for a new one.`) : null;
      put(structReport, 
        h("ul", { class: "problem-list" }, shown.map((e) => h("li", { class: "error" }, h("span", { class: "level" }, "error"), e))),
        p.errors.length > shown.length ? h("p", { class: "muted" }, `and ${p.errors.length - shown.length} more`) : null, hint);
    } else {
      const heats = p.races.reduce((n, r) => n + r.heats, 0);
      const code = Core.structureCode(p.races, draft.seeds);
      const changes = st.exists && savedCode() !== code;
      put(structReport, 
        h("p", { class: "report-line ok" }, `Valid: ${plural(p.races.length, "race")} (${plural(heats, "heat")}) for ${plural(draft.seeds.length, "team")}. `,
          h("span", { class: "brk-code" }, `Sheet code bracket:${code}`)),
        changes && (resultCount() || sheetSet())
          ? h("p", { class: "brk-warn" }, `Saving changes the sheet code (it was bracket:${savedCode() || "none"})`
            + `${resultCount() ? ` and clears the results of ${plural(resultCount(), "race")}` : ""}`
            + `${sheetSet() ? "; the uploaded results sheet will no longer match, so make a new one" : ""}.`)
          : null);
    }
    // running order
    orderMsg.hidden = true;
    orderIn.removeAttribute("aria-invalid");
    if (!p.errors.length) {
      const def = Core.defaultOrder(p.races);
      if (!keepOrderInput) orderIn.value = (draft.order || def).join(" ");
      if (draft.order && !Core.validOrder(draft.order, p.races)) {
        put(orderMsg, h("p", { class: "error" }, "List every race once, each after the races that feed it."));
        orderMsg.hidden = false;
        orderIn.setAttribute("aria-invalid", "true");
      }
      orderNote.textContent = draft.order ? "A custom order. Races are numbered in this order on the page and in the sheet."
        : "The default order: winners races in bracket order, each losers race as soon as its cars are known, then the finals.";
      orderReset.disabled = !draft.order;
      orderIn.disabled = false;
    } else {
      if (!keepOrderInput) orderIn.value = draft.order ? draft.order.join(" ") : "";
      orderNote.textContent = "Fix the structure to set the running order.";
      orderReset.disabled = !draft.order;
    }
    // timing summary
    if (!p.errors.length) {
      const order = draft.order && Core.validOrder(draft.order, p.races) ? draft.order : Core.defaultOrder(p.races);
      const t = payload(draft).timing;
      const sched = Core.schedule(p.races, order, { start: t.start, raceMin: t.raceMin, heatMin: t.heatMin, breaks: t.breaks });
      timingNote.textContent = `${plural(sched.races, "race")} from ${Core.fmtTime(Core.parseTime(t.start), t.clock)} to ${Core.fmtTime(sched.end, t.clock)}`
        + `${t.breaks.length ? `, with ${plural(t.breaks.length, "break")}` : ""}.`;
    } else timingNote.textContent = "";
    // seeds count problems
    seedsMsg.hidden = draft.seeds.length >= 2;
    put(seedsMsg, draft.seeds.length >= 2 ? "" : h("p", { class: "error" }, "A bracket needs at least two teams."));
    refreshDirty();
  }

  const seedsChanged = () => afterChange();

  function refreshDirty() {
    const dirty = setupDirty();
    discardBtn.disabled = !dirty || !st.exists;
    saveStatus.className = `save-status${dirty ? " dirty" : savedAt ? " saved" : ""}`;
    saveStatus.textContent = dirty ? (st.exists ? "Unsaved changes" : "Not saved yet: bracket.json is created when you save") : savedAt ? `Saved at ${savedAt}` : "";
    context.setDirty(dirty || linkDirty());
    renderSheetCardState();
  }

  function fillInputs() {
    carsIn.value = draft.format.cars;
    unevenIn.value = draft.format.uneven === "bye" ? "bye" : "topup";
    lfIn.value = draft.format.lfHeats;
    gfIn.value = draft.format.gfHeats;
    pointsIn.value = draft.format.points;
    structIn.value = draft.structure;
    fitRows(structIn);
    titleIn.value = draft.title;
    titleIn.placeholder = st.title;
    dateIn.value = draft.timing.date;
    startIn.value = draft.timing.start;
    raceMinIn.value = draft.timing.raceMin;
    heatMinIn.value = draft.timing.heatMin;
    clockIn.value = draft.timing.clock;
    genNote.textContent = "";
    renderSeeds();
    renderBreaks();
    showFieldProblems([]);
    summary.hidden = true;
    afterChange();
  }

  // -------------------------------------------------------------------------
  // Saving the setup
  // -------------------------------------------------------------------------

  function confirmChange(info) {
    return new Promise((resolve) => {
      const results = info.results;
      const yes = h("button", { type: "button", class: "btn primary danger-fill" }, results ? "Clear the results and save" : "Save the change");
      const no = h("button", { type: "button", class: "btn" }, "Keep editing");
      put(warnDialog, 
        h("h2", { id: "brk-warn-title" }, "Change the bracket?"),
        h("p", {}, "The structure or the seeds change, so the bracket is no longer the one its results and sheet belong to."),
        h("ul", { class: "brk-warn-list" },
          results ? h("li", {}, h("strong", {}, `The results entered so far (${plural(results, "race")}) will be cleared`),
            source().frozen ? ", and the results stop being frozen." : ".") : null,
          h("li", {}, "The results sheet's code changes from ", h("code", {}, `bracket:${info.old_code || "none"}`), " to ",
            h("code", {}, `bracket:${info.new_code}`), info.sheet
              ? ". The sheet already uploaded no longer matches and the Results page will ignore it: download a new sheet and upload it to Google Sheets."
              : ". Download the results sheet again after saving.")),
        h("div", { class: "dialog-actions" }, no, yes));
      const done = (v) => { warnDialog.close(); resolve(v); };
      yes.addEventListener("click", () => done(true));
      no.addEventListener("click", () => done(false));
      warnDialog.addEventListener("cancel", () => resolve(false), { once: true });
      warnDialog.showModal();
      no.focus();
    });
  }

  async function saveSetup() {
    showFieldProblems([]);
    summary.hidden = true;
    const p = parsed();
    if (p.errors.length) {
      showSummary([{ key: "structure", message: p.errors[0] + (p.errors.length > 1 ? ` (and ${p.errors.length - 1} more)` : "") }]);
      structIn.focus();
      return;
    }
    if (draft.order && !Core.validOrder(draft.order, p.races)) {
      showSummary([{ key: "order", message: "The running order does not fit the structure; reset it to the default." }]);
      orderIn.focus();
      return;
    }
    let clear = false;
    const code = Core.structureCode(p.races, draft.seeds);
    if (st.exists && savedCode() !== code && (resultCount() || sheetSet())) {
      clear = await confirmChange({ results: resultCount(), sheet: sheetSet(), old_code: savedCode(), new_code: code });
      if (!clear) return;
    }
    await postSetup(clear);
  }

  async function postSetup(clear) {
    saveBtn.disabled = true;
    saveStatus.className = "save-status";
    saveStatus.textContent = "Saving…";
    try {
      const res = await context.route.post("setup", {
        setup: payload(draft), mtime: st.exists ? st.mtime : null, clear_results: clear,
        effective_structure: st.exists ? effectiveText(st.bracket) : null,
      });
      const created = !st.exists;
      st = res;
      draft = setupOf(st.bracket);
      started = true;
      savedAt = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      fillInputs();
      renderAll({ viewer: true });
      context.message(created ? "Created bracket.json." : `Saved the bracket setup${clear ? "; the results were cleared" : ""}.`, "success");
    } catch (e) {
      if (e.status === 428) {
        saveBtn.disabled = false;
        const ok = await confirmChange(e.data);
        if (ok) return postSetup(true);
      } else if (e.status === 409) {
        context.showConflict("bracket.json");
      } else if (e.status === 422) {
        showSummary(e.data.problems || [{ key: "", message: e.message }]);
        context.message("The bracket setup was not saved: fix the marked fields.", "error");
      } else {
        context.message(`Not saved: ${e.message}`, "error");
      }
      refreshDirty();
      if (e.status !== 428) {
        saveStatus.className = "save-status dirty";
        saveStatus.textContent = e.status === 409 ? "Not saved: bracket.json changed on disk" : "Not saved";
      }
    } finally {
      saveBtn.disabled = false;
    }
  }

  function showSummary(problems) {
    const left = showFieldProblems(problems);
    const list = left.length ? left : problems;
    put(summary, h("strong", {}, `Not saved: ${plural(problems.length, "problem")}.`),
      h("ul", {}, list.map((p) => h("li", {}, p.key ? h("code", {}, p.key) : null, ` ${p.message}`))));
    summary.hidden = false;
    summary.focus();
  }

  setupForm.addEventListener("submit", (ev) => { ev.preventDefault(); saveSetup(); });
  discardBtn.addEventListener("click", () => {
    draft = setupOf(st.bracket);
    fillInputs();
  });

  // -------------------------------------------------------------------------
  // Overview and start
  // -------------------------------------------------------------------------

  function renderOverview() {
    overview.hidden = !st.exists;
    startCard.hidden = st.exists || started;
    if (!st.exists) {
      const enough = st.teams.length >= 2;
      const go = h("button", { type: "button", class: "btn primary", disabled: !enough }, "Set up the bracket");
      go.addEventListener("click", () => {
        started = true;
        draft = newSetup();
        fillInputs();
        renderAll();
        saveBtn.textContent = "Create bracket.json";
        teamsCard.scrollIntoView({ block: "start" });
      });
      put(startCard, 
        h("h2", { id: "brk-start-title" }, "Set up the bracket"),
        h("p", {}, "This event has no ", h("code", {}, "bracket.json"), " yet. The bracket decides who races whom in the multi-car races; "
          + "once it exists the Results page shows it with the standings, and ", h("code", {}, "bracket.html"), " shows it full screen."),
        h("p", { class: "muted" }, enough
          ? `Setting up starts with all ${st.teams.length} teams of teams.json in their listed order, the usual format and a generated structure; nothing is written until you save.`
          : "teams.json lists fewer than two teams. Publish the certified teams from the Certification section (or add them to teams.json by hand), then reload."),
        h("div", { class: "actions" }, go));
      return;
    }
    const b = st.bracket;
    const seeds = Array.isArray(b.seeds) ? b.seeds.length : 0;
    const running = effectiveText(b);
    const races = running ? Core.parseText(running).races : null;
    const src = source();
    const sheetText = src.frozen ? "Results are frozen in bracket.json." : sheetSet() ? "Results are read live from the results sheet." : "No results sheet: results come from bracket.json.";
    put(overview, 
      h("h2", { id: "brk-overview-title" }, st.title),
      h("dl", { class: "brk-facts" },
        h("div", {}, h("dt", {}, "Teams"), h("dd", {}, String(seeds))),
        h("div", {}, h("dt", {}, "Races"), h("dd", {}, races ? `${races.length} (${races.reduce((n, r) => n + r.heats, 0)} heats)` : "–")),
        h("div", {}, h("dt", {}, "Results"), h("dd", {}, `${resultCount()} race${resultCount() === 1 ? "" : "s"}`)),
        h("div", {}, h("dt", {}, "Sheet code"), h("dd", { class: "brk-code" }, st.code ? `bracket:${st.code}` : "–"))),
      h("p", { class: "muted" }, sheetText, st.has_event ? "" : " This folder has no event.json: the bracket stands alone (export it with `event-tools bracket export`)."),
      storesNoStructure()
        ? h("p", { class: "brk-note" }, "bracket.json stores no structure, so the bracket is generated from the seeds and the "
          + "format: the generated one is shown under Structure. Save the setup to store it; the results sheet is made from the stored structure.")
        : st.structure_errors.length ? h("ul", { class: "problem-list" }, st.structure_errors.slice(0, 5).map((e) =>
          h("li", { class: "error" }, h("span", { class: "level" }, "error"), `bracket.json: ${e}`))) : null);
  }

  // -------------------------------------------------------------------------
  // Results sheet: download, link, check, freeze
  // -------------------------------------------------------------------------

  const xlsxBtn = h("button", { type: "button", class: "btn primary" }, "Download the results sheet (.xlsx)");
  const xlsxNote = h("p", { class: "help brk-xlsx-note" });
  const linkIn = h("input", { type: "text", id: "brk-link", class: "mono", spellcheck: "false", autocomplete: "off",
    placeholder: "Paste the Google Sheets share link, or a CSV address" });
  const refreshIn = h("input", { type: "number", id: "brk-refresh", min: "15", max: "3600", step: "1" });
  const linkField = reg(field("Sheet link", linkIn, { key: "link", wide: true, help: "Share the sheet as “anyone with the link can view” first." }));
  const refreshField = reg(field("Read every (seconds)", refreshIn, { key: "refresh_seconds", help: "From 15 to 3600. The Results page re-reads the sheet this often." }));
  const csvShown = h("p", { class: "help brk-csv-url" });
  const linkSave = h("button", { type: "button", class: "btn" }, "Save the link");
  const linkStatus = h("span", { class: "save-status", "aria-live": "polite" });
  const frozenLine = h("div", { class: "brk-frozen" });
  const checkBtn = h("button", { type: "button", class: "btn" }, "Check the sheet");
  const checkOut = h("div", { class: "brk-check", "aria-live": "polite" });
  const freezeBtn = h("button", { type: "button", class: "btn" }, "Freeze the results");
  const freezeOut = h("div", { class: "brk-freeze", "aria-live": "polite" });
  sheetCard.append(
    h("h2", { id: "brk-sheet-title" }, "Results sheet"),
    h("p", { class: "muted" }, "Live results come from a Google Sheet that holds only results, typed in with dropdowns. Download the sheet, "
      + "upload it to Google Sheets once, share it as “anyone with the link can view” and paste its link here. The sheet belongs to "
      + "this structure and these seeds: change either and a new sheet is needed."),
    h("div", { class: "actions" }, xlsxBtn), xlsxNote,
    h("div", { class: "fields brk-link-fields" }, linkField.el, refreshField.el),
    csvShown,
    h("div", { class: "actions" }, linkSave, linkStatus),
    frozenLine,
    h("h3", { class: "brk-h3" }, "Check the sheet"),
    h("p", { class: "muted" }, "Reads the sheet now (through the Event Manager, which fetches it) and shows, row by row, what the Results page "
      + "counts and what it drops and why, by the bracket page's own rules."),
    h("div", { class: "actions" }, checkBtn), checkOut,
    h("h3", { class: "brk-h3" }, "Freeze"),
    h("p", { class: "muted" }, "After the event: read the sheet one last time and store its results in bracket.json, so the archive never "
      + "depends on Google. The Results page then stops reading the sheet."),
    h("div", { class: "actions" }, freezeBtn), freezeOut);

  function linkValues() {
    return { link: linkIn.value.trim(), refresh_seconds: num(refreshIn.value) };
  }
  function linkSaved() {
    const s = source();
    return { link: String(s.csv_url || ""), refresh_seconds: s.refresh_seconds ?? 60 };
  }
  const linkDirty = () => st.exists && !same(linkValues(), linkSaved());

  function fillLink() {
    const s = linkSaved();
    linkIn.value = s.link;
    refreshIn.value = s.refresh_seconds;
    showLinkHint();
  }

  function showLinkHint() {
    const v = linkIn.value.trim();
    const url = v ? View.csvUrl(v) : "";
    put(csvShown, ...(url && url !== v ? ["Read as CSV from ", h("code", {}, url)] : url ? ["Read from ", h("code", {}, url)] : ["No sheet: results come from bracket.json."]));
  }

  function renderSheetCardState() {
    if (!st.exists) return;
    const dirty = setupDirty();
    const valid = st.code && !st.structure_errors.length;
    xlsxBtn.disabled = dirty || !valid;
    xlsxNote.textContent = dirty ? "Save the bracket setup first: the sheet is made from the saved bracket."
      : storesNoStructure() ? "bracket.json stores no structure yet: save the setup to store the generated one, then make the sheet."
        : !valid ? "The saved bracket has no valid structure yet."
        : `The sheet lists every heat in running order and carries the code bracket:${st.code}.`;
    const src = source();
    put(frozenLine);
    if (src.frozen) {
      const unfreeze = h("button", { type: "button", class: "btn small" }, "Unfreeze");
      unfreeze.addEventListener("click", () => saveLink({ frozen: false }));
      frozenLine.append(h("p", { class: "brk-note" }, "The results are frozen: the Results page shows the results stored in bracket.json and does not read the sheet. ", unfreeze));
    }
    linkSave.disabled = !linkDirty();
    if (linkDirty()) { linkStatus.className = "save-status dirty"; linkStatus.textContent = "Unsaved link"; } else if (linkStatus.textContent === "Unsaved link") linkStatus.textContent = "";
    freezeBtn.disabled = !sheetSet();
    checkBtn.disabled = !linkIn.value.trim();
  }

  linkIn.addEventListener("input", () => { showLinkHint(); refreshDirty(); });
  refreshIn.addEventListener("input", refreshDirty);

  async function saveLink(extra = {}) {
    showFieldProblems([]);
    const v = linkValues();
    if (!Number.isInteger(v.refresh_seconds) || v.refresh_seconds < 15 || v.refresh_seconds > 3600) {
      showFieldProblems([{ key: "refresh_seconds", message: "A whole number of seconds from 15 to 3600." }]);
      refreshIn.focus();
      return;
    }
    linkSave.disabled = true;
    try {
      st = await context.route.post("source", { ...v, ...extra, mtime: st.mtime });
      fillLink();
      renderAll({ viewer: true });
      linkStatus.className = "save-status saved";
      linkStatus.textContent = `Saved at ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
      context.message(extra.frozen === false ? "The results are no longer frozen." : "Saved the sheet link.", "success");
    } catch (e) {
      if (e.status === 409) context.showConflict("bracket.json");
      else if (e.status === 422) showFieldProblems(e.data.problems || []);
      else context.message(`Not saved: ${e.message}`, "error");
    } finally {
      refreshDirty();
    }
  }
  linkSave.addEventListener("click", () => saveLink());

  xlsxBtn.addEventListener("click", async () => {
    xlsxBtn.disabled = true;
    try {
      const res = await context.route.post("sheet/xlsx", { mtime: st.mtime });
      const bytes = Uint8Array.from(atob(res.data), (c) => c.charCodeAt(0));
      downloadBlob(h, res.name, new Blob([bytes], { type: XLSX }));
      st = res.state;          // the sheet's team names are recorded in bracket.json
      renderAll();
      context.message(`Made ${res.name}. Upload it to Google Sheets once and paste its share link below.`, "success");
    } catch (e) {
      if (e.status === 409) context.showConflict("bracket.json");
      else context.message(`No sheet: ${e.message}`, "error");
    } finally {
      refreshDirty();
    }
  });

  checkBtn.addEventListener("click", async () => {
    checkBtn.disabled = true;
    put(checkOut, h("p", { class: "muted" }, "Reading the sheet…"));
    let res;
    try {
      res = await context.route.get("sheet/check", { url: linkIn.value.trim() });
    } catch (e) {
      put(checkOut, h("p", { class: "report-line fail" }, `The sheet could not be read: ${e.message}`));
      checkBtn.disabled = false;
      return;
    }
    checkBtn.disabled = false;
    put(checkOut, ...sheetReport(res));
  });

  // The rows of a sheet, judged by the viewer's own reading rules (RRBracket.readSheet).
  function sheetReport(res) {
    const data = { title: st.title, bracket: st.bracket, teams: st.teams };
    const state = View.toState(data);
    const D = View.derive(state);
    // exactly the viewer's reading: the names the sheet was written with count too
    const rep = View.readSheet(res.text, { races: D.races, teams: state.teams, format: state.format, order: D.order, code: D.code,
      sheetNames: state.source.sheetNames });
    const out = [h("p", { class: "help" }, `Read ${Math.max(1, Math.round(res.bytes / 1024))} KB from `, h("code", {}, res.url),
      ` at ${new Date(res.fetched * 1000).toLocaleTimeString()}.`)];
    if (rep.error) {
      out.push(h("p", { class: "report-line fail" }, rep.mismatch ? "The structure code does not match. " : "", rep.error));
      if (setupDirty()) out.push(h("p", { class: "help" }, "Checked against the saved bracket; the setup has unsaved changes."));
      return out;
    }
    out.push(h("p", { class: "report-line ok" }, `The code bracket:${rep.code} matches this bracket. ${plural(rep.counted, "heat")} count`
      + `${rep.dropped.length ? `, ${plural(rep.dropped.length, "row")} dropped` : ""}.`));
    // row by row
    const rows = View.parseCSV(res.text);
    const loose = (s) => String(s ?? "").trim().replace(/\s+/g, " ").toLowerCase();
    // the header is the first row with "Race", "Heat" and "1st" cells, as the viewer finds it
    const hi = rows.findIndex((r) => ["race", "heat", "1st"].every((name) => r.some((c) => loose(c) === name)));
    const head = rows[hi] || [];
    const col = { race: head.findIndex((c) => loose(c) === "race"), heat: head.findIndex((c) => loose(c) === "heat"), places: [] };
    head.forEach((c, j) => { const m = /^(\d+)(st|nd|rd|th)$/.exec(loose(c)); if (m) col.places.push([Number(m[1]), j]); });
    col.places.sort((a, b) => a[0] - b[0]);
    const dropped = new Map();
    for (const d of rep.dropped) dropped.set(d.row, d.reason);
    for (const d of rep.replaced || []) if (!dropped.has(d.row)) dropped.set(d.row, d.reason || `Replaced by row ${d.by || "below"}.`);
    const cell = (r, j) => (j >= 0 && j < r.length ? String(r[j]).trim() : "");
    const lines = [];
    const lastFor = new Map();
    for (let i = hi + 1; i < rows.length; i++) {
      const r = rows[i];
      if (!r.some((c) => String(c).trim())) continue;
      const rid = cell(r, col.race).toUpperCase();
      const race = D.byId[rid];
      const heatText = cell(r, col.heat);
      const heat = heatText === "" && race && race.heats === 1 ? 1 : parseInt(heatText, 10);
      const cars = race ? race.slots.length : col.places.length;
      const names = col.places.filter(([p]) => p <= cars).map(([, j]) => cell(r, j));
      const line = { row: i + 1, race: rid, heat: heatText, names, status: "", reason: "" };
      if (dropped.has(line.row)) { line.status = "dropped"; line.reason = dropped.get(line.row); } else {
        const got = race && rep.results[rid] && rep.results[rid][heat - 1];
        if (got && Object.keys(got).length) {
          line.status = "counts";
          const key = `${rid}:${heat}`;
          if (lastFor.has(key)) { const prev = lastFor.get(key); prev.status = "dropped"; prev.reason = `Replaced by row ${line.row}.`; }
          lastFor.set(key, line);
        } else if (names.every((n) => !n)) { line.status = "waiting"; line.reason = "Not run yet."; } else { line.status = "dropped"; line.reason = "Not counted."; }
      }
      lines.push(line);
    }
    const label = { counts: "Counts", dropped: "Dropped", waiting: "Not run yet" };
    out.push(h("div", { class: "brk-scroll" }, h("table", { class: "brk-table brk-check-table" },
      h("thead", {}, h("tr", {}, ...["Row", "Race", "Heat", "Places", "Result"].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, lines.map((l) => h("tr", { class: `is-${l.status}`, dataset: { row: l.row, status: l.status } },
        h("td", { class: "num" }, String(l.row)), h("td", {}, l.race), h("td", {}, l.heat),
        h("td", {}, l.names.filter(Boolean).join(" · ")),
        h("td", {}, h("strong", {}, label[l.status]), l.status === "dropped" || l.status === "waiting" ? h("span", { class: "muted" }, ` ${l.reason}`) : null)))))));
    if (setupDirty()) out.push(h("p", { class: "help" }, "Checked against the saved bracket; the setup has unsaved changes."));
    return out;
  }

  freezeBtn.addEventListener("click", async () => {
    if (!window.confirm("Freeze the results? The sheet is read one last time, its results replace those in bracket.json, and the Results page stops reading the sheet.")) return;
    freezeBtn.disabled = true;
    put(freezeOut, h("p", { class: "muted" }, "Reading the sheet and freezing…"));
    try {
      const res = await context.route.post("freeze", { mtime: st.mtime });
      st = res.state;
      const s = res.summary;
      const notes = Object.entries(s).filter(([k, v]) => typeof v === "string" && !["code"].includes(k)).map(([, v]) => v);
      put(freezeOut, 
        h("p", { class: "report-line ok" }, `Frozen: ${plural(s.races, "race")}, ${plural(s.heats, "heat")} stored in bracket.json.`),
        ...notes.map((n) => h("p", { class: "help" }, n)),
        s.skipped && s.skipped.length ? h("div", {},
          h("p", { class: "brk-warn" }, `${plural(s.skipped.length, "row")} of the sheet ${s.skipped.length === 1 ? "was" : "were"} skipped:`),
          h("div", { class: "brk-scroll" }, h("table", { class: "brk-table" },
            h("thead", {}, h("tr", {}, ...["Row", "Race", "Heat", "Reason"].map((t) => h("th", { scope: "col" }, t)))),
            h("tbody", {}, s.skipped.map((x) => h("tr", {}, h("td", { class: "num" }, String(x.row)), h("td", {}, x.race), h("td", {}, String(x.heat)), h("td", {}, x.reason))))))) : null,
        h("p", { class: "help" }, "The bracket page also checks that each stored heat's teams are the cars of that race: see its check above the bracket under Results."));
      renderAll({ viewer: true });
      context.message("Froze the results into bracket.json.", "success");
    } catch (e) {
      put(freezeOut, h("p", { class: "report-line fail" }, e.message));
      if (e.status === 409 && e.data.file) context.showConflict("bracket.json");
    } finally {
      refreshDirty();
    }
  });

  // -------------------------------------------------------------------------
  // Results entered by hand, and the exports
  // -------------------------------------------------------------------------

  const viewerBox = h("div", { class: "brk-viewer" });
  const liveNotice = h("p", { class: "notice brk-live-notice", hidden: true });
  const resultsStatus = h("span", { class: "save-status", "aria-live": "polite", id: "brk-results-status" });
  const schedCsv = h("button", { type: "button", class: "btn" }, "Schedule (CSV)");
  const standCsv = h("button", { type: "button", class: "btn" }, "Standings (CSV)");
  resultsCard.append(
    h("h2", { id: "brk-results-title" }, "Results"),
    h("p", { class: "muted" }, "Click a race (in the bracket or the schedule) to enter its finishing order. Every change is saved to "
      + "bracket.json at once. Changing an earlier race clears later results whose cars change."),
    liveNotice,
    h("div", { class: "actions" }, h("span", { class: "label brk-inline-label" }, "Download:"), schedCsv, standCsv, resultsStatus),
    viewerBox);

  let pending = null, saving = false;
  function viewData() {
    return { title: st.title, bracket: st.bracket, teams: st.teams.map((t) => ({ id: t.id, name: t.name, members: t.members })) };
  }

  function mountViewer() {
    if (liveViewer) { liveViewer.destroy(); liveViewer = null; }
    put(viewerBox);
    if (!st.exists) return;
    const inner = h("div");
    viewerBox.append(inner);
    liveViewer = View.mount(inner, { data: viewData(), editable: true, live: false, check: true, headingLevel: 3, onChange: queueResults });
  }

  function queueResults(results) {
    pending = results;
    resultsStatus.className = "save-status dirty";
    resultsStatus.textContent = "Saving…";
    if (!saving) flushResults();
  }

  async function flushResults() {
    saving = true;
    while (pending) {
      const results = pending;
      pending = null;
      try {
        const res = await context.route.post("results", { results, mtime: st.mtime });
        st = res;   // the viewer already shows these results; only the file's time is new
        renderOverview();
        resultsStatus.className = "save-status saved";
        resultsStatus.textContent = `Results saved at ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
      } catch (e) {
        pending = null;
        resultsStatus.className = "save-status dirty";
        resultsStatus.textContent = "Results not saved";
        if (e.status === 409) context.showConflict("bracket.json");
        else context.message(`The results were not saved: ${e.message}`, "error");
      }
    }
    saving = false;
  }

  schedCsv.addEventListener("click", () => { if (liveViewer) downloadBlob(h, "bracket_schedule.csv", new Blob([liveViewer.scheduleCsv()], { type: "text/csv;charset=utf-8" })); });
  standCsv.addEventListener("click", () => { if (liveViewer) downloadBlob(h, "bracket_standings.csv", new Blob([liveViewer.standingsCsv()], { type: "text/csv;charset=utf-8" })); });

  // -------------------------------------------------------------------------
  // Start
  // -------------------------------------------------------------------------

  function renderAll({ viewer = false } = {}) {
    renderOverview();
    setupForm.hidden = !started;
    sheetCard.hidden = !st.exists;
    resultsCard.hidden = !st.exists;
    saveBtn.textContent = st.exists ? "Save bracket setup" : "Create bracket.json";
    const src = source();
    liveNotice.hidden = !(sheetSet() && !src.frozen);
    liveNotice.textContent = "The Results page reads the results sheet: results entered here are replaced by the sheet's as soon as "
      + "the page reads it. Enter results here when there is no sheet, or after freezing.";
    if (viewer || (st.exists && !liveViewer)) mountViewer();
    refreshDirty();
  }

  draft = st.exists ? setupOf(st.bracket) : null;
  if (draft) fillInputs();
  fillLink();
  renderAll({ viewer: true });
}

function useStyle(h, href) {
  if ([...document.querySelectorAll("link[rel=stylesheet]")].some((l) => l.getAttribute("href") === href)) return;
  document.head.append(h("link", { rel: "stylesheet", href }));
}

function loadScript(h, src) {
  return new Promise((resolve, reject) => {
    const s = h("script", { src });
    s.addEventListener("load", () => resolve());
    s.addEventListener("error", () => reject(new Error(`Could not load ${src}.`)));
    document.head.append(s);
  });
}

function downloadBlob(h, name, blob) {
  const url = URL.createObjectURL(blob);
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
