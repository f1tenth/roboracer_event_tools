"""The Bracket section in headless Chrome, driven through the DevTools protocol (the
shared `browser` fixture of conftest.py): generate a structure for the nine IROS teams in
the page, save it, reload and find it stored; enter one race result in the viewer's edit
mode and find it in bracket.json. Skipped when Chrome is not installed."""

from __future__ import annotations

import json
import time

import pytest

from event_tools.bracket.structure import parse_text, validate


ERRORS = ("window.__errors = []; addEventListener('error', e => __errors.push(String(e.message)));"
          "addEventListener('unhandledrejection', e => __errors.push(String(e.reason)));")


@pytest.fixture
def page(browser):
    """The shared DevTools tab (conftest's browser), recording the page's script errors."""
    browser.call("Page.addScriptToEvaluateOnNewDocument", source=ERRORS)
    return browser


def value(page, expression: str, timeout: float = 15):
    """The expression's value once it is truthy."""
    page.wait(expression, timeout)
    return page.eval(expression)


def wait_for(predicate, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError("timed out")


def stored(folder):
    path = folder / "bracket.json"
    return json.loads(path.read_text()) if path.is_file() else None


BUTTON = "[...document.querySelectorAll('#pane-bracket button')].find(b => b.textContent.trim() === {!r})"


def test_generate_save_and_reload_a_structure(page, run_manager, example_copy):
    (example_copy / "bracket.json").unlink()
    c = run_manager(example_copy)
    page.call("Page.navigate", url=f"{c.server.url}#bracket")

    # set the bracket up: all nine teams, then Generate in the page
    page.wait(f"{BUTTON.format('Set up the bracket')} && !{BUTTON.format('Set up the bracket')}.disabled")
    page.eval(f"{BUTTON.format('Set up the bracket')}.click()")
    page.wait("document.querySelectorAll('#pane-bracket .brk-seed-table tbody tr[data-team]').length === 9")
    page.eval("document.getElementById('brk-structure').value = ''; "
               "document.getElementById('brk-structure').dispatchEvent(new Event('input', {bubbles: true}))")
    page.wait("document.querySelector('#brk-structure-report .problem-list') !== null")
    page.eval(f"{BUTTON.format('Generate')}.click()")
    generated = value(page, "document.getElementById('brk-structure').value")
    assert page.eval("RRCore.toText(RRCore.generate(9, RRCore.DEFAULT_FORMAT))") == generated
    assert "Valid: 10 races" in page.eval("document.getElementById('brk-structure-report').textContent")

    page.eval(f"{BUTTON.format('Create bracket.json')}.click()")
    saved = wait_for(lambda: stored(example_copy))
    assert saved["structure"] == generated
    seeds = [t["id"] for t in json.loads((example_copy / "teams.json").read_text())["teams"]]
    assert saved["seeds"] == seeds and saved["results"] == {}
    races, errors = parse_text(saved["structure"])
    assert errors == [] and validate(races, 9) == []
    page.wait("document.querySelector('#pane-bracket .save-status').textContent.startsWith('Saved at')")

    # reload: the page shows what is stored
    page.eval("window.__old = true")
    page.call("Page.reload")
    page.wait("!window.__old && document.getElementById('brk-structure') && document.getElementById('brk-structure').value")
    assert page.eval("document.getElementById('brk-structure').value") == saved["structure"]
    assert page.eval("document.querySelector('#pane-bracket .save-status').textContent") == ""
    assert page.eval("window.__errors") == []


def test_enter_one_race_result_in_edit_mode(page, run_manager, example_copy):
    c = run_manager(example_copy)
    st = c.get("/api/sections/bracket/state").json()
    assert c.post("/api/sections/bracket/results", {"results": {}, "mtime": st["mtime"]}).status == 200
    page.call("Page.navigate", url=f"{c.server.url}#bracket")
    page.wait("document.querySelector('#pane-bracket .brk-viewer .rrb-box[data-id=\"A\"]')")
    page.eval("document.querySelector('#pane-bracket .brk-viewer .rrb-box[data-id=\"A\"]').click()")
    page.wait("document.querySelector('#pane-bracket .rrb-dialog .rrb-pbtn')")
    teams = page.eval("[...new Set([...document.querySelectorAll('#pane-bracket .rrb-dialog .rrb-pbtn')]"
                       ".map(b => b.dataset.team))]")
    assert len(teams) == 4
    for place, team in enumerate(teams[:3], start=1):
        page.eval(f"document.querySelector('#pane-bracket .rrb-dialog .rrb-pbtn[data-team=\"{team}\"][data-p=\"{place}\"]').click()")
        page.wait(f"document.querySelector('#pane-bracket .rrb-dialog .rrb-pbtn[data-team=\"{team}\"][data-p=\"{place}\"].rrb-on')")
    result = wait_for(lambda: (stored(example_copy) or {}).get("results", {}).get("A"))
    assert result == [teams]          # the fourth place is filled in by itself
    page.wait("document.getElementById('brk-results-status').textContent.startsWith('Results saved')")
    assert page.eval("window.__errors") == []
