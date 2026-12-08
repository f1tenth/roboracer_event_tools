"""The brand layer (event_tools/brand): tokens, fonts and their licences, logo, helpers,
and the contrast of every text and ground the site pairs, computed from the tokens."""

from __future__ import annotations

import ast
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PIL import Image

from event_tools import brand
from event_tools.site import context as ctx_mod

SITE_CSS = [ctx_mod.STATIC_DIR / "assets" / "css" / name for name in ("site.css", "gallery.css")]
TOKENS = brand.tokens()


# ---------------------------------------------------------------------------
# Colour arithmetic (WCAG 2.x)
# ---------------------------------------------------------------------------

def rgba(value: str) -> tuple[float, float, float, float]:
    """A token colour (#rgb, #rrggbb or #rrggbbaa) as 0-255 channels and alpha 0-1."""
    h = value.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) not in (6, 8):
        raise ValueError(value)
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
    return r, g, b, a


def over(top: str | tuple, ground: str | tuple) -> tuple:
    """top laid over an opaque ground."""
    r1, g1, b1, a = rgba(top) if isinstance(top, str) else top
    r2, g2, b2, _ = rgba(ground) if isinstance(ground, str) else ground
    return (r1 * a + r2 * (1 - a), g1 * a + g2 * (1 - a), b1 * a + b2 * (1 - a), 1.0)


def luminance(colour) -> float:
    r, g, b, _ = rgba(colour) if isinstance(colour, str) else colour

    def channel(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a, b) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def t(name: str) -> str:
    return brand.token(name)


# The worst ground under hero text: the strong scrim over a white pixel of the photo.
HERO_WORST = over(t("rr-scrim-strong"), "#ffffff")

# (text, ground, minimum ratio, where the site uses it). 4.5 for text, 3 for large
# display text and for focus rings and other non-text marks that carry meaning.
PAIRS = [
    *[(text, ground, 4.5, "running text on paper")
      for text in ("rr-text-strong", "rr-text-body", "rr-text-muted")
      for ground in ("rr-paper-50", "rr-paper-100", "rr-white")],
    ("rr-text-strong", "rr-paper-200", 4.5, "marked text"),
    *[(text, ground, 4.5, "text on the bar, bands, hero, footer, viewer")
      for text in ("rr-text-on-ink", "rr-text-on-ink-muted")
      for ground in ("rr-ink-950", "rr-ink-900", "rr-ink-800")],
    ("rr-white", "rr-violet", 4.5, "primary button"),
    ("rr-white", "rr-violet-deep", 4.5, "primary button, hovered"),
    ("rr-text-on-ink", "rr-violet", 4.5, "selection"),
    ("rr-violet", "rr-paper-50", 4.5, "numbered headings and their numbers"),
    ("rr-violet", "rr-white", 4.5, "numbered headings in cards"),
    ("rr-violet-deep", "rr-paper-50", 4.5, "hovered links"),
    ("rr-violet-deep", "rr-white", 4.5, "organizer titles"),
    ("rr-text-muted", "rr-paper-100", 4.5, "disabled buttons and notes"),
    ("rr-violet", "rr-paper-50", 3.0, "focus ring on paper"),
    ("rr-violet", "rr-white", 3.0, "focus ring on cards"),
    ("rr-text-on-ink", "rr-ink-950", 3.0, "focus ring on ink"),
    ("rr-text-on-ink", "rr-ink-900", 3.0, "focus ring on the title band"),
    # status, on paper and in the manager's dark scheme
    *[(fg, bg, 4.5, "status text")
      for fg in ("rr-danger", "rr-warning", "rr-success", "rr-race-deep")
      for bg in ("rr-white", "rr-paper-50", "rr-paper-100")],
    ("rr-danger", "rr-danger-tint", 4.5, "error summary"),
    ("rr-warning", "rr-warning-tint", 4.5, "changed dates"),
    ("rr-success", "rr-success-tint", 4.5, "success notes"),
    *[(fg, bg, 4.5, "status text on ink")
      for fg in ("rr-danger-on-ink", "rr-warning-on-ink", "rr-success-on-ink", "rr-race",
                 "rr-violet-light")
      for bg in ("rr-ink-950", "rr-ink-900", "rr-ink-800")],
    ("rr-danger-on-ink", "rr-danger-tint-on-ink", 4.5, "error summary, dark"),
    ("rr-warning-on-ink", "rr-warning-tint-on-ink", 4.5, "changed dates, dark"),
    ("rr-success-on-ink", "rr-success-tint-on-ink", 4.5, "success notes, dark"),
    ("rr-white", "rr-danger", 4.5, "danger button"),
    ("rr-ink-900", "rr-danger-on-ink", 4.5, "danger button, dark"),
    ("rr-ink-950", "rr-violet-light", 4.5, "pressed filter, dark"),
    ("rr-ink-950", "rr-cyan", 4.5, "bracket: a winner's score"),
    ("rr-violet-light", "rr-ink-800", 3.0, "focus ring, dark"),
]

