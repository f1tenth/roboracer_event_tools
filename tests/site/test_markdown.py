"""Markdown as the site renders it: kramdown-style heading ids, offsets, the contents
list and typography."""

from __future__ import annotations

from collections import Counter

from bs4 import BeautifulSoup

from event_tools.site import markdown as md


def soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


# ---------------------------------------------------------------------------
# Heading ids
# ---------------------------------------------------------------------------

def test_heading_id_spelling():
    c = Counter()
    assert md.heading_id("Q: How much will IROS's discounted registration cost?", c) == \
        "q-how-much-will-iross-discounted-registration-cost"
    assert md.heading_id("Q: Where can I get more information/ask questions?", c) == \
        "q-where-can-i-get-more-informationask-questions"
    assert md.heading_id("In-Person competition", c) == "in-person-competition"
    assert md.heading_id("Single Cup + Final Four", c) == "single-cup--final-four"
    assert md.heading_id("Café über_alles", c) == "café-über_alles"


def test_repeated_headings_get_numbered_ids():
    html = md.render("## Evaluation\n\ntext\n\n## Evaluation\n\n## Evaluation\n")
    ids = [h["id"] for h in soup(html).find_all("h2")]
    assert ids == ["evaluation", "evaluation-1", "evaluation-2"]


def test_ids_use_the_raw_heading_text():
    # kramdown spells the id from the source text, before typography and links.
    html = md.render('# The "best" [link](x.html) -- yes\n')
    h = soup(html).h1
    assert h["id"] == "the-best-linkxhtml----yes"
    assert h.a["href"] == "x.html"


def test_each_render_counts_ids_afresh():
    assert soup(md.render("# A\n")).h1["id"] == "a"
    assert soup(md.render("# A\n")).h1["id"] == "a"


# ---------------------------------------------------------------------------
# Offsets
# ---------------------------------------------------------------------------

def test_heading_offset():
    html = md.render("# One\n\n## Two\n\n### Three\n", offset=2)
    assert [h.name for h in soup(html).find_all(["h1", "h2", "h3", "h4", "h5", "h6"])] == ["h3", "h4", "h5"]
    assert "<h3 id=\"one\">One</h3>" in html


def test_offset_is_capped_at_six():
    html = md.render("##### Five\n\n###### Six\n", offset=2)
    assert [h.name for h in soup(html).find_all(["h5", "h6"])] == ["h6", "h6"]


def test_no_offset_by_default():
    assert soup(md.render("## Two\n")).h2 is not None


def test_raw_html_headings_are_not_shifted():
    html = md.render("<h3>Build</h3>\n\n# Markdown\n", offset=2)
    assert "<h3>Build</h3>" in html and '<h3 id="markdown">Markdown</h3>' in html


# ---------------------------------------------------------------------------
# Contents list
# ---------------------------------------------------------------------------

TOC_TEXT = """\
[[toc]]

# General

## Q: Who can join?

## Q: What's the [fee](fees.html)?

### Detail

# In-Person competition

## Q: Who can join?
"""


def test_contents_list_like_kramdown():
    html = md.render(TOC_TEXT, offset=2, toc=True)
    s = soup(html)
    toc = s.find("ul", id="markdown-toc")
    assert toc is not None and toc is s.find("ul")  # placed where the marker was
    top = toc.find_all("li", recursive=False)
    assert [li.a["href"] for li in top] == ["#general", "#in-person-competition"]
    assert top[0].a["id"] == "markdown-toc-general"
    second = top[0].ul.find_all("li", recursive=False)
    assert [li.a["href"] for li in second] == ["#q-who-can-join", "#q-whats-the-feefeeshtml"]
    assert second[1].ul.li.a["href"] == "#detail"
    assert top[1].ul.li.a["href"] == "#q-who-can-join-1"
    # The entry shows the heading's text with typography, links unwrapped.
    assert second[1].a.get_text() == "Q: What’s the fee?"
    assert second[1].a.find("a") is None
    assert "[[toc]]" not in html


def test_contents_list_entries_match_heading_ids():
    s = soup(md.render(TOC_TEXT, offset=2, toc=True))
    entries = [a["href"][1:] for a in s.find("ul", id="markdown-toc").find_all("a")]
    assert entries == [h["id"] for h in s.find_all(["h3", "h4", "h5"])]


def test_marker_is_dropped_without_toc():
    html = md.render(TOC_TEXT, toc=False)
    assert "[[toc]]" not in html and "markdown-toc" not in html


def test_marker_must_be_alone_on_its_line():
    html = md.render("See [[toc]] here.\n\n# A\n", toc=True)
    assert "See [[toc]] here." in html and "markdown-toc" not in html


def test_marker_in_code_is_not_a_contents_list():
    html = md.render("```\n[[toc]]\n```\n\n# A\n", toc=True)
    assert "[[toc]]" in html and "markdown-toc" not in html


# ---------------------------------------------------------------------------
# Typography and HTML
# ---------------------------------------------------------------------------

def test_typographic_quotes_and_dashes():
    html = md.render("It's \"quoted\" and 'single' -- with ... dots.\n")
    assert "It’s “quoted” and ‘single’ – with … dots." in html


def test_only_the_substitutions_kramdown_makes():
    text = "Items (a), (b), (c); C++-based; (tm) (r) (p) +- !!!! ,, and .. stay.\n"
    assert md.render(text) == f"<p>{text.strip()}</p>\n"
    assert md.render_inline("a -- b, a---b, wait... ok?....") == "a \u2013 b, a\u2014b, wait\u2026 ok?\u2026."
    assert md.render_inline("[a -- b](x.html) <https://x.org/a--b>") == (
        '<a href="x.html">a \u2013 b</a> <a href="https://x.org/a--b">https://x.org/a--b</a>')


def test_code_keeps_straight_quotes():
    html = md.render("Run `echo \"it's\"`.\n\n```\nsay \"hi\"\n```\n")
    assert "<code>echo &quot;it's&quot;</code>" in html
    assert "say &quot;hi&quot;" in html


def test_raw_html_passes_through():
    html = md.render('<center>\n<img src="images/a.png" alt="A" />\n</center>\n\n<style>\nh3 { margin: 0 }\n</style>\n')
    assert '<img src="images/a.png" alt="A" />' in html and "h3 { margin: 0 }" in html


def test_no_automatic_links():
    html = md.render("Visit www.example.com or https://example.com today.\n")
    assert "<a" not in html


def test_angle_bracket_links_and_tables():
    html = md.render("<https://roboracer.ai/>\n\n| a | b |\n|:--|:--|\n| 1 | 2 |\n")
    assert '<a href="https://roboracer.ai/">https://roboracer.ai/</a>' in html
    assert "<table>" in html and '<td style="text-align:left">1</td>' in html


def test_render_inline_has_no_paragraph():
    assert md.render_inline('A **fee** of "$300".') == "A <strong>fee</strong> of “$300”."


def test_list_items_continue_a_list():
    text = "- [Multi-car](multi_car_sim.html)\n- <details><summary>Map</summary><a href=\"maps/m.png\" download>PNG</a></details>"
    assert md.is_bullet_list(text)
    items = md.render_list_items(text)
    assert items.lstrip().startswith("<li>") and "<ul" not in items
    assert '<a href="multi_car_sim.html">Multi-car</a>' in items and 'href="maps/m.png"' in items


def test_text_that_is_not_one_list_is_rendered_whole():
    text = "A paragraph.\n\n- item\n"
    assert not md.is_bullet_list(text)
    assert md.render_list_items(text).startswith("<p>A paragraph.</p>")
    assert not md.is_bullet_list("1. ordered\n")
