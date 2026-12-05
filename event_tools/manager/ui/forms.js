// The shared form renderer: settings fields of the schema -> labelled inputs.
//
// Section scripts reach it through context.forms (see sections/README.md):
//   renderFields(element, entries, values, {onChange}) -> field set
//   settingsForm(element, {groups, onChange, saveLabel}) -> a complete form with Save
// Every field type of the schema has one renderer here: text, markdown, url, email,
// path, date, domain, choice, int, float, bool, list and map. A stored value of the
// wrong type (the text "true" in a check box, a number in a text field, a list entry
// that is not an object) is shown as a problem on its field and kept exactly as it is
// until the organizer changes that field.

let counter = 0;
const uid = (prefix = "f") => `${prefix}-${++counter}`;

/** h("div", {class: "x", onclick: fn}, child, "text") -> element. */
export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, String(v));
  }
  for (const c of children.flat(Infinity)) {
    if (c === undefined || c === null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

/** Schema help text -> nodes; `backticks` become <code>. */
export function richText(text) {
  return String(text || "").split("`").map((part, i) => {
    if (i % 2 === 0) return part;
    return h("code", {}, part.length <= 24 ? part.replace(/ /g, "\u00a0") : part);
  });
}

/** The value at a dotted key of a nested object. */
export function getPath(obj, key) {
  return key.split(".").reduce((o, k) => (o && typeof o === "object" ? o[k] : undefined), obj);
}

const clone = (v) => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const IMAGE_EXT = /\.(png|jpe?g|gif|webp|avif|svg|ico)$/i;
const SERVED = /^(images|maps)\//;

function notify(el) {
  el.dispatchEvent(new Event("input", { bubbles: true }));
}

function defaultText(spec) {
  const d = spec.default;
  if (d === "" || d === null || d === undefined) return "";
  if (Array.isArray(d)) return d.length ? JSON.stringify(d) : "";
  if (typeof d === "object") return Object.keys(d).length ? JSON.stringify(d) : "";
  if (typeof d === "boolean") return d ? "on" : "off";
  return String(d);
}

export function weekday(iso) {
  const d = new Date(`${iso}T12:00:00`);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-US", { weekday: "long" });
}

function dirname(path) {
  const i = String(path || "").lastIndexOf("/");
  return i > 0 ? path.slice(0, i) : "";
}

const isObject = (v) => !!v && typeof v === "object" && !Array.isArray(v);

/** Whether a stored value has the type the schema gives its field. */
export function typeOk(spec, v) {
  switch (spec.type) {
    case "bool": return typeof v === "boolean";
    case "int": return typeof v === "number" && Number.isInteger(v);
    case "float": return typeof v === "number" && Number.isFinite(v);
    case "list": return Array.isArray(v);
    case "map": return isObject(v) && Object.values(v).every((x) => typeof x === "string");
    default: return typeof v === "string";
  }
}

const TYPE_WORDS = {
  bool: "true or false", int: "a whole number", float: "a number", list: "a list",
  map: "an object of texts",
};

function describe(v) {
  const kind = v === null ? "null" : Array.isArray(v) ? "a list" : typeof v === "object" ? "an object"
    : typeof v === "string" ? "text" : typeof v === "boolean" ? "true/false" : `a ${typeof v}`;
  let shown = JSON.stringify(v);
  if (shown === undefined) shown = String(v);
  if (shown.length > 60) shown = `${shown.slice(0, 57)}…`;
  return `${shown} (${kind})`;
}

/** What a field of this type shows for a value it cannot show. */
function displayFor(spec, v) {
  switch (spec.type) {
    case "bool": return v === "true" || v === 1;
    case "int": case "float": return "";
    case "list": return [];
    case "map": return isObject(v) ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, typeof x === "string" ? x : JSON.stringify(x)])) : {};
    default: return v === null || v === undefined ? "" : typeof v === "object" ? JSON.stringify(v) : String(v);
  }
}