# Text on a tint (an alpha colour) over its ground: (text, tint, ground, where)
TINTED = [
    ("rr-violet-deep", "rr-violet-tint", "rr-paper-100", "the manager's current section"),
    ("rr-text-strong", "rr-violet-tint", "rr-white", "a note in the manager"),
    ("rr-text-strong", "rr-cyan-tint", "rr-white", "bracket: the next race, a lit path"),
    ("rr-text-muted", "rr-cyan-tint", "rr-white", "bracket: a finished race beside the next"),
    ("rr-violet-light", "rr-violet-tint-on-ink", "rr-ink-950", "the manager's current section, dark"),
    ("rr-text-on-ink", "rr-violet-tint-on-ink", "rr-ink-900", "a note in the manager, dark"),
]


@pytest.mark.parametrize("text, tint, ground, where", TINTED, ids=[f"{p[0]}/{p[1]}" for p in TINTED])
def test_contrast_on_tints(text, tint, ground, where):
    ratio = contrast(t(text), over(t(tint), t(ground)))
    assert ratio >= 4.5, f"{text} on {tint} over {ground} ({where}): {ratio:.2f}"


@pytest.mark.parametrize("line, ground", [("rr-line-control", "rr-white"), ("rr-line-control", "rr-paper-50"),
                                          ("rr-line-on-ink-strong", "rr-ink-800"),
                                          ("rr-line-on-ink-strong", "rr-ink-900")])
def test_form_controls_are_outlined_at_three_to_one(line, ground):
    assert contrast(over(t(line), t(ground)), t(ground)) >= 3.0


@pytest.mark.parametrize("text, ground, minimum, where", PAIRS, ids=[f"{p[0]}/{p[1]}" for p in PAIRS])
def test_contrast_meets_aa(text, ground, minimum, where):
    ratio = contrast(t(text), t(ground))
    assert ratio >= minimum, f"{text} on {ground} ({where}): {ratio:.2f} < {minimum}"


@pytest.mark.parametrize("text", ["rr-text-on-ink", "rr-text-on-ink-muted"])
def test_hero_text_meets_aa_over_any_photo(text):
    """Hero text sits on the strong scrim (or solid ink): even over a white photo it
    reads; so does the gallery's badge on the same scrim."""
    assert contrast(t(text), HERO_WORST) >= 4.5, f"{text}: {contrast(t(text), HERO_WORST):.2f}"


def test_scrim_under_hero_text_is_at_least_the_strong_one():
    css = (ctx_mod.STATIC_DIR / "assets" / "css" / "site.css").read_text(encoding="utf-8")
    hero = re.search(r"\.hero::before\s*\{(.*?)\}", css, re.S).group(1)
    # Solid ink at the left edge, the strong scrim to past the end of the text column
    # (45rem wide, in the About page's centred 81rem container: the IV 2027 sizes)
    # however wide the window, then lighter
    assert "var(--rr-ink-950) 0%" in hero
    assert "var(--rr-scrim-strong) var(--hero-text-edge)" in hero
    assert "--hero-text-edge: max(calc(var(--gutter) + 47.25rem), calc(50% + 6.75rem));" in css
    assert re.search(r"\.hero__inner\s*\{[^}]*grid-template-columns: minmax\(0, 45rem\)", css)
    assert ".page-index .site-main .container {\n\tmax-width: calc(81rem + 2 * var(--gutter));" in css
    # Over the hero video, wide screens only, IV 2027's lighter scrim: the text there
    # carries a shadow
    video = re.search(r"\.hero--video::before\s*\{(.*?)\}", css, re.S).group(1)
    assert "var(--rr-scrim-medium) 0%" in video and "var(--rr-scrim-light) var(--hero-text-edge)" in video
    assert re.search(r"\.hero__text\s*\{\s*text-shadow: [^}]*var\(--rr-scrim-medium\)", css)
    narrow = re.search(r"@media \(max-width: 63\.99rem\)\s*\{\s*\.hero::before\s*\{(.*?)\}", css, re.S).group(1)
    assert "linear-gradient(var(--rr-scrim-strong), var(--rr-scrim-strong))" in narrow


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

