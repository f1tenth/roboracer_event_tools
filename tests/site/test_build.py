"""The site builder end to end: the IROS example against the frozen reference, the
starter, minimal writes, stale files, and addresses that work from disk."""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from event_tools import brand
from event_tools.event.load import new_event
from event_tools.site import context as ctx_mod
from event_tools.site.build import MARKER, build

TOOLKIT_PAGES = [
    "index.html", "timeline.html", "race_schedule.html", "race_resources.html",
    "roboracer_resources.html", "registration.html", "results.html", "photos.html",
    "rules.html", "multi_car_sim.html",
]
ROOT_ADDRESS = re.compile(r'''\b(?:href|src|poster|data-full|data-download|data-poster)\s*=\s*["']/''')


def _all_files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


# ---------------------------------------------------------------------------
# The example against the reference
# ---------------------------------------------------------------------------

def test_example_matches_reference(built_example, reference_compare):
    out, _ = built_example
    results = reference_compare.compare_site(out)
    problems = [f"{r.page}: {p}" for r in results for p in r.problems]
    assert not problems, "\n".join(problems)
    assert len(results) == 12


def test_example_has_every_reference_file(built_example, reference_compare):
    out, _ = built_example
    assert reference_compare.missing_files(out, reference_compare.REFERENCE) == []


def test_example_has_no_broken_local_addresses(built_example, reference_compare):
    out, _ = built_example
    assert reference_compare.broken_local_addresses(out) == []


def test_example_report(built_example):
    out, report = built_example
    assert report.out_dir == out.resolve()
    assert report.pages == sorted(TOOLKIT_PAGES + ["competition_rules.html", "faq.html", "bracket.html"])
    assert report.removed == 0 and report.unchanged == 0
    assert report.written == len(_all_files(out))
    assert report.warnings == []


def test_example_static_files(built_example):
    out, _ = built_example
    assert (out / ".nojekyll").read_text() == ""
    assert (out / "CNAME").read_text() == "iros2026-race.roboracer.ai"
    assert (out / MARKER).is_file()
    for rel in ("favicon.ico", "assets/css/site.css", "assets/css/gallery.css", "assets/js/site.js",
                "assets/js/gallery.js", "assets/roboracer/roboracer_fpv.mp4", "images/banner.jpg",
                "images/IROS.png", "maps/IROS2026.yaml", "images/gallery/thumbs/RoboRacer_IROS_001.jpg"):
        assert (out / rel).is_file(), rel
    # The brand layer, copied whole under assets/brand/
    for rel in brand.published_files():
        assert (out / ctx_mod.BRAND_HREF / rel).read_bytes() == (brand.BRAND_DIR / rel).read_bytes(), rel
    assert (out / "favicon.ico").read_bytes() == (brand.LOGO_DIR / "favicon.ico").read_bytes()
    for unpublished in ("event.json", "teams.json", "schedule.csv", "pages", "tracks", "private"):
        assert not (out / unpublished).exists(), unpublished
    hero = BeautifulSoup((out / "index.html").read_text(encoding="utf-8"), "html.parser").select_one(".hero__photo")
    assert hero["src"] == ctx_mod.HERO_POSTER and hero["alt"] == "" and (out / ctx_mod.HERO_POSTER).is_file()
    for rel in ("assets/js/hero.js", "assets/roboracer/car.webp"):
        assert (out / rel).is_file(), rel


# Files and words of the HTML5 UP theme that the restyle removed (docs/design.md, "The brand layer").
REMOVED_THEME = ("assets/css/main.css", "assets/css/noscript.css", "assets/css/fontawesome-all.min.css",
                 "assets/images/overlay.png", "assets/webfonts", "assets/js/jquery.min.js",
                 "assets/js/jquery.scrollex.min.js", "assets/js/jquery.scrolly.min.js",
                 "assets/js/browser.min.js", "assets/js/breakpoints.min.js", "assets/js/util.js",
                 "assets/js/main.js", "LICENSE.txt")
THEME_WORDS = re.compile(r"html5up|HTML5 UP|Massively|jquery|fontawesome|font-awesome|fa-solid|fa-brands|"
                         r"webfonts/|overlay\.png|noscript\.css|main\.css|fonts\.googleapis|"
                         r"fonts\.gstatic|is-preload|scrolly", re.I)