// A field whose stored value has the wrong type: it shows the value as a problem and
// gives the stored value back, unchanged, until the organizer changes the field.
function guardType(ctl, spec, raw) {
  let touched = false;
  const note = `The stored value ${describe(raw)} is not ${TYPE_WORDS[spec.type] || "text"}. `
    + "It is kept as it is until you change this field.";
  const mark = () => {
    if (touched) return;
    touched = true;
    innerClear.call(ctl);
  };
  ctl.el.addEventListener("input", mark);
  ctl.el.addEventListener("change", mark);
  const innerGet = ctl.get;
  const innerSet = ctl.set;
  const innerClear = ctl.clearProblems;
  ctl.get = () => (touched ? innerGet() : clone(raw));
  ctl.set = (v, initial = false) => {
    if (same(v, raw)) {
      innerSet(displayFor(spec, raw), initial);
      touched = false;
      ctl.clearProblems();
    } else {
      touched = true;
      innerSet(v, initial);
    }
  };
  ctl.clearProblems = function clearProblems() {
    innerClear.call(ctl);
    if (!touched) ctl.showProblem("", "error", note);
  };
  ctl.keepsStoredValue = () => !touched;
  ctl.showProblem("", "error", note);
  return ctl;
}

// ---------------------------------------------------------------------------
// One field: the shared frame (label, help, default, date hint, messages)
// ---------------------------------------------------------------------------

function frame(env, spec, path, input, { wide = false, bool = false, extra = null } = {}) {
  const id = input.id;
  const label = h("label", { for: id, class: "label" }, spec.label);
  const help = h("p", { class: "help", id: `${id}-help` }, richText(spec.help));
  const dflt = defaultText(spec);
  if (dflt) help.append(spec.help ? " " : "", h("span", { class: "default" }, "Default: ", h("code", {}, dflt)));
  if (spec.type === "markdown") {
    const names = Object.keys(env.schema.placeholders || {});
    help.append(h("span", { class: "placeholders" }, "Markdown. Placeholders: ",
      names.map((n, i) => [i ? ", " : "", h("code", {}, `{{ ${n} }}`)])));
  }
  const dateHint = spec.date ? h("p", { class: "date-hint", id: `${id}-date` }) : null;
  const msg = h("div", { class: "msg", id: `${id}-msg`, hidden: true });
  const described = [msg.id, dateHint && dateHint.id, help.textContent ? help.id : null].filter(Boolean);
  input.setAttribute("aria-describedby", described.join(" "));
  const el = h("div", { class: `field type-${spec.type}${wide ? " wide" : ""}`, dataset: { key: path } });
  if (bool) el.append(h("div", { class: "check" }, input, label));
  else el.append(label, extra || input);
  el.append(msg);
  if (dateHint) el.append(dateHint);
  if (help.textContent) el.append(help);

  const problems = [];
  return {
    el, input, spec, path,
    focus() { input.focus(); },
    showProblem(sub, level, message) {
      problems.push({ level, message });
      msg.replaceChildren(...problems.map((p) => h("p", { class: p.level }, p.message)));
      msg.hidden = false;
      if (problems.some((p) => p.level === "error")) input.setAttribute("aria-invalid", "true");
    },
    clearProblems() {
      problems.length = 0;
      msg.replaceChildren();
      msg.hidden = true;
      input.removeAttribute("aria-invalid");
    },
    hasError() { return problems.some((p) => p.level === "error"); },
    setDates(computed) {
      if (!dateHint) return;
      const d = computed && computed[spec.date];
      dateHint.replaceChildren(d
        ? h("span", {}, "Computed date: ", h("strong", {}, d.display), ` (${weekday(d.date)}, ${d.date})`)
        : "Computed date: none yet (set a valid race day in Dates)");
    },
    rekey(p) {
      this.path = p;
      el.dataset.key = p;
      input.name = p;
    },
  };
}

// ---------------------------------------------------------------------------
// Field types
// ---------------------------------------------------------------------------

function readValue(spec, input) {
  const raw = input.value;
  if (spec.type === "int") return /^\s*-?\d+\s*$/.test(raw) ? parseInt(raw, 10) : raw;
  if (spec.type === "float") {
    const n = Number(raw);
    return raw.trim() !== "" && Number.isFinite(n) ? n : raw;
  }
  return raw;
}

function textRows(text) {
  const lines = String(text || "").split("\n");
  const rows = lines.reduce((n, line) => n + Math.max(1, Math.ceil(line.length / 90)), 0);
  return Math.min(18, Math.max(4, rows + 1));
}