DESIGN_TOKENS = {  # the tokens table of docs/design.md, "The brand layer"
    "rr-paper-50": "#fbfbfd", "rr-paper-100": "#f3f4f8", "rr-paper-200": "#e6e8f0",
    "rr-ink-950": "#07070d", "rr-ink-900": "#0e0f1a", "rr-ink-800": "#171a2b", "rr-ink-700": "#242841",
    "rr-text-strong": "#0b0c14", "rr-text-body": "#3b3f55", "rr-text-muted": "#62677f",
    "rr-text-on-ink": "#f5f5fa", "rr-text-on-ink-muted": "#a8acc4",
    "rr-violet": "#7c3aed", "rr-violet-deep": "#6d28d9", "rr-cyan": "#00d1da", "rr-magenta": "#d946ef",
    "rr-magenta-bright": "#e879f9", "rr-magenta-deep": "#a21caf", "rr-race": "#f59e0b",
    "rr-radius-btn": "0.25rem", "rr-radius-card": "0.25rem", "rr-radius-media": "0.375rem",
    "rr-radius-pill": "999px", "rr-shadow-card": "0 1px 2px #0b0c140f, 0 4px 12px #0b0c140f",
    "rr-shadow-nav": "0 2px 8px #0b0c1414", "rr-duration-fast": "0.18s", "rr-duration-base": "0.42s",
    "rr-ease-out-expo": "cubic-bezier(0.16, 1, 0.3, 1)", "rr-size-eyebrow": "0.75rem",
    "rr-tracking-eyebrow": "0.14em", "rr-size-body": "1rem", "rr-leading-body": "1.6",
    "rr-size-display-xl": "clamp(2.75rem, 6vw, 5.5rem)", "rr-tracking-display-xl": "-0.03em",
    "rr-tracking-display-s": "-0.015em",
}


@pytest.mark.parametrize("name, value", sorted(DESIGN_TOKENS.items()))
def test_tokens_hold_the_values_of_the_design_table(name, value):
    assert TOKENS[name].lower() == value.lower()


def test_gradient_and_fonts():
    assert brand.token("rr-gradient") == "linear-gradient(90deg, var(--rr-cyan), var(--rr-grad-start), var(--rr-violet-deep))"
    assert TOKENS["rr-grad-start"] == "#fb00ff"
    assert TOKENS["rr-gradient-logo"] == "linear-gradient(90deg, #00d1da, #fc00ff)"
    assert TOKENS["rr-font-display"].startswith('"Space Grotesk"')
    assert TOKENS["rr-font-text"].startswith('"Manrope"')
    assert TOKENS["rr-font-mono"].startswith('"JetBrains Mono"')
    assert TOKENS["rr-font-label"].startswith('"Red Hat Text"')


def test_each_token_is_defined_once():
    css = re.sub(r"/\*.*?\*/", "", brand.tokens_css(), flags=re.S).split("@media")[0]
    names = re.findall(r"(--rr-[\w-]+)\s*:", css)
    assert len(names) == len(set(names)), sorted({n for n in names if names.count(n) > 1})


