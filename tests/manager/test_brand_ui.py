"""The Event Manager in the Roboracer brand: the brand files served from its own origin,
the header and favicon, and stylesheets whose colours, fonts and radii all come from the
brand tokens, readable (WCAG AA) in the light and the dark scheme."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from event_tools import brand
from event_tools.manager.registry import UI_DIR

CSS_FILES = sorted([UI_DIR / "app.css", *(UI_DIR / "sections").glob("*.css")])


# ---------------------------------------------------------------------------
# Brand files from the manager's origin
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("rel, ctype", [
    ("tokens.css", "text/css"), ("fonts/fonts.css", "text/css"),
    ("fonts/manrope-latin.woff2", "font/woff2"), ("fonts/space-grotesk-latin.woff2", "font/woff2"),
    ("fonts/jetbrains-mono-latin.woff2", "font/woff2"),
    ("logo/wordmark-on-dark.svg", "image/svg+xml"), ("logo/favicon.svg", "image/svg+xml"),
])
def test_brand_files_are_served_without_the_token(client, rel, ctype):
    r = client.get(f"/brand/{rel}", token=None)
    assert r.status == 200 and r.headers["content-type"].startswith(ctype)
    assert r.body == (brand.BRAND_DIR / rel).read_bytes()
    assert r.headers["cache-control"] == "no-store"
    assert "content-disposition" not in r.headers


@pytest.mark.parametrize("rel", ["__init__.py", "README.md", "fonts/OFL-manrope.txt", "../manager/server.py",
                                 "%2e%2e/event/load.py", "nothing.css"])
def test_only_the_brand_files_are_served(client, rel):
    r = client.get(f"/brand/{rel}", token=None)
    assert r.status in (400, 403, 404)
    assert b"def " not in r.body and b"import " not in r.body


def test_favicons_are_the_brand_favicon(client):
    ico = client.get("/favicon.ico", token=None)
    assert ico.status == 200 and ico.headers["content-type"].startswith("image/x-icon")
    assert ico.body == (brand.LOGO_DIR / "favicon.ico").read_bytes()
    svg = client.get("/ui/icon.svg", token=None)
    assert svg.status == 200 and svg.body == (brand.LOGO_DIR / "favicon.svg").read_bytes()
    assert not (UI_DIR / "icon.svg").exists()


def test_page_links_the_brand_and_shows_the_wordmark(client):
    r = client.get("/", token=None)
    soup = BeautifulSoup(r.body.decode("utf-8"), "html.parser")
    sheets = [link["href"] for link in soup.select('link[rel="stylesheet"]')]
    assert sheets == ["/brand/fonts/fonts.css", "/brand/tokens.css", "/ui/app.css"]
    icons = {link["href"] for link in soup.select('link[rel="icon"]')}
    assert icons == {"/favicon.ico", "/brand/logo/favicon.svg"}
    mark = soup.select_one("header.app-header img.brand-wordmark")
    assert mark["src"] == "/brand/logo/wordmark-on-dark.svg" and mark["alt"] == "RoboRacer"
    # The page's policy keeps the fonts and styles on the manager's own origin.
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "font-src" not in csp
    assert "style-src 'self' 'unsafe-inline'" in csp
    assert not re.search(r"https?://(?!127\.0\.0\.1|localhost)", csp)


# ---------------------------------------------------------------------------
# Stylesheets: tokens only
# ---------------------------------------------------------------------------

def _no_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


@pytest.mark.parametrize("path", CSS_FILES, ids=lambda p: p.name)
def test_stylesheets_define_no_colour_font_or_radius(path):
    css = _no_comments(path.read_text(encoding="utf-8"))
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css), path.name
    assert not re.search(r"\b(?:rgba?|hsla?|oklch|color-mix)\(", css), path.name
    assert not re.search(r"font-family:(?!\s*(?:var\(|inherit))", css), path.name
    assert not re.search(r"border-radius:(?!\s*(?:var\(|0\b|inherit))", css), path.name
    for word in ("white", "black", "red", "green", "blue", "orange", "gray", "grey"):
        assert not re.search(rf":\s*{word}\b", css), (path.name, word)
    for name in re.findall(r"var\(--(rr-[\w-]+)\)", css):
        brand.token(name)   # every brand token it names exists


def _block(css: str, start: int) -> str:
    depth, i = 0, css.index("{", start)
    for j in range(i, len(css)):
        depth += {"{": 1, "}": -1}.get(css[j], 0)
        if depth == 0:
            return css[i + 1:j]
    raise ValueError("unbalanced")


def schemes() -> dict[str, dict[str, str]]:
    """app.css's properties in the light and the dark scheme, resolved to colours."""
    css = _no_comments((UI_DIR / "app.css").read_text(encoding="utf-8"))
    light_block = _block(css, css.index(":root"))
    dark_at = css.index("@media (prefers-color-scheme: dark)")
    dark_block = _block(css, css.index(":root", dark_at))
    light = dict(re.findall(r"--([\w-]+):\s*([^;]+);", light_block))
    dark = {**light, **dict(re.findall(r"--([\w-]+):\s*([^;]+);", dark_block))}

    def resolve(props: dict[str, str]) -> dict[str, str]:
        out = {}
        for name, value in props.items():
            m = re.fullmatch(r"var\(--(rr-[\w-]+)\)", value.strip())
            if m:
                out[name] = brand.token(m.group(1))
        return out
    return {"light": resolve(light), "dark": resolve(dark)}