function simpleField(env, spec, value, path) {
  const id = uid();
  const t = spec.type;
  let input;
  if (t === "markdown") {
    input = h("textarea", { id, name: path, class: "mono", spellcheck: "true" });
  } else if (t === "choice") {
    input = h("select", { id, name: path });
    const options = [...spec.choices];
    if (typeof value === "string" && !options.includes(value)) options.push(value);
    for (const c of options) {
      input.append(h("option", { value: c }, spec.choices.includes(c) ? c : `${c} (not allowed)`));
    }
  } else {
    const type = { url: "url", email: "email", int: "number", float: "number", date: "date" }[t] || "text";
    input = h("input", { id, name: path, type });
    if (t === "int") { input.step = "1"; input.inputMode = "numeric"; }
    if (t === "float") input.step = "any";
    if (["url", "email", "domain", "path"].includes(t)) {
      input.spellcheck = false;
      input.setAttribute("autocapitalize", "off");
      input.autocomplete = "off";
      if (t === "domain" || t === "path") input.classList.add("mono");
    }
    if (t === "date" && value && !/^\d{4}-\d{2}-\d{2}$/.test(value)) input.type = "text";
  }
  const ctl = frame(env, spec, path, input, { wide: t === "markdown" });
  ctl.get = () => readValue(spec, input);
  ctl.set = (v, initial = false) => {
    const s = v === undefined || v === null ? "" : String(v);
    if (input.tagName === "SELECT") {
      for (const o of input.options) {
        if (initial) o.defaultSelected = o.value === s;
      }
    } else if (initial) {
      input.defaultValue = s;
    }
    input.value = s;
    if (t === "markdown") input.rows = textRows(s);
  };
  ctl.set(value, true);
  return ctl;
}

function boolField(env, spec, value, path) {
  const input = h("input", { type: "checkbox", id: uid(), name: path });
  const ctl = frame(env, spec, path, input, { bool: true, wide: true });
  ctl.get = () => input.checked;
  ctl.set = (v, initial = false) => {
    if (initial) input.defaultChecked = v === true;
    input.checked = v === true;
  };
  ctl.set(value, true);
  return ctl;
}

