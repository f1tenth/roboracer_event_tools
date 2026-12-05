"""The two functions the site builder calls, and the standalone export.

Both carry the viewer inline (stylesheet, data, scripts), because a page opened from disk
cannot fetch a local file. The viewer in the visitor's browser draws the standings and the
bracket from the data; the only request it makes is to the results sheet, when one is
configured. Nothing is fetched from any other host.

The look comes from the brand layer (event_tools/brand): bracket.css uses only its tokens.
How the tokens and fonts reach each page:

* The Results page block carries neither: the event site around it links them.
* The standalone page (bracket.html, and the file `export` writes) inlines them,
  fonts as data addresses (`brand.embedded_css()`), so the single file works offline from
  disk. The site builder passes `brand_href` instead, and its bracket.html links the
  site's own copy of the brand files.
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path

from .. import brand
from ..event.load import Event, load_event, refuse_inside_toolkit

STATIC = Path(__file__).resolve().parent / "static"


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
    """bracket.json's title, else "RoboRacer <conference> <year>" (or "RoboRacer bracket"
    for a folder with no event.json)."""
    b = event.bracket or {}
    title = b.get("title")
    if isinstance(title, str) and title.strip():
        return title.strip()
    label = event_label(event)
    return f"RoboRacer {label}" if label else "RoboRacer bracket"


def event_label(event: Event) -> str:
    """The event as the bar shows it, "<conference> <year>" ("" for a folder with no
    event.json, or one that names neither)."""
    if "event.json" not in event.mtimes:
        return ""
    ev = event.settings.get("event", {}) if isinstance(event.settings, dict) else {}
    parts = [str(ev.get(k) or "").strip() for k in ("conference_name", "year")]
    return " ".join(p for p in parts if p)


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


def _brand_head(brand_href: str | None) -> str:
    """The brand's fonts, tokens and favicon: linked from brand_href (a site's copy of
    event_tools/brand), or inlined when it is None."""
    if brand_href is not None:
        base = html.escape(brand_href.rstrip("/"), quote=True)
        return (f'<link rel="icon" href="{base}/logo/{brand.LOGOS["favicon"]}" type="image/svg+xml">\n'
                f'<link rel="stylesheet" href="{base}/fonts/fonts.css">\n'
                f'<link rel="stylesheet" href="{base}/tokens.css">\n')
    css = brand.embedded_css()
    if "</style" in css.lower():
        raise ValueError("the brand stylesheet contains '</style'; it cannot be inlined")
    return (f'<link rel="icon" href="{brand.logo_data_uri("favicon")}" type="image/svg+xml">\n'
            f'<style>{css}</style>\n')


def _page_bar(event: Event, home_href: str | None) -> str:
    """The ink bar on top of the standalone page: the wordmark (a link to home_href when
    given) and the event, as on the event site."""
    mark = brand.logo_svg("wordmark-on-dark").strip()
    if home_href:
        mark = f'<a class="rrb-pagebar-mark" href="{html.escape(home_href, quote=True)}">{mark}</a>'
    else:
        mark = f'<span class="rrb-pagebar-mark">{mark}</span>'
    label = html.escape(event_label(event) or "Bracket")
    return (f'<header class="rrb rrb-pagebar" data-compare="skip">{mark}'
            f'<span class="rrb-pagebar-event">{label}</span></header>\n')


def _page(event: Event, options: dict | None = None, brand_href: str | None = None,
          home_href: str | None = None) -> str:
    opts = {"layout": "page"}
    opts.update(options or {})
    title = html.escape(bracket_title(event))
    return ('<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>Bracket \u00b7 {title}</title>\n'
            + _brand_head(brand_href)
            + '<style>html, body { margin: 0; background: var(--rr-paper-50); }</style>\n'
            f'<style>{_static("bracket.css")}</style>\n'
            '</head>\n<body>\n'
            + _page_bar(event, home_href)
            + '<div id="rrb-page" data-compare="skip"></div>\n'
            + NOSCRIPT
            + _viewer(event, "rrb-page", opts)
            + '</body>\n</html>\n')


def standalone_page(event: Event, *, brand_href: str | None = None,
                    home_href: str | None = None) -> str | None:
    """All of bracket.html, the full-screen bracket. None when the event has no bracket.json.

    By default the page is one self-contained file: the brand's tokens and fonts are
    inlined. brand_href (e.g. "assets/brand" on the event site) links that copy of the
    brand files instead; home_href makes the wordmark a link (e.g. "index.html").
    """
    if event.bracket is None:
        return None
    return _page(event, brand_href=brand_href, home_href=home_href)


def export(event_dir, out_file) -> Path:
    """Write the bracket as one self-contained HTML file; returns its path.

    Works for a folder that holds only teams.json and bracket.json. The event folder is
    only read, so it may be the bundled example; out_file inside the toolkit is refused
    (event.load.InsideToolkit).
    """
    refuse_inside_toolkit(out_file, "the output file")
    event = load_event(event_dir)
    page = standalone_page(event)
    if page is None:
        raise ValueError(f"{event.dir} has no bracket.json, so there is no bracket to export")
    out = Path(out_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out.resolve()
