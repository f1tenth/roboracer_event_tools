// Site: build the site into docs/, preview the result, and list what `check` finds.
//
// The built site is event content: it is shown only from the content origin (another
// port, without the token), in a frame sandboxed without allow-same-origin.

// Scripts of the built site may run (the bracket, the live results) and open links, but
// in an opaque origin: never with the manager's origin or storage.
const SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-forms";

export function mount(element, context) {
  const { h } = context.forms;

  // Build
  const buildBtn = h("button", { type: "button", class: "btn primary" }, "Build the site");
  const result = h("div", { class: "build-result", "aria-live": "polite" });
  element.append(h("section", { class: "card", "aria-labelledby": "site-build-title" },
    h("h2", { id: "site-build-title" }, "Build"),
    h("p", { class: "muted" }, "Writes the complete site into ", h("code", {}, "docs/"),
      " inside the event folder. Nothing is published; commit and push the event repository to publish."),
    h("div", { class: "actions" }, buildBtn),
    result));

  // Preview
  const frame = h("iframe", { class: "site-frame", title: "Preview of the built site", sandbox: SANDBOX,
    referrerpolicy: "no-referrer" });
  const openLink = h("a", { class: "btn", href: context.contentUrl("docs/index.html"), target: "_blank",
    rel: "noopener noreferrer" }, "Open in a new tab");
  const reloadBtn = h("button", { type: "button", class: "btn" }, "Reload preview");
  const empty = h("p", { class: "muted" }, "The site has not been built yet.");
  element.append(h("section", { class: "card", "aria-labelledby": "site-preview-title" },
    h("h2", { id: "site-preview-title" }, "Preview"),
    h("div", { class: "actions" }, openLink, reloadBtn),
    empty, frame));

  // Check
  const checkBtn = h("button", { type: "button", class: "btn" }, "Check again");
  const problems = h("div", { "aria-live": "polite" });
  element.append(h("section", { class: "card", "aria-labelledby": "site-check-title" },
    h("h2", { id: "site-check-title" }, "Check"),
    h("p", { class: "muted" }, "What ", h("code", {}, "event-tools check"), " finds in the event folder. Errors stop nothing here, but fix them before publishing."),
    h("div", { class: "actions" }, checkBtn),
    problems));

  function showPreview(built) {
    empty.hidden = built;
    frame.hidden = !built;
    openLink.hidden = !built;
    reloadBtn.hidden = !built;
    if (built) frame.src = `${context.contentUrl("docs/index.html")}?t=${Date.now()}`;
  }

  function renderProblems(list) {
    if (!list.length) {
      problems.replaceChildren(h("p", { class: "report-line ok" }, "No problems found."));
      return;
    }
    const errors = list.filter((p) => p.level === "error").length;
    problems.replaceChildren(
      h("p", { class: `report-line ${errors ? "fail" : ""}` }, `${errors} error${errors === 1 ? "" : "s"}, ${list.length - errors} warning${list.length - errors === 1 ? "" : "s"}.`),
      h("ul", { class: "problem-list" }, list.map((p) => h("li", { class: p.level },
        h("span", { class: "level" }, p.level), h("code", {}, p.where), ` ${p.message}`))));
  }

  function renderReport(report) {
    const pages = report.pages || [];
    const warnings = report.warnings || [];
    result.replaceChildren(...[
      h("p", { class: "report-line ok" },
        `Built ${pages.length} page${pages.length === 1 ? "" : "s"} into ${report.out_dir || "docs"}/: `
        + `${report.written} written, ${report.removed} removed, ${report.unchanged} unchanged.`),
      warnings.length ? h("ul", { class: "problem-list" }, warnings.map((w) => h("li", { class: "warning" }, h("span", { class: "level" }, "warning"), w))) : null,
      pages.length ? h("details", {}, h("summary", {}, `Pages (${pages.length})`),
        h("ul", {}, pages.map((p) => h("li", {}, h("a", { href: context.contentUrl(`docs/${p}`), target: "_blank",
          rel: "noopener noreferrer" }, p))))) : null,
    ].filter(Boolean));
  }

  buildBtn.addEventListener("click", async () => {
    buildBtn.disabled = true;
    result.replaceChildren(h("p", { class: "muted" }, "Building…"));
    try {
      const res = await context.api.post("/api/build");
      renderReport(res.report);
      showPreview(true);
      context.message("Built the site.", "success");
    } catch (e) {
      result.replaceChildren(...[h("p", { class: "report-line fail" }, e.message),
        e.data && e.data.detail ? h("details", {}, h("summary", {}, "Details"), h("pre", { class: "detail" }, e.data.detail)) : null,
      ].filter(Boolean));
      context.message("The build failed.", "error");
    } finally {
      buildBtn.disabled = false;
    }
  });

  reloadBtn.addEventListener("click", () => showPreview(true));

  checkBtn.addEventListener("click", async () => {
    checkBtn.disabled = true;
    try {
      renderProblems((await context.api.get("/api/check")).problems);
    } catch (e) {
      context.message(`Check failed: ${e.message}`, "error");
    } finally {
      checkBtn.disabled = false;
    }
  });

  context.onStateChange((state) => renderProblems(state.problems || []));
  showPreview(context.state.built);
  renderProblems(context.state.problems || []);
}