def test_nothing_of_the_removed_theme_remains(built_example, built_starter):
    for rel in REMOVED_THEME:
        assert not (ctx_mod.STATIC_DIR / rel).exists(), rel
    for out, _ in (built_example, built_starter):
        for rel in REMOVED_THEME:
            assert not (out / rel).exists(), rel
        for path in out.rglob("*"):
            if path.suffix in (".html", ".css", ".js", ".svg") and path.name != BRACKET_PAGE:
                found = THEME_WORDS.search(path.read_text(encoding="utf-8"))
                assert found is None, f"{path.relative_to(out)}: {found.group(0) if found else ''}"
    for path in ctx_mod.TEMPLATES_DIR.iterdir():
        assert THEME_WORDS.search(path.read_text(encoding="utf-8")) is None, path.name


# An address on another host: a scheme with //, or a protocol-relative //host.
OUTSIDE = re.compile(r"(?:\b[a-z][a-z0-9+.-]*:)?//([A-Za-z0-9.-]+\.[A-Za-z]{2,})", re.I)
# XML namespaces name a vocabulary; nothing is fetched from them.
NAMESPACE_HOSTS = {"www.w3.org"}
# The bracket package's own full-screen page. Its inline viewer script spells Google's
# sheet addresses (it turns a share link into the CSV address), so the page is checked by
# its own test, test_bracket_page_fetches_nothing_from_another_host.
BRACKET_PAGE = "bracket.html"


def _content_links(soup: BeautifulSoup) -> set[str]:
    """Addresses of real links and media in the page's content (the marked parts),
    and the community links of the footer."""
    found = set()
    for region in soup.select('[data-compare="content"], .site-footer, .hero'):
        for el in region.find_all(True):
            for attr in ("href", "src", "poster", "data-full", "data-download", "data-poster"):
                if el.get(attr):
                    found.add(el[attr])
    return found


def test_no_file_refers_to_another_host(built_example, built_starter):
    """No built HTML, CSS, JS or SVG file refers to another host, except real links in the
    page content (and the footer's community links): fonts, icons, scripts and styles
    are all local."""
    for out, _ in (built_example, built_starter):
        for path in sorted(out.rglob("*")):
            if path.suffix not in (".html", ".css", ".js", ".svg") or path.name == BRACKET_PAGE:
                continue
            text = path.read_text(encoding="utf-8")
            allowed = set()
            if path.suffix == ".html":
                soup = BeautifulSoup(text, "html.parser")
                # The Results page's block from the bracket package reads the event's
                # published results sheet when it has one: data of the event, checked
                # with the bracket package (tests/bracket).
                for block in soup.select("div.rrb-block"):
                    block.decompose()
                allowed = _content_links(soup)
                # Nothing in <head> nor any script or stylesheet comes from elsewhere.
                for el in soup.select("head [href], head [src], script[src], link[href]"):
                    address = el.get("href") or el.get("src")
                    assert not OUTSIDE.match(address), f"{path.name}: {address}"
                for el in soup.find_all(["script", "style"]):
                    assert not OUTSIDE.search(el.get_text()), f"{path.name}: <{el.name}> refers elsewhere"
                text = " ".join(str(el) for el in soup.select("head, script, style"))
                text += " " + " ".join(f'{k}="{v}"' for el in soup.find_all(True) for k, v in el.attrs.items()
                                       if isinstance(v, str) and v not in allowed)
            for m in OUTSIDE.finditer(text):
                assert m.group(1).lower() in NAMESPACE_HOSTS, f"{path.relative_to(out)}: {m.group(0)}"


def test_bracket_page_fetches_nothing_from_another_host(built_example):
    """The site's bracket.html links the site's own copy of the brand files."""
    soup = BeautifulSoup((built_example[0] / BRACKET_PAGE).read_text(encoding="utf-8"), "html.parser")
    for el in soup.select("link[href], script[src]"):
        address = el.get("href") or el.get("src")
        assert not OUTSIDE.match(address), address
    for el in soup.find_all("style"):
        assert not OUTSIDE.search(el.get_text())


def test_every_page_marks_its_main_content(built_example, built_starter):
    for out, report in (built_example, built_starter):
        for name in report.pages:
            if name == "bracket.html":
                continue  # the bracket package's own full-screen page
            soup = BeautifulSoup((out / name).read_text(encoding="utf-8"), "html.parser")
            marked = soup.select('[data-compare="content"]')
            assert marked, name
            if name != "index.html":
                assert [el.name for el in marked] == ["main"] and marked[0]["id"] == "content", name
            # The navigation, title band and footer are never part of the content.
            for el in marked:
                assert el.find_parent(["header", "footer", "nav"]) is None, name
                assert not el.select(".site-bar, .site-footer, .crumbs"), name
            assert soup.select_one('a.skip-link[href="#content"]') is not None, name
            assert soup.find(id="content") is not None, name


