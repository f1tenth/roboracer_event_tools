"""Compare a site built by `event-tools build` with the frozen reference.

The reference in tests/reference/iros2026/ is the IROS 2026 site as Jekyll built it
from the old repository, frozen once. The Python site builder has to reproduce it,
apart from these intended differences (docs/design.md, "Intended differences from the
former site"):

1. File addresses: `event/images/...` is now `images/...`, `event/maps/...` is
   `maps/...`, `images/Roboracer/...` is `assets/roboracer/...`, and addresses are
   relative instead of starting with `/`.
2. The Results page: the hand-written standings table is replaced by the bracket and
   standings drawn in the browser. The table is removed from the reference, and
   anything in the built page marked `data-compare="skip"` is removed from the build.
   The "Final Standings" heading and the paragraph under it stay static and must match.
3. The home page's navigation and footer come from the shared layout.
4. List items with nested lists gain a paragraph wrapper.
5. Character escaping may be spelled differently.
6. Navigation, home-page hero and footer follow roboracer.ai's design (docs/design.md,
   "The brand layer"). A built page marks its main content with `data-compare="content"`
   (one element or several); only that is compared, against the reference page's
   `#main` without its copyright line. A page with no such mark is compared whole.
7. Letter case. The old theme set headings, buttons and the navigation in capitals
   with CSS, so the case written in the source ("Roboracer AUTONOMOUS Racing") was
   never seen. The new design shows text as written and follows roboracer.ai's
   spelling ("RoboRacer Autonomous Racing"). Words, heading texts and the title are
   compared without regard to case; heading anchors and addresses still exactly.
8. On the home page the conference logo moved from below the race description into
   the hero, which is outside the compared content.
9. Corrections of typos in the toolkit's own text, listed in CORRECTIONS.
10. The home page follows the IV 2027 race site's About page: a short introduction and
    a picture of the car (marked `data-compare="skip"`) take the place of the long
    introduction and the FPV clip, and the section headings lose their colons
    ("Organizers", "Sponsored by").

What is compared, page by page: the title, the visible words, the headings (level,
anchor id, text) and the links and media addresses, in document order.

Usage:
    uv run python tests/reference/compare.py <built site folder> [--page NAME] [-v]

Exit status is 0 only when every page matches and every local address in the built
pages points at a file that exists.
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from bs4 import BeautifulSoup, NavigableString, Tag

REFERENCE = Path(__file__).parent / "iros2026"

# Elements that end a word: text on either side is never glued together.
BLOCK = {
    "address", "article", "aside", "blockquote", "body", "br", "center", "dd", "div",
    "dl", "dt", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5",
    "h6", "head", "header", "hr", "html", "li", "main", "nav", "ol", "p", "pre",
    "section", "table", "tbody", "td", "tfoot", "th", "thead", "title", "tr", "ul",
    "video", "left",
}
HIDDEN = {"script", "style", "noscript", "template"}
# Attributes whose addresses are part of the page's content.
ADDRESS_ATTRS = {
    "a": ("href", "data-full", "data-download", "data-poster"),
    "img": ("src",),
    "video": ("src", "poster"),
    "source": ("src",),
    "iframe": ("src",),
}
# Reference address prefix -> address in a site built by the toolkit.
MOVED = (
    ("event/images/", "images/"),
    ("event/maps/", "maps/"),
    ("images/Roboracer/", "assets/roboracer/"),
)
# Files of the reference site that the new site intentionally does not publish.
# The composed banner (photo with logos baked in) is replaced by a plain hero photo,
# images/banner.jpg or .png, with the logos as page elements (docs/design.md, "The brand layer").
DROPPED = {"images/banner.png"}
# Typos in the old site's own text, corrected in the toolkit: page -> [(old words, new words)].
CORRECTIONS = {
    "registration.html": [("build an roboracer car", "build a roboracer car")],
}


@dataclass
class PageResult:
    page: str
    problems: list[str] = field(default_factory=list)
    words: int = 0

    @property
    def ok(self) -> bool:
        return not self.problems


def parse(path: Path) -> BeautifulSoup:
    return BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")


def strip_reference(soup: BeautifulSoup, page: str) -> None:
    """Remove from the reference what the new site intentionally renders differently."""
    if page == "index.html":
        for link in soup.select("a.image.main"):  # the conference logo (intended difference 8)
            link.decompose()
        # The introduction and the clip beside it (intended difference 10)
        for p in soup.select("#main header.major left > p"):
            if "semi-regular competition" in p.get_text():
                p.find_parent("left").decompose()
                break
        for video in soup.select("#main header.major center > video"):
            video.find_parent("center").decompose()
        for h in soup.select("#main h2"):
            text = h.get_text().strip()
            if text in ("Organizers:", "Sponsored By:"):
                h.string = text.rstrip(":")
    if page == "results.html":
        for table in soup.select("table.results-table"):
            wrapper = table.find_parent("div", class_="table-wrapper")
            (wrapper or table).decompose()


def strip_built(soup: BeautifulSoup) -> None:
    for el in soup.select('[data-compare="skip"]'):
        el.decompose()


def content_regions(ref: BeautifulSoup, new: BeautifulSoup) -> tuple[BeautifulSoup, BeautifulSoup]:
    """Narrow both pages to their main content when the built page marks it."""
    marked = [el for el in new.select('[data-compare="content"]')
              if not el.find_parent(attrs={"data-compare": "content"})]
    if not marked:
        return ref, new
    main = ref.select_one("#main")
    if main is None:
        return ref, new
    for el in main.select("#copyright"):
        el.decompose()
    built = BeautifulSoup("", "html.parser")
    for el in marked:
        built.append(el.extract())
    return BeautifulSoup(str(main), "html.parser"), built


def visible_words(soup: BeautifulSoup) -> list[str]:
    """Visible text as words. Inline markup never splits a word; block markup always does."""
    parts: list[str] = []

    def walk(node) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                if type(child) is NavigableString:  # skip comments, doctype, CDATA
                    parts.append(str(child))
            elif isinstance(child, Tag):
                if child.name in HIDDEN:
                    continue
                block = child.name in BLOCK
                if block:
                    parts.append(" ")
                walk(child)
                if block:
                    parts.append(" ")

    walk(soup)
    return re.sub(r"\s+", " ", "".join(parts)).strip().split(" ")


def headings(soup: BeautifulSoup) -> list[tuple[str, str, str]]:
    out = []
    for h in soup.find_all(re.compile(r"^h[1-6]$")):
        text = re.sub(r"\s+", " ", h.get_text(" ")).strip().casefold()
        out.append((h.name, h.get("id") or "", text))
    return out


def canonical(address: str, *, reference: bool) -> str:
    """Bring an address to the spelling a toolkit-built site uses."""
    a = address.strip()
    if re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|#)", a, flags=re.I):
        return a  # external link, mailto:, or an anchor on the same page
    a, _, fragment = a.partition("#")
    a = a.partition("?")[0]
    a = unquote(a)
    while a.startswith("./"):
        a = a[2:]
    if reference:
        a = a.lstrip("/")
        for old, new in MOVED:
            if a.startswith(old):
                a = new + a[len(old):]
                break
    if a == "":
        a = "index.html" if reference or not fragment else ""
    return a + ("#" + fragment if fragment else "")


def addresses(soup: BeautifulSoup, *, reference: bool) -> list[str]:
    out = []
    for el in soup.find_all(list(ADDRESS_ATTRS)):
        for attr in ADDRESS_ATTRS[el.name]:
            value = el.get(attr)
            if value:
                out.append(canonical(value, reference=reference))
    return out


def sequence_problems(label: str, expected: list, actual: list, limit: int) -> list[str]:
    if expected == actual:
        return []
    matcher = difflib.SequenceMatcher(None, expected, actual, autojunk=False)
    lines = []
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            continue
        show = lambda items: " ".join(str(x) for x in items)[:160] or "(nothing)"
        lines.append(f"    reference: {show(expected[i1:i2])}\n    built:     {show(actual[j1:j2])}")
    head = f"{label}: {len(lines)} place(s) differ"
    extra = [f"    ... {len(lines) - limit} more"] if len(lines) > limit else []
    return [head] + lines[:limit] + extra


def compare_page(built: Path, reference: Path, limit: int = 8) -> PageResult:
    result = PageResult(reference.name)
    if not built.exists():
        result.problems.append("page is missing from the built site")
        return result
    ref, new = parse(reference), parse(built)
    strip_reference(ref, reference.name)
    strip_built(new)

    ref_title = ref.title.get_text().strip() if ref.title else ""
    new_title = new.title.get_text().strip() if new.title else ""
    if ref_title.casefold() != new_title.casefold():
        result.problems.append(f"title: reference {ref_title!r}, built {new_title!r}")

    ref, new = content_regions(ref, new)
    ref_text = " ".join(w.casefold() for w in visible_words(ref))
    for old_words, new_words in CORRECTIONS.get(reference.name, ()):
        ref_text = ref_text.replace(old_words, new_words)
    ref_words = ref_text.split(" ")
    new_words = [w.casefold() for w in visible_words(new)]
    result.words = len(ref_words)
    result.problems += sequence_problems("words", ref_words, new_words, limit)
    result.problems += sequence_problems("headings", headings(ref), headings(new), limit)
    result.problems += sequence_problems(
        "links and media", addresses(ref, reference=True), addresses(new, reference=False), limit
    )
    return result


def missing_files(built_dir: Path, reference_dir: Path) -> list[str]:
    """Event images and maps, and Roboracer media, that the reference site had and the build lacks."""
    listing = reference_dir / "files.txt"
    if not listing.exists():
        return []
    missing = []
    for line in listing.read_text(encoding="utf-8").splitlines():
        for old, new in MOVED:
            if line.startswith(old):
                target = new + line[len(old):]
                if target not in DROPPED and not (built_dir / target).exists():
                    missing.append(target)
    return missing


def broken_local_addresses(built_dir: Path) -> list[str]:
    """Local addresses in the built pages that do not point at an existing file."""
    broken = []
    for page in sorted(built_dir.glob("*.html")):
        soup = parse(page)
        tags = soup.find_all(["a", "img", "video", "source", "link", "script", "iframe"])
        for el in tags:
            for attr in ("href", "src", "poster"):
                value = el.get(attr)
                if not value or re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|#)", value, flags=re.I):
                    continue
                if value.startswith("/"):
                    broken.append(f"{page.name}: {value} (starts with /, must be relative)")
                    continue
                target = unquote(value.partition("#")[0].partition("?")[0])
                if target and not (built_dir / target).exists():
                    broken.append(f"{page.name}: {value}")
    return sorted(set(broken))


def compare_site(built_dir: Path, reference_dir: Path = REFERENCE, pages: list[str] | None = None) -> list[PageResult]:
    names = pages or sorted(p.name for p in reference_dir.glob("*.html"))
    return [compare_page(built_dir / name, reference_dir / name) for name in names]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("built", type=Path, help="folder holding the built site")
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--page", action="append", help="compare only this page (repeatable)")
    parser.add_argument("-v", "--verbose", action="store_true", help="list every difference")
    args = parser.parse_args(argv)

    failed = False
    for result in compare_site(args.built, args.reference, args.page):
        if result.ok:
            print(f"ok    {result.page}  ({result.words} words)")
            continue
        failed = True
        print(f"DIFF  {result.page}")
        for line in result.problems if args.verbose else result.problems[:12]:
            print("  " + line)

    if not args.page:
        missing = missing_files(args.built, args.reference)
        broken = broken_local_addresses(args.built)
        for label, items in (("files missing from the build", missing), ("broken local addresses", broken)):
            if items:
                failed = True
                print(f"DIFF  {label}: {len(items)}")
                for item in items if args.verbose else items[:10]:
                    print("  " + item)
            else:
                print(f"ok    no {label}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
