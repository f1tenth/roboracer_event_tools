// Dates: the race day and the offsets, with every computed date shown live as the
// values change (POST /api/dates/preview computes them from the unsaved values).

const OFFSET_PREFIX = "dates.offsets.";

export function mount(element, context) {
  const { h } = context.forms;
  const left = h("div", { class: "dates-form" });
  const tbody = h("tbody");
  const status = h("p", { class: "muted", "aria-live": "polite" });
  const preview = h("section", { class: "card dates-preview", "aria-labelledby": "dates-preview-title" },
    h("h2", { id: "dates-preview-title" }, "Computed dates"),
    h("p", { class: "muted" }, "In date order, as the timeline shows them. Rows that differ from the saved dates are marked."),
    h("table", { class: "dates-table" },
      h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Date"), h("th", { scope: "col" }, "What"), h("th", { scope: "col" }, "Offset"))),
      tbody),
    status);
  element.append(h("div", { class: "dates-layout" }, left, preview));

  let timer = null;
  let sequence = 0;
  const form = context.forms.settingsForm(left, { onChange: () => schedule() });

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(update, 120);
  }

  function labelOf(name) {
    if (name === "race") return "Race day";
    const f = context.state.schema.fields[OFFSET_PREFIX + name];
    return f ? f.label : name;
  }

  function offsetText(name, offsets) {
    if (name === "race") return "race day";
    const n = offsets[name];
    if (typeof n !== "number") return "";
    if (n === 0) return "same day";
    const days = Math.abs(n) === 1 ? "day" : "days";
    return n < 0 ? `${Math.abs(n)} ${days} before` : `${n} ${days} after`;
  }

  async function update() {
    const mine = ++sequence;
    const values = form.values();
    const offsets = {};
    for (const [key, value] of Object.entries(values)) {
      if (key.startsWith(OFFSET_PREFIX)) offsets[key.slice(OFFSET_PREFIX.length)] = value;
    }
    let dates;
    try {
      dates = (await context.api.post("/api/dates/preview", { race_day: values["dates.race_day"], offsets })).dates;
    } catch (e) {
      if (mine === sequence) status.textContent = `Could not compute the dates: ${e.message}`;
      return;
    }
    if (mine !== sequence) return;
    render(dates, offsets);
  }

  function render(dates, offsets) {
    const saved = context.state.computed_dates || {};
    const names = Object.keys(dates).sort((a, b) => (dates[a].date < dates[b].date ? -1 : dates[a].date > dates[b].date ? 1 : 0));
    tbody.replaceChildren();
    if (!names.length) {
      tbody.append(h("tr", {}, h("td", { colspan: "3" }, "Enter a valid race day to see the dates.")));
    }
    let changed = 0;
    for (const name of names) {
      const d = dates[name];
      const was = saved[name];
      const differs = !was || was.date !== d.date;
      if (differs) changed += 1;
      tbody.append(h("tr", { class: `${name === "race" ? "race" : ""}${differs ? " changed" : ""}` },
        h("td", { class: "when" }, `${weekdayOf(d.date)}, ${d.display}`,
          h("span", { class: "iso" }, d.date),
          differs && was ? h("span", { class: "was" }, `saved: ${was.display}`) : null),
        h("td", {}, labelOf(name)),
        h("td", { class: "offset" }, offsetText(name, offsets))));
    }
    const skipped = Object.keys(offsets).filter((k) => !(k in dates));
    status.textContent = [
      changed && names.length ? `${changed} date${changed === 1 ? "" : "s"} differ from the saved ones.` : "",
      skipped.length ? `Not shown (not whole numbers): ${skipped.map(labelOf).join(", ")}.` : "",
    ].filter(Boolean).join(" ");
  }

  context.onStateChange(() => update());
  update();
}

function weekdayOf(iso) {
  const d = new Date(`${iso}T12:00:00`);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-US", { weekday: "short" });
}