def test_home_hero(built_example, built_starter):
    soup = BeautifulSoup((built_example[0] / "index.html").read_text(encoding="utf-8"), "html.parser")
    hero = soup.select_one("main section.hero")
    title = hero.select_one('h2[data-compare="content"]')
    assert title.get_text() == "31st RoboRacer Autonomous Racing Competition"
    text = " ".join(hero.get_text(" ").split())
    for words in ("31st", "IROS 2026", "IEEE/RSJ International Conference on Intelligent Robots and Systems",
                  "September 27th - 30th 2026", "David L. Lawrence Convention Center",
                  "Pittsburgh, PA, United States"):
        assert words in text, words
    assert hero.select_one('a[href="https://www.pittsburghcc.com/"]').get_text() == "David L. Lawrence Convention Center"
    assert hero.select_one("a.hero__logo img")["src"] == "images/IROS.png"
    assert 1 <= len(hero.select(".hero__actions a.button")) <= 2
    assert len(hero.select("a.button--primary")) == 1
    # The starter: no logo, its own placeholders, the base photo
    soup = BeautifulSoup((built_starter[0] / "index.html").read_text(encoding="utf-8"), "html.parser")
    hero = soup.select_one("main section.hero")
    text = " ".join(hero.get_text(" ").split())
    assert "Nth RoboRacer Autonomous Racing Competition" in text and "CONF 2027" in text
    assert "Venue Name, City, Country" in text and "Month Day - Day 2027" in text
    assert hero.select_one(".hero__photo")["src"] == ctx_mod.HERO_POSTER
    assert hero.select_one(".hero__logo") is None
    assert hero.select_one('a.hero__roboracer[href="https://roboracer.ai/"] img')["src"] == ctx_mod.ASSETS["stacked_logo"]


def test_pages_only_use_brand_colours_and_fonts():
    """The site's stylesheets take every colour and font from the brand tokens."""
    for name in ("site.css", "gallery.css"):
        css = (ctx_mod.STATIC_DIR / "assets" / "css" / name).read_text(encoding="utf-8")
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css), name
        assert not re.search(r"\b(?:rgba?|hsla?|oklch|color-mix)\(", css), name
        assert not re.search(r"font-family:(?!\s*(?:var\(|inherit))", css), name
        for colour_word in ("white", "black", "red", "gray", "grey"):
            assert not re.search(rf":\s*{colour_word}\b", css), (name, colour_word)
    for path in ctx_mod.TEMPLATES_DIR.iterdir():
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"#[0-9a-fA-F]{6}\b|style=", text), path.name


def test_numbered_headings_stylesheet(built_example):
    out, _ = built_example
    css = (out / ctx_mod.NUMBERING_CSS).read_text(encoding="utf-8")
    # style.css numbers from h2; on the site the first numbered level is h3.
    assert 'h3::before {\n  counter-increment: h3;' in css
    assert 'content: counter(h3) "." counter(h4) ". ";' in css
    assert "h1" not in css
    for page, numbered in (("rules.html", True), ("competition_rules.html", True), ("faq.html", False),
                           ("index.html", False)):
        html = (out / page).read_text(encoding="utf-8")
        assert (ctx_mod.NUMBERING_CSS in html) is numbered, page


def test_heading_levels_of_rules(built_example):
    out, _ = built_example
    html = (out / "rules.html").read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")
    assert soup.select_one("header.page-head h2").get_text() == "RoboRacer Rules"
    assert [h.get_text() for h in soup.select("main .prose :is(h1, h2, h3)") if "RoboRacer Rules" in h.get_text()] == []
    assert '<h3 id="general">General</h3>' in html
    assert '<h4 id="vehicle-parameters">Vehicle parameters</h4>' in html
    assert '<h5 id="dead-ends">Dead-ends</h5>' in html


