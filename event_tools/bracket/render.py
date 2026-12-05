"""The two functions the site builder calls, and the standalone export.

Both pages carry everything inline (stylesheet, data, scripts), because a page opened from
disk cannot fetch a local file. The viewer in the visitor's browser draws the standings and
the bracket from the data; the only request it makes is to the results sheet, when one is
configured. The standalone page also links the draft's Google Fonts, with system fonts as
the fallback; the Results page block does not.
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path

from ..event.load import Event, load_event

STATIC = Path(__file__).resolve().parent / "static"

FONT_LINKS = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500'
    '&amp;family=Manrope:wght@400..700&amp;family=Space+Grotesk:wght@500..700&amp;display=swap">'
)


def _static(name: str) -> str:
    text = (STATIC / name).read_text(encoding="utf-8")
    closing = "</style" if name.endswith(".css") else "</script"
    if closing in text.lower():
        raise ValueError(f"bracket/static/{name} contains {closing!r}; it cannot be inlined")
    return text


def _non_finite(value, path: str) -> tuple[str, str] | None:
    """(path, "NaN" / "Infinity" / "-Infinity") of the first number JSON cannot hold."""
    if isinstance(value, float) and not math.isfinite(value):
        return path, "NaN" if math.isnan(value) else ("Infinity" if value > 0 else "-Infinity")
    if isinstance(value, dict):
        items = ((f"{path}.{k}" if path else str(k), v) for k, v in value.items())
    elif isinstance(value, (list, tuple)):
        items = ((f"{path}[{i}]", v) for i, v in enumerate(value))
    else:
        return None
    for sub, v in items:
        found = _non_finite(v, sub)
        if found:
            return found
    return None


def _script_json(value) -> str:
    """Strict JSON safe inside a <script> element: no "<", ">" or "&" left to end it early.

    Raises ValueError, naming the value, for NaN or Infinity (Python's json module reads
    them from a file, but a browser's JSON.parse rejects them and no bracket would show).
    """
    found = _non_finite(value, "")
    if found:
        raise ValueError(f"the bracket cannot go into the page: {found[0]} is {found[1]}, and JSON "
                         "allows only finite numbers. Fix it in the event's files.")
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return (text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def bracket_title(event: Event) -> str:
    """bracket.json's title, else "Roboracer <conference> <year>" (or "Roboracer bracket"
    for a folder with no event.json)."""
    b = event.bracket or {}
    title = b.get("title")
    if isinstance(title, str) and title.strip():
        return title.strip()
    if "event.json" not in event.mtimes:
        return "Roboracer bracket"
    ev = event.settings.get("event", {}) if isinstance(event.settings, dict) else {}
    parts = [str(ev.get(k) or "").strip() for k in ("conference_name", "year")]
    return " ".join(["Roboracer"] + [p for p in parts if p])


def view_data(event: Event) -> dict:
    """What the viewer is given: {title, bracket, teams}. Teams carry only id, name and
    members, the public part of teams.json."""
    teams = []
    for t in event.teams:
        if not isinstance(t, dict) or "id" not in t:
            continue
        members = t.get("members") if isinstance(t.get("members"), list) else []
        teams.append({"id": str(t["id"]), "name": str(t.get("name") or t["id"]),
                      "members": [str(m) for m in members if m]})
    return {"title": bracket_title(event), "bracket": event.bracket or {}, "teams": teams}


def _viewer(event: Event, element_id: str, options: dict) -> str:
    """The data, scripts and mount call for one viewer in the element `element_id`."""
    mount = (f'(function(){{var el=document.getElementById("{element_id}");'
             f'var data=JSON.parse(document.getElementById("{element_id}-data").textContent);'
             f'RRBracket.mount(el,Object.assign({{data:data}},{_script_json(options)}));}})();')
    return (f'<script type="application/json" id="{element_id}-data">{_script_json(view_data(event))}</script>\n'
            f'<script>{_static("engine.js")}</script>\n'
            f'<script>{_static("view.js")}</script>\n'
            f'<script>{mount}</script>\n')


NOSCRIPT = '<noscript><p>The standings and the bracket need JavaScript.</p></noscript>\n'


def results_block(event: Event) -> str:
    """HTML for the Results page: bracket and standings, scripts and data inlined.

    "" when the event has no bracket.json. The page around it provides the heading and the
    introduction; the block holds the standings table, a "Bracket" sub-heading with the
    bracket and schedule views, and a link to the full-screen bracket.html.
    """
    if event.bracket is None:
        return ""
    return ('<div class="rrb-block" data-compare="skip">\n'
            f'<style>{_static("bracket.css")}</style>\n'
            '<div id="rrb-results"></div>\n'
            + NOSCRIPT
            + _viewer(event, "rrb-results", {"layout": "embed", "fullscreenHref": "bracket.html"})
            + '</div>\n')


def _page(event: Event, options: dict | None = None) -> str:
    opts = {"layout": "page"}
    opts.update(options or {})
    title = html.escape(bracket_title(event))
    return ('<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>Bracket \u00b7 {title}</title>\n'
            f'{FONT_LINKS}\n'
            '<style>html, body { margin: 0; background: #FBFBFD; }</style>\n'
            f'<style>{_static("bracket.css")}</style>\n'
            '</head>\n<body>\n'
            '<div id="rrb-page" data-compare="skip"></div>\n'
            + NOSCRIPT
            + _viewer(event, "rrb-page", opts)
            + '</body>\n</html>\n')


def standalone_page(event: Event) -> str | None:
    """All of bracket.html, the full-screen bracket. None when the event has no bracket.json."""
    if event.bracket is None:
        return None
    return _page(event)


def export(event_dir, out_file) -> Path:
    """Write the bracket as one self-contained HTML file; returns its path.

    Works for a folder that holds only teams.json and bracket.json.
    """
    event = load_event(event_dir)
    page = standalone_page(event)
    if page is None:
        raise ValueError(f"{event.dir} has no bracket.json, so there is no bracket to export")
    out = Path(out_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out.resolve()