def _rgba(value: str):
    h = value.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return r, g, b, (int(h[6:8], 16) / 255 if len(h) == 8 else 1.0)


def _over(top: str, ground: str) -> str:
    r1, g1, b1, a = _rgba(top)
    r2, g2, b2, _ = _rgba(ground)
    return "#%02x%02x%02x" % tuple(round(x * a + y * (1 - a)) for x, y in ((r1, r2), (g1, g2), (b1, b2)))


def _contrast(a: str, b: str) -> float:
    def lum(c: str) -> float:
        r, g, b_, _ = _rgba(c)
        f = lambda v: (v / 255) / 12.92 if v / 255 <= 0.04045 else ((v / 255 + 0.055) / 1.055) ** 2.4
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b_)
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# (text, ground, minimum): ground may be "tint over ground"
PAIRS = [
    *[(fg, bg, 4.5) for fg in ("text", "muted") for bg in ("bg", "surface", "surface-2")],
    *[(fg, bg, 4.5) for fg in ("accent", "danger", "warning", "success") for bg in ("surface", "surface-2")],
    ("dirty", "bg", 4.5), ("dirty", "surface", 4.5),
    ("primary-text", "primary", 4.5), ("primary-text", "primary-hover", 4.5),
    ("accent-text", "accent", 4.5),
    ("accent-strong", "accent-soft over bg", 4.5), ("accent", "accent-soft over surface", 4.5),
    ("text", "danger-soft", 4.5), ("danger", "danger-soft", 4.5),
    ("warning", "warning-soft", 4.5), ("text", "warning-soft", 4.5),
    ("text", "code-bg", 4.5),
    ("bar-text", "bar-bg", 4.5), ("bar-muted", "bar-bg", 4.5), ("bar-dirty", "bar-bg", 4.5),
    ("border-strong over surface-2", "surface-2", 3.0),   # form controls
    ("accent", "surface-2", 3.0),                          # focus ring on a field
]


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("fg, bg, minimum", PAIRS, ids=[f"{p[0]}/{p[1]}" for p in PAIRS])
def test_manager_contrast(scheme, fg, bg, minimum):
    props = schemes()[scheme]

    def colour(spec: str) -> str:
        if " over " in spec:
            top, ground = spec.split(" over ")
            return _over(props[top], props[ground])
        return props[spec]
    ratio = _contrast(colour(fg), colour(bg))
    assert ratio >= minimum, f"{scheme}: {fg} on {bg}: {ratio:.2f}"


def test_both_schemes_come_from_the_tokens():
    s = schemes()
    css = _no_comments((UI_DIR / "app.css").read_text(encoding="utf-8"))
    light_block = _block(css, css.index(":root"))
    for name, value in re.findall(r"--([\w-]+):\s*([^;]+);", light_block):
        assert value.strip().startswith("var(--rr-"), (name, value)
    # Dark uses the ink surfaces
    assert s["dark"]["bg"] == brand.token("rr-ink-950") and s["dark"]["surface"] == brand.token("rr-ink-900")
    assert s["light"]["surface"] == brand.token("rr-white")
    assert s["light"]["bar-bg"] == s["dark"]["bar-bg"] == brand.token("rr-ink-950")


def test_schedule_preview_frame_gets_the_tokens():
    """The preview frame is sandboxed and cannot load the tokens; the section inlines them
    before app.css."""
    js = (UI_DIR / "sections" / "schedule.js").read_text(encoding="utf-8")
    assert 'const PREVIEW_STYLES = ["/brand/tokens.css", "/ui/app.css", STYLE];' in js