def test_rules_version_from_submodule(built_example):
    out, _ = built_example
    try:
        version = subprocess.run(["git", "-C", str(ctx_mod.RULES_DIR), "rev-parse", "--short=8", "HEAD"],
                                 capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git or the rules checkout is not available")
    assert f"<i>Version: {version}</i>" in (out / "rules.html").read_text(encoding="utf-8")


def test_rules_version_missing_is_a_warning(tmp_path, monkeypatch, example_dir):
    # The rules files without their git checkout, as in a downloaded copy of the toolkit.
    copy = tmp_path / "rules-without-git"
    copy.mkdir()
    for name in (ctx_mod.RULES_TEXT, ctx_mod.RULES_STYLESHEET):
        shutil.copy(ctx_mod.RULES_DIR / name, copy / name)
    monkeypatch.setattr(ctx_mod, "RULES_DIR", copy)
    report = build(example_dir, tmp_path / "out")
    assert any("rules submodule is not checked out" in w for w in report.warnings)
    rules = (tmp_path / "out" / "rules.html").read_text(encoding="utf-8")
    assert "<i>Version:" not in rules and 'id="general"' in rules


# ---------------------------------------------------------------------------
# Addresses
# ---------------------------------------------------------------------------

def test_no_address_starts_with_slash(built_example, built_starter):
    for out, _ in (built_example, built_starter):
        for page in out.glob("*.html"):
            text = page.read_text(encoding="utf-8")
            assert not ROOT_ADDRESS.search(text), page.name
        for css in (out / "assets" / "css").glob("*.css"):
            assert not re.search(r"url\(\s*[\"']?/(?!/)", css.read_text(encoding="utf-8")), css.name


def test_root_address_in_event_page_is_reported(tmp_path):
    event = new_event(tmp_path / "event")
    (event / "pages" / "extra.md").write_text("---\ntitle: Extra\n---\n\nSee [the rules](/rules.html).\n",
                                              encoding="utf-8")
    report = build(event, tmp_path / "out")
    assert any(w.startswith("extra.html: the address /rules.html") for w in report.warnings)


# ---------------------------------------------------------------------------
# The starter
# ---------------------------------------------------------------------------

def test_starter_builds_without_warnings(built_starter, reference_compare):
    out, report = built_starter
    assert report.warnings == []
    assert report.pages == sorted(TOOLKIT_PAGES + ["competition_rules.html", "faq.html"])
    assert not (out / "bracket.html").exists()
    assert not (out / "CNAME").exists()
    assert reference_compare.broken_local_addresses(out) == []


def test_starter_pages_are_neutral(built_starter):
    out, _ = built_starter
    index = (out / "index.html").read_text(encoding="utf-8")
    assert "Nth RoboRacer Autonomous Racing Competition" in index
    assert "Sponsored By" not in index and "Organizers:" not in index and 'class="image main"' not in index
    assert "Results will be posted after the competition." in (out / "results.html").read_text(encoding="utf-8")
    assert "Photos and videos will be posted here after the event." in (out / "photos.html").read_text(encoding="utf-8")
    assert "The schedule will be posted here." in (out / "race_schedule.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Minimal writes and stale files
# ---------------------------------------------------------------------------

def test_second_build_writes_nothing(tmp_path, example_dir):
    out = tmp_path / "docs"
    first = build(example_dir, out)
    before = {p: p.stat().st_mtime_ns for p in out.rglob("*") if p.is_file()}
    second = build(example_dir, out)
    assert (second.written, second.removed) == (0, 0)
    assert second.unchanged == first.written
    assert {p: p.stat().st_mtime_ns for p in out.rglob("*") if p.is_file()} == before


def test_changed_file_is_rewritten(tmp_path, example_dir):
    out = tmp_path / "docs"
    build(example_dir, out)
    (out / "timeline.html").write_text("edited by hand", encoding="utf-8")
    report = build(example_dir, out)
    assert report.written == 1
    assert "Registration Opens" in (out / "timeline.html").read_text(encoding="utf-8")


def test_stale_file_removed_with_marker(tmp_path, example_dir):
    out = tmp_path / "docs"
    build(example_dir, out)
    (out / "old_page.html").write_text("stale", encoding="utf-8")
    (out / "images" / "old").mkdir()
    (out / "images" / "old" / "photo.jpg").write_bytes(b"x")
    report = build(example_dir, out)
    assert report.removed == 2 and report.written == 0
    assert not (out / "old_page.html").exists()
    assert not (out / "images" / "old").exists()
    assert report.warnings == []


def test_git_folder_in_output_is_left_alone(tmp_path, example_dir):
    out = tmp_path / "docs"
    build(example_dir, out)
    (out / ".git").mkdir()
    (out / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    report = build(example_dir, out)
    assert report.removed == 0 and (out / ".git" / "HEAD").is_file()


def test_symlink_in_output_is_replaced_not_followed(tmp_path, example_dir):
    out = tmp_path / "docs"
    build(example_dir, out)
    outside = tmp_path / "outside.html"
    outside.write_text("outside", encoding="utf-8")
    (out / "index.html").unlink()
    (out / "index.html").symlink_to(outside)
    build(example_dir, out)
    assert outside.read_text(encoding="utf-8") == "outside"
    assert not (out / "index.html").is_symlink()


def test_output_folder_must_not_hold_the_event(tmp_path):
    event = new_event(tmp_path / "event")
    with pytest.raises(ValueError):
        build(event, event)
    with pytest.raises(ValueError):
        build(event, tmp_path)
    with pytest.raises(ValueError):
        build(event, event / "images" / "site")
    assert not (event / "index.html").exists()


def test_default_output_is_docs(tmp_path):
    event = new_event(tmp_path / "event")
    report = build(event)
    assert report.out_dir == (event / "docs").resolve()
    assert (event / "docs" / "index.html").is_file()


# ---------------------------------------------------------------------------
# Event content
# ---------------------------------------------------------------------------

def test_unknown_placeholder_is_kept_with_a_warning(tmp_path):
    event = new_event(tmp_path / "event")
    (event / "pages" / "extra.md").write_text(
        "---\ntitle: Extra\n---\n\n{{ conference }} and {{ nope }}.\n", encoding="utf-8")
    report = build(event, tmp_path / "out")
    assert any("pages/extra.md: unknown placeholder {{ nope }}" in w for w in report.warnings)
    assert "CONF 2027 and {{ nope }}." in (tmp_path / "out" / "extra.html").read_text(encoding="utf-8")


def test_page_named_like_a_toolkit_page_is_skipped(tmp_path):
    event = new_event(tmp_path / "event")
    (event / "pages" / "rules.md").write_text("---\ntitle: Mine\n---\n\nNot the rules.\n", encoding="utf-8")
    report = build(event, tmp_path / "out")
    assert any(w.startswith("pages/rules.md:") for w in report.warnings)
    assert "Not the rules." not in (tmp_path / "out" / "rules.html").read_text(encoding="utf-8")


def test_extra_event_page_is_built_and_listed(tmp_path):
    event = new_event(tmp_path / "event")
    (event / "pages" / "travel.md").write_text(
        "---\ntitle: Travel and Visas\nshort_title: Travel\n---\n\n# Getting there\n\nBy train.\n",
        encoding="utf-8")
    report = build(event, tmp_path / "out")
    assert "travel.html" in report.pages
    html = (tmp_path / "out" / "travel.html").read_text(encoding="utf-8")
    assert "<title>RoboRacer CONF 2027 | Travel</title>" in html
    assert '<h3 id="getting-there">Getting there</h3>' in html
    resources = (tmp_path / "out" / "race_resources.html").read_text(encoding="utf-8")
    assert '<a href="travel.html">Travel</a>' in resources


def test_build_leaves_the_toolkit_untouched(example_dir, tmp_path):
    before = {p: p.stat().st_mtime_ns for p in example_dir.rglob("*") if p.is_file()}
    build(example_dir, tmp_path / "out")
    assert {p: p.stat().st_mtime_ns for p in example_dir.rglob("*") if p.is_file()} == before
    assert not (example_dir / "docs").exists()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(url: str) -> str | None:
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return r.read().decode("utf-8")
    except OSError:
        return None


def test_serve_previews_and_rebuilds_on_change(tmp_path):
    event = new_event(tmp_path / "event")
    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir()
    port = _free_port()
    url = f"http://127.0.0.1:{port}/faq.html"
    code = f"from event_tools.site.build import serve; serve({str(event)!r}, {port}, False)"
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=dict(os.environ, TMPDIR=str(tmpdir)))
    try:
        deadline = time.monotonic() + 20
        page = None
        while page is None and time.monotonic() < deadline:
            time.sleep(0.2)
            page = _get(url)
        assert page is not None and "Frequently Asked Questions" in page
        faq = event / "pages" / "faq.md"
        faq.write_text(faq.read_text(encoding="utf-8") + "\nA brand new answer.\n", encoding="utf-8")
        while time.monotonic() < deadline and "A brand new answer." not in (_get(url) or ""):
            time.sleep(0.2)
        assert "A brand new answer." in (_get(url) or "")
    finally:
        proc.terminate()
        proc.wait(timeout=10)
    assert not (event / "docs").exists()  # the preview never writes into the event
    assert list(tmpdir.iterdir()) == []   # nor leaves its temporary folders behind


def test_rebuild_after_change_writes_only_that_page(tmp_path):
    event = new_event(tmp_path / "event")
    out = tmp_path / "out"
    build(event, out)
    faq = event / "pages" / "faq.md"
    faq.write_text(faq.read_text(encoding="utf-8") + "\nOne more answer.\n", encoding="utf-8")
    report = build(event, out)
    assert report.written == 1 and "One more answer." in (out / "faq.html").read_text(encoding="utf-8")
    shutil.rmtree(out)