def test_tokens_css_only_defines_properties():
    css = re.sub(r"/\*.*?\*/", "", brand.tokens_css(), flags=re.S)
    selectors = re.findall(r"([^{}]+)\{", css)
    assert [s.strip() for s in selectors] == [":root", "@media (prefers-reduced-motion: reduce)", ":root"]
    for block in re.findall(r"\{([^{}]*)\}", css):
        for declaration in filter(None, (d.strip() for d in block.split(";"))):
            assert declaration.startswith("--rr-"), declaration
    # Reduced motion: the durations drop to zero
    reduced = css.split("prefers-reduced-motion")[1]
    for name in ("--rr-duration-fast", "--rr-duration-base", "--rr-duration-slow"):
        assert f"{name}: 0s" in reduced


def test_token_resolves_references():
    assert brand.token("rr-line") == "#e6e8f0"
    assert brand.token("--rr-ink-950") == "#07070d"
    with pytest.raises(KeyError):
        brand.token("rr-no-such-token")


def test_every_token_the_site_uses_exists():
    used = set()
    for path in SITE_CSS:
        used |= set(re.findall(r"var\(--(rr-[\w-]+)\)", path.read_text(encoding="utf-8")))
    used |= set(re.findall(r"var\(--(rr-[\w-]+)\)", brand.tokens_css()))
    assert used, "the site uses the tokens"
    missing = sorted(used - set(TOKENS))
    assert missing == []


def test_the_site_defines_no_custom_property_of_the_brand():
    for path in SITE_CSS:
        assert not re.search(r"^\s*--rr-", path.read_text(encoding="utf-8"), re.M), path.name


# ---------------------------------------------------------------------------
# Fonts and licences
# ---------------------------------------------------------------------------

def test_font_files_and_licences():
    css = brand.FONTS_CSS.read_text(encoding="utf-8")
    faces = re.findall(r"@font-face\s*\{(.*?)\}", css, re.S)
    assert len(faces) == 4
    weights = {}
    for face in faces:
        family = re.search(r'font-family:\s*"([^"]+)"', face).group(1)
        assert "font-display: swap" in face
        urls = re.findall(r'url\("([^"]+)"\)', face)
        assert urls and all(not re.match(r"[a-z]+:|/", u) for u in urls), urls  # relative only
        for u in urls:
            path = brand.FONTS_DIR / u
            assert path.is_file() and path.read_bytes()[:4] == b"wOF2", u
        weights[family] = re.search(r"font-weight:\s*([\d ]+);", face).group(1)
    assert weights == {"Space Grotesk": "500 600", "Manrope": "400 700", "JetBrains Mono": "400 600",
                       "Red Hat Text": "400 700"}
    for family, (font, licence) in brand.FONTS.items():
        assert (brand.FONTS_DIR / font).is_file(), font
        text = (brand.FONTS_DIR / licence).read_text(encoding="utf-8")
        assert "SIL OPEN FONT LICENSE Version 1.1" in text, licence
        authors = "Red Hat" if family == "Red Hat Text" else family   # one project, two families
        assert f"The {authors} Project Authors" in text, licence
        assert "\r" not in text


def test_fonts_are_the_latin_subsets():
    """Small files: Latin subsets, not whole families."""
    for font, _ in brand.FONTS.values():
        size = (brand.FONTS_DIR / font).stat().st_size
        assert 10_000 < size < 60_000, (font, size)


# ---------------------------------------------------------------------------
# Logo
# ---------------------------------------------------------------------------

SVG = "{http://www.w3.org/2000/svg}"


@pytest.mark.parametrize("name", [n for n, f in brand.LOGOS.items() if f.endswith(".svg")])
def test_logos_are_svg(name):
    root = ET.fromstring(brand.logo_svg(name))
    assert root.tag == f"{SVG}svg" and root.get("viewBox")
    assert not re.search(r"https?://(?!www\.w3\.org/)", brand.logo_svg(name))
    assert "<script" not in brand.logo_svg(name)


@pytest.mark.parametrize("name, text_colour", [("wordmark-on-dark", "rr-text-on-ink"),
                                               ("wordmark-on-light", "rr-text-strong")])
