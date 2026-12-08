"""The Roboracer brand layer: colours, fonts and logo, defined once for the whole toolkit.

The event site, the bracket and the Event Manager take their colours, fonts and logo
from the files of this folder and define none of their own (docs/design.md, "The brand layer"):

    tokens.css         the brand as CSS custom properties; styles nothing
    fonts/fonts.css    @font-face rules with addresses relative to that file
    fonts/*.woff2      Space Grotesk, Manrope, JetBrains Mono, Red Hat Text (Latin subsets)
    fonts/OFL-*.txt    their licences (SIL Open Font License 1.1)
    logo/              the wordmark on dark and on light grounds, the stacked logo on
                       dark, the square mark, and the favicon (SVG, plus favicon.ico)

A page served as files links `fonts/fonts.css` and `tokens.css` from a copy of these
files (`copy_to`). A single-file page, such as the exported bracket, inlines
`embedded_css()` instead. README.md says where every value and file comes from.
Nothing here imports anything outside the standard library.
"""

from __future__ import annotations

import base64
import re
import shutil
from pathlib import Path

BRAND_DIR = Path(__file__).resolve().parent
TOKENS_CSS = BRAND_DIR / "tokens.css"
FONTS_DIR = BRAND_DIR / "fonts"
FONTS_CSS = FONTS_DIR / "fonts.css"
LOGO_DIR = BRAND_DIR / "logo"

# Logo name -> file in logo/.
LOGOS = {
    "wordmark-on-dark": "wordmark-on-dark.svg",
    "wordmark-on-light": "wordmark-on-light.svg",
    "stacked-on-dark": "stacked-on-dark.svg",
    "mark": "mark.svg",
    "favicon": "favicon.svg",
    "favicon-ico": "favicon.ico",
}
# Font family -> (file in fonts/, licence file in fonts/).
FONTS = {
    "Space Grotesk": ("space-grotesk-latin.woff2", "OFL-space-grotesk.txt"),
    "Manrope": ("manrope-latin.woff2", "OFL-manrope.txt"),
    "JetBrains Mono": ("jetbrains-mono-latin.woff2", "OFL-jetbrains-mono.txt"),
    "Red Hat Text": ("red-hat-text-latin.woff2", "OFL-red-hat-text.txt"),
}
# Files a site publishes, relative to BRAND_DIR (README.md and the code stay behind).
PUBLISHED_SUFFIXES = (".css", ".woff2", ".txt", ".svg", ".ico")

_MEDIA_TYPES = {".woff2": "font/woff2", ".svg": "image/svg+xml", ".ico": "image/x-icon",
                ".png": "image/png"}
_URL_RE = re.compile(r"""url\(\s*(["']?)([^"')]+)\1\s*\)""")
_TOKEN_RE = re.compile(r"--([\w-]+)\s*:\s*([^;]+);")


def published_files() -> list[str]:
    """Relative paths (POSIX) of the files a site copies, in a fixed order."""
    return sorted(p.relative_to(BRAND_DIR).as_posix() for p in BRAND_DIR.rglob("*")
                  if p.is_file() and p.suffix in PUBLISHED_SUFFIXES
                  and "__pycache__" not in p.parts)


def copy_to(dest) -> list[Path]:
    """Copy the published files under dest (e.g. a site's assets/brand/), keeping the
    folder layout, so fonts/fonts.css finds its fonts. Returns the files written."""
    dest = Path(dest)
    written = []
    for rel in published_files():
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BRAND_DIR / rel, target)
        written.append(target)
    return written


def tokens_css() -> str:
    """The text of tokens.css."""
    return TOKENS_CSS.read_text(encoding="utf-8")


def tokens() -> dict[str, str]:
    """Custom property name (without the leading --) -> value, as tokens.css first
    defines it (the reduced-motion overrides are not included)."""
    found: dict[str, str] = {}
    for name, value in _TOKEN_RE.findall(tokens_css()):
        found.setdefault(name, value.strip())
    return found


def token(name: str) -> str:
    """One value of tokens.css, e.g. token("rr-ink-950") -> "#07070d". A value that
    refers to another token (var(--x)) is resolved."""
    values = tokens()
    value = values[name.removeprefix("--")]
    for _ in range(10):
        m = re.fullmatch(r"var\(--([\w-]+)\)", value)
        if not m:
            break
        value = values[m.group(1)]
    return value


def data_uri(path) -> str:
    """The file as a data: address (base64)."""
    path = Path(path)
    media = _MEDIA_TYPES.get(path.suffix, "application/octet-stream")
    return f"data:{media};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def font_faces_css(embed: bool = False) -> str:
    """The @font-face rules of fonts/fonts.css. With embed, each font is a data: address,
    so the CSS works with no file beside it."""
    css = FONTS_CSS.read_text(encoding="utf-8")
    if not embed:
        return css
    return _URL_RE.sub(lambda m: f'url("{data_uri(FONTS_DIR / m.group(2))}")', css)


# Families that only the event site's About page sets; single-file pages leave them out.
ABOUT_PAGE_FONTS = ("Red Hat Text",)
_FACE_RE = re.compile(r"(?:/\*[^*]*\*/\s*)?@font-face\s*\{[^}]*\}\s*")


def embedded_css() -> str:
    """Font faces (fonts embedded) and tokens as one CSS text, for single-file pages. It
    holds no address of any other file or host, and none of the About page's own
    fonts (ABOUT_PAGE_FONTS)."""
    faces = _FACE_RE.sub(lambda m: "" if any(f'"{family}"' in m.group(0) for family in ABOUT_PAGE_FONTS)
                         else m.group(0), font_faces_css(embed=True))
    return faces.rstrip() + "\n\n" + tokens_css()


def logo_svg(name: str) -> str:
    """The SVG text of a logo (a key of LOGOS other than favicon-ico), for inlining."""
    if not LOGOS[name].endswith(".svg"):
        raise ValueError(f"{name} is not an SVG logo")
    return (LOGO_DIR / LOGOS[name]).read_text(encoding="utf-8")


def logo_data_uri(name: str) -> str:
    """A logo as a data: address, e.g. for an <img> or a favicon link in a single file."""
    return data_uri(LOGO_DIR / LOGOS[name])