function safeFileName(name) {
  let s = String(name).replace(/[\\/:*?"<>|\x00-\x1f]/g, "_").replace(/^[.\s-]+/, "").replace(/[.\s]+$/, "");
  return s || "file";
}

function pathField(env, spec, value, path) {
  const id = uid();
  const input = h("input", { type: "text", id, name: path, class: "mono", spellcheck: "false", autocomplete: "off" });
  input.setAttribute("autocapitalize", "off");
  const folder = () => (spec.folder || dirname(input.value) || "images").replace(/\/+$/, "");
  const top = () => folder().split("/")[0];
  const exts = () => (env.uploads.folders[top()] || []);

  const img = h("img", { alt: "", hidden: true });
  const note = h("span", { class: "thumb-note" });
  const thumb = h("div", { class: "thumb", "aria-hidden": "true" }, img, note);
  const select = h("select", { "aria-label": `Choose a file for ${spec.label}` });
  const uploadBtn = h("button", { type: "button", class: "btn small" }, "Upload…");
  const fileInput = h("input", { type: "file", hidden: true, tabindex: "-1" });
  let bust = "";

  img.addEventListener("load", () => { thumb.classList.remove("missing"); note.textContent = ""; img.hidden = false; });
  img.addEventListener("error", () => { img.hidden = true; thumb.classList.add("missing"); note.textContent = "not found"; });

  function refreshThumb() {
    const v = input.value.trim();
    thumb.classList.remove("missing");
    if (v && IMAGE_EXT.test(v) && SERVED.test(v)) {
      note.textContent = "";
      img.src = env.contentUrl(v) + bust;
    } else {
      img.hidden = true;
      img.removeAttribute("src");
      note.textContent = v ? "no preview" : "none";
    }
  }

  async function fillOptions() {
    const dir = folder();
    select.replaceChildren(h("option", { value: "" }, `Choose from ${dir}/…`));
    const listing = await env.listFolder(dir);
    const names = (listing.files || []).filter((f) => f.type === "file" && IMAGE_EXT.test(f.name));
    if (!names.length) select.append(h("option", { value: "", disabled: true }, listing.exists === false ? `(${dir}/ does not exist yet)` : "(no images here yet)"));
    for (const f of names) select.append(h("option", { value: f.path }, f.name));
    syncSelect();
  }

  function syncSelect() {
    const v = input.value.trim();
    select.value = [...select.options].some((o) => o.value === v) ? v : "";
  }

  function setValue(v) {
    input.value = v;
    refreshThumb();
    syncSelect();
    notify(input);
  }

  select.addEventListener("change", () => {
    if (select.value) setValue(select.value);
  });
  input.addEventListener("input", () => { refreshThumb(); syncSelect(); });
  input.addEventListener("change", () => { if (spec.folder === undefined && dirname(input.value)) fillOptions(); });
  uploadBtn.addEventListener("click", () => {
    fileInput.accept = exts().join(",");
    fileInput.click();
  });
  fileInput.addEventListener("change", async () => {
    const file = fileInput.files[0];
    fileInput.value = "";
    if (!file) return;
    const name = safeFileName(file.name);
    const ext = (name.match(/\.[^.]+$/) || [""])[0].toLowerCase();
    const allowed = exts();
    if (!allowed.includes(ext)) {
      env.message(`${top()}/ takes only ${allowed.join(", ")} files, not ${ext || "this one"}.`, "error");
      return;
    }
    if (file.size > env.uploads.max_bytes) {
      env.message(`${file.name} is too large (the limit is ${Math.round(env.uploads.max_bytes / 1048576)} MB).`, "error");
      return;
    }
    const target = `${folder()}/${name}`;
    uploadBtn.disabled = true;
    try {
      let res;
      try {
        res = await env.api.upload(target, file);
      } catch (e) {
        if (e.status !== 409) throw e;
        if (!window.confirm(`${target} already exists. Replace it with the file you chose?`)) return;
        res = await env.api.upload(target, file, { overwrite: true });
      }
      env.invalidateFolder(folder());
      bust = `?v=${Date.now()}`;
      await fillOptions();
      setValue(res.path);
      env.message(`Uploaded ${res.path}.`, "success");
    } catch (e) {
      env.message(`Upload failed: ${e.message}`, "error");
    } finally {
      uploadBtn.disabled = false;
    }
  });

  const extra = h("div", { class: "path-row" }, thumb,
    h("div", { class: "path-main" }, input, h("div", { class: "path-actions" }, select, uploadBtn, fileInput)));
  const ctl = frame(env, spec, path, input, { wide: true, extra });
  ctl.get = () => input.value;
  ctl.set = (v, initial = false) => {
    const s = v === undefined || v === null ? "" : String(v);
    if (initial) input.defaultValue = s;
    input.value = s;
    refreshThumb();
    syncSelect();
  };
  ctl.set(value, true);
  fillOptions();
  return ctl;
}

function mapField(env, spec, value, path) {
  const id = uid();
  const rowsEl = h("div", { class: "map-rows" });
  const addBtn = h("button", { type: "button", class: "btn small", id }, "Add entry");
  const rows = [];

  function addRow(k = "", v = "", focus = false) {
    const n = rows.length + 1;
    const keyIn = h("input", { type: "text", class: "mono", "aria-label": `${spec.label}: key ${n}`, value: k });
    const valIn = h("input", { type: "text", "aria-label": `${spec.label}: value ${n}`, value: v });
    const remove = h("button", { type: "button", class: "btn small danger", "aria-label": `Remove entry ${n}` }, "Remove");
    const row = { el: h("div", { class: "map-row" }, keyIn, valIn, remove), keyIn, valIn };
    remove.addEventListener("click", () => {
      rows.splice(rows.indexOf(row), 1);
      row.el.remove();
      notify(rowsEl);
      addBtn.focus();
    });
    rows.push(row);
    rowsEl.append(row.el);
    if (focus) keyIn.focus();
  }

  addBtn.addEventListener("click", () => { addRow("", "", true); notify(rowsEl); });
  const extra = h("div", {}, h("div", { class: "map-row head", "aria-hidden": "true" }, h("span", {}, "Key"), h("span", {}, "Value"), h("span")), rowsEl, addBtn);
  const ctl = frame(env, spec, path, addBtn, { wide: true, extra });
  ctl.el.querySelector("label").removeAttribute("for");
  ctl.get = () => {
    const out = {};
    for (const r of rows) {
      const k = r.keyIn.value.trim();
      if (k) out[k] = r.valIn.value;
    }
    return out;
  };
  ctl.set = (v) => {
    rows.length = 0;
    rowsEl.replaceChildren();
    for (const [k, val] of Object.entries(v && typeof v === "object" ? v : {})) addRow(k, typeof val === "string" ? val : JSON.stringify(val));
  };
  ctl.focus = () => (rows[0] ? rows[0].keyIn.focus() : addBtn.focus());
  ctl.set(value);
  return ctl;
}

function listField(env, spec, value, path) {
  const itemLabel = spec.item_label || "item";
  const titleId = uid("list");
  const count = h("span", { class: "count" });
  const toggleAll = h("button", { type: "button", class: "btn link small" }, "Expand all");
  const ol = h("ol", { class: "list-items", "aria-labelledby": titleId });
  const addBtn = h("button", { type: "button", class: "btn add" }, `Add ${itemLabel}`);
  const items = [];
  const help = spec.help ? h("p", { class: "help" }, richText(spec.help)) : null;
  const msg = h("div", { class: "msg", hidden: true });
  const el = h("div", { class: "field type-list wide", dataset: { key: path } },
    h("div", { class: "list-head" }, h("span", { class: "label", id: titleId }, spec.label), count, h("span", { class: "spacer" }), toggleAll),
    help, msg, ol, addBtn);
  const titleFields = spec.item.filter((s) => ["text", "date", "choice"].includes(s.type));
  const pathSpec = spec.item.find((s) => s.type === "path");
  const listProblems = [];

  function itemValue(item) {
    if (item.raw) return clone(item.data);
    const out = clone(item.data) || {};
    for (const [k, c] of item.ctls) out[k] = c.get();
    return out;
  }

  function updateHead(item) {
    const v = itemValue(item);
    const n = items.indexOf(item) + 1;
    const parts = item.raw ? [] : titleFields.map((s) => v[s.key]).filter((x) => typeof x === "string" && x.trim());
    const title = item.raw ? `${cap(itemLabel)} ${n}: not an entry` : parts[0] || `${cap(itemLabel)} ${n}`;
    item.titleEl.textContent = title;
    item.subEl.textContent = item.raw ? `stored as ${describe(v)}` : parts.slice(1, 2).join("");
    item.up.setAttribute("aria-label", `Move ${title} up`);
    item.down.setAttribute("aria-label", `Move ${title} down`);
    item.remove.setAttribute("aria-label", `Remove ${title}`);
    if (item.thumb) {
      const p = typeof v[pathSpec.key] === "string" ? v[pathSpec.key].trim() : "";
      if (p && IMAGE_EXT.test(p) && SERVED.test(p)) {
        if (item.thumb.dataset.src !== p) { item.thumb.dataset.src = p; item.thumb.src = env.contentUrl(p); }
        item.thumb.hidden = false;
      } else {
        item.thumb.hidden = true;
      }
    }
  }

  function setExpanded(item, open) {
    item.body.hidden = !open;
    item.toggle.setAttribute("aria-expanded", String(open));
    syncToggleAll();
  }

  function syncToggleAll() {
    const anyClosed = items.some((it) => it.body.hidden);
    toggleAll.textContent = anyClosed ? "Expand all" : "Collapse all";
    toggleAll.hidden = items.length === 0;
  }

  function reindex() {
    items.forEach((it, i) => {
      for (const [k, c] of it.ctls) c.rekey(`${path}[${i}].${k}`);
      it.up.disabled = i === 0;
      it.down.disabled = i === items.length - 1;
      updateHead(it);
    });
    count.textContent = `${items.length} ${items.length === 1 ? itemLabel : `${itemLabel}s`}`;
    syncToggleAll();
  }

  function makeItem(data, open) {
    const raw = !isObject(data);
    const item = { data: raw ? clone(data) : clone(data) || {}, ctls: new Map(), raw };
    const bodyId = uid("item");
    item.titleEl = h("span", { class: "item-title" });
    item.subEl = h("span", { class: "item-sub" });
    item.thumb = pathSpec ? h("img", { class: "item-thumb", alt: "", hidden: true }) : null;
    if (item.thumb) item.thumb.addEventListener("error", () => { item.thumb.hidden = true; });
    item.toggle = h("button", { type: "button", class: "item-toggle", "aria-expanded": "false", "aria-controls": bodyId },
      h("span", { class: "chev", "aria-hidden": "true" }), item.thumb, h("span", { class: "item-text" }, item.titleEl, item.subEl));
    item.up = h("button", { type: "button", class: "btn icon" }, "↑");
    item.down = h("button", { type: "button", class: "btn icon" }, "↓");
    item.remove = h("button", { type: "button", class: "btn small danger" }, "Remove");
    item.body = h("div", { class: "item-body fields", id: bodyId, hidden: true });
    if (raw) {
      item.body.append(h("div", { class: "msg wide" }, h("p", { class: "error" },
        `This entry is ${describe(data)}, not an object with fields. It is kept as it is; `
        + "remove it, or fix it in event.json.")));
    }
    for (const s of raw ? [] : spec.item) {
      const sub = { ...s };
      if (s.type === "path" && spec.folder) sub.folder = spec.folder;
      const c = makeField(env, sub, clone(item.data[s.key]), `${path}[0].${s.key}`);
      item.ctls.set(s.key, c);
      item.body.append(c.el);
    }
    item.li = h("li", { class: "list-item" },
      h("div", { class: "item-head" }, item.toggle, h("div", { class: "item-tools" }, item.up, item.down, item.remove)),
      item.body);
    item.toggle.addEventListener("click", () => setExpanded(item, item.body.hidden));
    item.up.addEventListener("click", () => move(item, -1, item.up));
    item.down.addEventListener("click", () => move(item, 1, item.down));
    item.remove.addEventListener("click", () => removeItem(item));
    item.body.addEventListener("input", () => updateHead(item));
    setExpanded(item, open);
    return item;
  }

  function move(item, delta, button) {
    const i = items.indexOf(item);
    const j = i + delta;
    if (j < 0 || j >= items.length) return;
    items.splice(i, 1);
    items.splice(j, 0, item);
    if (delta < 0) ol.insertBefore(item.li, items[j + 1].li);
    else ol.insertBefore(item.li, items[j - 1].li.nextSibling);
    reindex();
    (button.disabled ? (delta < 0 ? item.down : item.up) : button).focus();
    notify(el);
  }

  function removeItem(item) {
    const i = items.indexOf(item);
    items.splice(i, 1);
    item.li.remove();
    reindex();
    const next = items[i] || items[i - 1];
    (next ? next.toggle : addBtn).focus();
    env.message(`Removed ${item.titleEl.textContent}. Save to keep the change, or Discard changes to undo it.`, "info");
    notify(el);
  }

  addBtn.addEventListener("click", () => {
    const data = Object.fromEntries(spec.item.map((s) => [s.key, clone(s.default)]));
    const item = makeItem(data, true);
    items.push(item);
    ol.append(item.li);
    reindex();
    const first = item.ctls.values().next().value;
    if (first) first.focus();
    notify(el);
  });
  toggleAll.addEventListener("click", () => {
    const open = items.some((it) => it.body.hidden);
    for (const it of items) setExpanded(it, open);
  });

  const ctl = {
    el, spec, path,
    get: () => items.map(itemValue),
    set(v) {
      items.length = 0;
      ol.replaceChildren();
      for (const data of Array.isArray(v) ? v : []) {
        const item = makeItem(data, !isObject(data));
        items.push(item);
        ol.append(item.li);
      }
      reindex();
    },
    focus() {
      const bad = items.find((it) => [...it.ctls.values()].some((c) => c.hasError && c.hasError()));
      if (bad) {
        setExpanded(bad, true);
        [...bad.ctls.values()].find((c) => c.hasError && c.hasError()).focus();
      } else if (items[0]) items[0].toggle.focus();
      else addBtn.focus();
    },
    showProblem(sub, level, message) {
      const m = /^\[(\d+)\](?:\.([^.[]+))?(.*)$/.exec(sub || "");
      const item = m ? items[Number(m[1])] : null;
      const field = item && m[2] ? item.ctls.get(m[2]) : null;
      if (field) {
        field.showProblem(m[3] || "", level, message);
        if (level === "error") item.li.classList.add("has-problem");
        setExpanded(item, true);
        return;
      }
      const where = item ? `${cap(itemLabel)} ${Number(m[1]) + 1}${m[2] ? ` (${m[2]})` : ""}: ` : "";
      listProblems.push({ level, message: where + message });
      msg.replaceChildren(...listProblems.map((p) => h("p", { class: p.level }, p.message)));
      msg.hidden = false;
      if (item) setExpanded(item, true);
    },
    clearProblems() {
      listProblems.length = 0;
      msg.replaceChildren();
      msg.hidden = true;
      for (const it of items) {
        it.li.classList.remove("has-problem");
        for (const c of it.ctls.values()) c.clearProblems();
      }
    },
    hasError() {
      return listProblems.some((p) => p.level === "error")
        || items.some((it) => [...it.ctls.values()].some((c) => c.hasError()));
    },
    setDates() {},
    rekey() {},
  };
  ctl.set(value);
  return ctl;
}

/** The control for one field. spec: a schema field plus entry options. */
export function makeField(env, spec, value, path) {
  const wrong = value !== undefined && !typeOk(spec, value);
  const shown = wrong ? displayFor(spec, value) : value;
  let ctl;
  switch (spec.type) {
    case "bool": ctl = boolField(env, spec, shown, path); break;
    case "path": ctl = pathField(env, spec, shown, path); break;
    case "list": ctl = listField(env, spec, shown, path); break;
    case "map": ctl = mapField(env, spec, shown, path); break;
    default: ctl = simpleField(env, spec, shown, path);
  }
  return wrong ? guardType(ctl, spec, value) : ctl;
}

// ---------------------------------------------------------------------------
// Field sets and the settings form
// ---------------------------------------------------------------------------

/**
 * Render settings fields into container.
 * entries: settings keys, or {key, label?, help?, folder?, date?, item_label?}.
 * values: settings key -> value. Returns a field set (see sections/README.md).
 */
export function renderFields(env, container, entries, values, { onChange } = {}) {
  const ctls = [];
  for (const raw of entries) {
    const entry = typeof raw === "string" ? { key: raw } : raw;
    const base = env.schema.fields[entry.key];
    if (!base) {
      container.append(h("p", { class: "msg error" }, `Unknown setting ${entry.key}`));
      continue;
    }
    const spec = { ...base, ...entry, label: entry.label ?? base.label, help: entry.help ?? base.help };
    const ctl = makeField(env, spec, clone(values ? values[entry.key] : undefined), entry.key);
    ctl.key = entry.key;
    ctls.push(ctl);
    container.append(ctl.el);
  }
  const snapshot = () => Object.fromEntries(ctls.map((c) => [c.key, c.get()]));
  let initial = snapshot();
  const changed = () => {
    const now = snapshot();
    return Object.fromEntries(Object.entries(now).filter(([k, v]) => !same(v, initial[k])));
  };
  if (onChange) container.addEventListener("input", () => onChange(snapshot()));
  if (onChange) container.addEventListener("change", () => onChange(snapshot()));

  return {
    controls: ctls,
    values: snapshot,
    /** Only the values that differ from the ones loaded (or last marked clean). */
    changedValues: changed,
    setValues(v) {
      for (const c of ctls) if (v && c.key in v) c.set(clone(v[c.key]));
    },
    isDirty() { return !same(snapshot(), initial); },
    markClean() { initial = snapshot(); },
    reset() {
      for (const c of ctls) c.set(clone(initial[c.key]));
      this.clearProblems();
    },
    /** Show problems [{key, level, message}] next to their fields; returns those that fit none. */
    showProblems(problems) {
      const left = [];
      for (const p of problems || []) {
        const key = p.key || "";
        let best = null;
        for (const c of ctls) {
          if (key === c.key || key.startsWith(`${c.key}.`) || key.startsWith(`${c.key}[`)) {
            if (!best || c.key.length > best.key.length) best = c;
          }
        }
        if (best) best.showProblem(key.slice(best.key.length), p.level, p.message);
        else left.push(p);
      }
      return left;
    },
    clearProblems() { for (const c of ctls) c.clearProblems(); },
    firstProblem() { return ctls.find((c) => c.hasError()) || null; },
    setDates(computed) { for (const c of ctls) c.setDates(computed); },
  };
}

function problemLabel(env, key) {
  const base = key.replace(/\[\d+\].*$/, "");
  const f = env.schema.fields[base];
  const m = /\[(\d+)\]\.?([^.[]*)/.exec(key);
  let text = f ? f.label : key;
  if (m) {
    const item = f && f.item.find((i) => i.key === m[2]);
    text += ` ${Number(m[1]) + 1}${item ? `: ${item.label}` : ""}`;
  }
  return text;
}

/**
 * A complete form for settings of event.json: groups of fields, Save and Discard,
 * unsaved-changes tracking, 409 and 422 handling. groups default to the section's FORM.
 */
export function settingsForm(env, ctx, element, { groups, onChange, saveLabel } = {}) {
  groups = groups || ctx.section.form || [];
  const settings = ctx.state.settings;
  const form = h("form", { class: "settings-form", novalidate: true });
  const summary = h("div", { class: "form-summary", role: "alert", tabindex: "-1", hidden: true });
  form.append(summary);
  const sets = [];
  for (const g of groups) {
    const fs = h("fieldset", { class: "group" }, h("legend", {}, g.title));
    if (g.help) fs.append(h("p", { class: "group-help" }, richText(g.help)));
    const grid = h("div", { class: "fields" });
    fs.append(grid);
    const keys = g.fields.map((e) => (typeof e === "string" ? e : e.key));
    const set = renderFields(env, grid, g.fields, Object.fromEntries(keys.map((k) => [k, getPath(settings, k)])));
    if (set.controls.length === 1 && set.controls[0].spec.label === g.title) set.controls[0].el.classList.add("label-as-legend");
    sets.push(set);
    form.append(fs);
  }
  const saveBtn = h("button", { type: "submit", class: "btn primary" }, saveLabel || `Save ${ctx.section.title}`);
  const discardBtn = h("button", { type: "button", class: "btn", disabled: true }, "Discard changes");
  const status = h("span", { class: "save-status", "aria-live": "polite" });
  form.append(h("div", { class: "form-actions" }, saveBtn, discardBtn, status));
  element.append(form);

  const values = () => Object.assign({}, ...sets.map((s) => s.values()));
  const changedValues = () => Object.assign({}, ...sets.map((s) => s.changedValues()));
  const isDirty = () => sets.some((s) => s.isDirty());
  let savedAt = "";

  function refresh() {
    const dirty = isDirty();
    ctx.setDirty(dirty);
    discardBtn.disabled = !dirty;
    status.className = `save-status${dirty ? " dirty" : savedAt ? " saved" : ""}`;
    status.textContent = dirty ? "Unsaved changes" : savedAt ? `Saved at ${savedAt}` : "";
  }

  function clearProblems() {
    summary.hidden = true;
    summary.replaceChildren();
    for (const s of sets) s.clearProblems();
  }

  function showProblems(problems, { blocking = false } = {}) {
    let left = problems || [];
    for (const s of sets) left = s.showProblems(left);
    if (!blocking) return;
    const errors = (problems || []).filter((p) => p.level === "error");
    const list = h("ul");
    for (const p of errors) {
      const target = () => {
        const c = sets.map((s) => s.firstProblem()).find(Boolean);
        const el = form.querySelector(`[data-key="${CSS.escape(p.key)}"] input, [data-key="${CSS.escape(p.key)}"] textarea, [data-key="${CSS.escape(p.key)}"] select`);
        if (el) el.focus(); else if (c) c.focus();
      };
      list.append(h("li", {}, h("button", { type: "button", class: "linkish", onclick: target }, problemLabel(env, p.key)), `: ${p.message}`));
    }
    summary.replaceChildren(
      h("strong", {}, `Not saved: ${errors.length} problem${errors.length === 1 ? "" : "s"}.`),
      " Fix the marked field", errors.length === 1 ? "" : "s", " and save again.", list);
    summary.hidden = false;
  }

  async function save() {
    clearProblems();
    saveBtn.disabled = true;
    status.className = "save-status";
    status.textContent = "Saving…";
    const changes = changedValues();
    if (!Object.keys(changes).length) {
      saveBtn.disabled = false;
      status.className = "save-status";
      status.textContent = "Nothing to save";
      return { ok: true, warnings: [] };
    }
    // Only changed settings are sent: a stored value the form cannot show stays as it is.
    const result = await ctx.saveSettings(changes);
    saveBtn.disabled = false;
    if (result.ok) {
      for (const s of sets) s.markClean();
      savedAt = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      showProblems(result.warnings || []);
    } else if (result.problems) {
      showProblems(result.problems, { blocking: true });
      const bad = sets.map((s) => s.firstProblem()).find(Boolean);
      if (bad) bad.focus(); else summary.focus();
    }
    refresh();
    if (!result.ok && !result.problems) {
      status.className = "save-status dirty";
      status.textContent = result.conflict ? "Not saved: the file changed on disk" : "Not saved";
    }
    return result;
  }

  form.addEventListener("submit", (ev) => { ev.preventDefault(); save(); });
  form.addEventListener("input", () => { refresh(); if (onChange) onChange(values()); });
  form.addEventListener("change", () => refresh());
  discardBtn.addEventListener("click", () => {
    for (const s of sets) s.reset();
    clearProblems();
    showProblems(loadProblems());
    refresh();
    if (onChange) onChange(values());
  });

  const keys = Object.keys(values());
  const loadProblems = () => (ctx.state.problems || []).filter((p) => p.file === "event.json"
    && keys.some((k) => p.key === k || p.key.startsWith(`${k}.`) || p.key.startsWith(`${k}[`)));
  showProblems(loadProblems());
  const setDates = () => sets.forEach((s) => s.setDates(ctx.state.computed_dates));
  setDates();
  ctx.onStateChange(setDates);

  return {
    element: form,
    values,
    changedValues,
    isDirty,
    save,
    reset: () => discardBtn.click(),
    showProblems,
    clearProblems,
  };
}