def test_wordmarks(name, text_colour):
    svg = brand.logo_svg(name)
    root = ET.fromstring(svg)
    assert root.get("viewBox") == "0 0 151 26"
    fills = [p.get("fill") for p in root.iter(f"{SVG}path")]
    assert len(fills) == 2 and fills[0].startswith("url(#") and fills[1].lower() == t(text_colour)
    stops = [s.get("stop-color").lower() for s in root.iter(f"{SVG}stop")]
    assert stops == ["#00d1da", "#fc00ff"]   # the logo gradient
    # Each wordmark names its own gradient, so both can sit on one page.
    assert len({re.search(r'id="([^"]+)"', brand.logo_svg(n)).group(1)
                for n in ("wordmark-on-dark", "wordmark-on-light")}) == 2


def test_favicon_ico():
    with Image.open(brand.LOGO_DIR / brand.LOGOS["favicon-ico"]) as ico:
        assert ico.format == "ICO"
        assert {(16, 16), (32, 32), (48, 48)} <= set(ico.info["sizes"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def test_published_files_and_copy(tmp_path):
    files = brand.published_files()
    assert "tokens.css" in files and "fonts/fonts.css" in files and "logo/favicon.ico" in files
    assert not any(f.endswith((".py", ".md", ".pyc")) for f in files)
    written = brand.copy_to(tmp_path / "assets" / "brand")
    assert sorted(p.relative_to(tmp_path / "assets" / "brand").as_posix() for p in written) == files
    for rel in files:
        assert (tmp_path / "assets" / "brand" / rel).read_bytes() == (brand.BRAND_DIR / rel).read_bytes()


def test_embedded_css_has_no_outside_address():
    css = brand.embedded_css()
    assert css.count("@font-face") == 3 and "--rr-ink-950" in css   # not the About page's
    assert not re.search(r'font-family:\s*"Red Hat Text"', css)
    urls = re.findall(r'url\(\s*"?([^")]+)"?\s*\)', css)
    assert len(urls) == 3 and all(u.startswith("data:font/woff2;base64,") for u in urls)
    without_data = re.sub(r"data:[^\")]+", "", css)
    assert "//" not in re.sub(r"/\*.*?\*/", "", without_data, flags=re.S)
    assert "@import" not in css and "http" not in without_data
    assert brand.font_faces_css() == brand.FONTS_CSS.read_text(encoding="utf-8")


def test_data_uris():
    assert brand.logo_data_uri("favicon").startswith("data:image/svg+xml;base64,")
    assert brand.logo_data_uri("favicon-ico").startswith("data:image/x-icon;base64,")
    with pytest.raises(ValueError):
        brand.logo_svg("favicon-ico")


def test_the_brand_package_imports_only_the_standard_library():
    tree = ast.parse((brand.BRAND_DIR / "__init__.py").read_text(encoding="utf-8"))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                for alias in node.names}
    imported |= {node.module.split(".")[0] for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom) and node.module}
    assert imported and all(name in sys.stdlib_module_names for name in imported - {"__future__"}), imported


def test_readme_states_the_rule():
    readme = (brand.BRAND_DIR / "README.md").read_text(encoding="utf-8")
    assert "Nothing else in the toolkit defines a colour or a font" in readme
    for name in ("tokens.css", "fonts.css", "wordmark-on-dark.svg", "favicon.ico", "OFL"):
        assert name in readme, name
    assert Path(brand.BRAND_DIR / "README.md").read_text(encoding="utf-8").count("roboracer.ai") >= 2


def test_the_site_uses_each_token_for_its_kind():
    """A colour property takes colour tokens, a size property size tokens: a typo such
    as a size where a colour belongs would make the browser drop the declaration."""
    def kind(name: str) -> str:
        value = brand.token(name)
        if re.fullmatch(r"#[0-9a-fA-F]{3,8}", value) or value.startswith("linear-gradient"):
            return "colour"
        if re.search(r"\d(rem|px|em|vw)\b|^clamp\(", value):
            return "size"
        return "other"

    for path in SITE_CSS:
        css = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        for prop, value in re.findall(r"([a-z-]+)\s*:\s*([^;{}]+);", css):
            names = re.findall(r"var\(--(rr-[\w-]+)\)", value)
            if prop in ("color", "background-color", "outline-color", "text-decoration-color", "border-color"):
                assert all(kind(n) == "colour" for n in names), (path.name, prop, value)
            elif prop == "font-size":
                assert all(kind(n) == "size" for n in names), (path.name, prop, value)
