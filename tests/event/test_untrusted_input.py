"""Event data that must not break or leak through the tools: unsafe addresses, stray
backticks, hidden and linked files, images outside the published folders, bracket
sheet settings, non-finite and out-of-range numbers."""

from __future__ import annotations

import json
import math
import os

import pytest

from event_tools.event import dates, load, schema
from event_tools.event.load import EventError


def errors(problems):
    return [p for p in problems if p.level == "error"]


def edit_json(path, change):
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


def found(problems, where, level="error", text=""):
    return any(p.where == where and p.level == level and text in p.message for p in problems)


# ---------------------------------------------------------------------------
# Addresses: only http, https and mailto
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("address", [
    "javascript:alert(1)", "JavaScript:alert(1)", "  javascript:alert(1)", "java\tscript:alert(1)",
    "data:text/html,<b>x</b>", "vbscript:msgbox(1)", "file:///etc/passwd",
])
def test_unsafe_address_is_an_error(starter_copy, address):
    def change(s):
        s["registration"]["form_link"] = address
        s["home"]["sponsors"] = [{"name": "S", "logo": "", "url": address}]
    edit_json(starter_copy / "event.json", change)
    problems = load.check(starter_copy)
    assert found(problems, "event.json: registration.form_link", text="http")
    assert found(problems, "event.json: home.sponsors[0].url", text="http")


@pytest.mark.parametrize("address, level", [
    ("https://example.org/a", None), ("http://example.org", None), ("mailto:a@example.org", None),
    ("forms.html", "warning"),
])
def test_safe_and_relative_addresses(starter_copy, address, level):
    edit_json(starter_copy / "event.json", lambda s: s["registration"].__setitem__("form_link", address))
    problems = [p for p in load.check(starter_copy) if p.where == "event.json: registration.form_link"]
    assert [p.level for p in problems] == ([level] if level else [])


def test_unsafe_gallery_base_url_is_an_error(example_copy):
    edit_json(example_copy / "gallery.json", lambda g: g.__setitem__("base_url", "javascript:alert(1)"))
    assert found(load.check(example_copy), "gallery.json: base_url", text="http")


def test_safe_url_helper():
    assert schema.url_scheme_problem("https://x.org") is None
    assert schema.url_scheme_problem("mailto:a@b.org") is None
    assert schema.url_scheme_problem("faq.html#x") is None
    assert schema.url_scheme_problem("//cdn.example.org/x") is None
    assert schema.url_scheme_problem(" JAVA\nSCRIPT:alert(1)")
    assert schema.url_scheme_problem("javascript:alert(1)")


# ---------------------------------------------------------------------------
# Placeholders: found on the parsed Markdown, never in code
# ---------------------------------------------------------------------------

def test_stray_backtick_does_not_hide_placeholders(starter_copy):
    faq = starter_copy / "pages" / "faq.md"
    faq.write_text(faq.read_text() + "\nA stray ` backtick, then {{ nope }}.\n\nMore text, a ` second one.\n")
    assert found(load.check(starter_copy), "pages/faq.md", text="{{ nope }}")
    assert load.markdown_placeholders("A ` stray, {{ conference }}.\n\nAnd ` another.\n") == ["conference"]


def test_code_blocks_and_spans_hide_placeholders():
    text = ("Run `{{ a }}`.\n\n    {{ indented }}\n\n```\n{{ fenced }}\n```\n\n"
            "Text {{ conference }} and <span title=\"{{ venue }}\">x</span> "
            "[mail](mailto:{{contact_email}}).\n")
    assert load.markdown_placeholders(text) == ["conference", "venue", "contact_email"]
    assert load.text_problems(text.replace("{{ conference }}", "{{ nope }}"), "p")[0].message.startswith(
        "unknown placeholder {{ nope }}")


def test_expand_is_for_plain_text(example_dir):
    ev = load.load_event(example_dir)
    assert load.expand("`{{ conference }}` <b>{{ year }}</b>", ev) == "`IROS 2026` <b>2026</b>"


def test_placeholder_in_page_title_is_checked(starter_copy):
    (starter_copy / "pages" / "travel.md").write_text("---\ntitle: {{ nope }} travel\n---\n\nText.\n")
    (starter_copy / "pages" / "visa.md").write_text("---\ntitle: Visas for {{ conference }}\n---\n\nText.\n")
    problems = load.check(starter_copy)
    assert found(problems, "pages/travel.md", text="{{ nope }}")
    assert not errors([p for p in problems if p.where == "pages/visa.md"])


# ---------------------------------------------------------------------------
# Files of pages/: hidden, not regular, linked
# ---------------------------------------------------------------------------

def test_hidden_and_irregular_page_files_are_ignored(starter_copy):
    pages = starter_copy / "pages"
    (pages / ".draft.md").write_text("---\ntitle: Draft\n---\nsecret draft\n")
    (pages / "._faq.md").write_bytes(b"\x00\x05\x16\x07Mac OS X        \xff\xfe")
    os.symlink("nobody@host.12345", pages / ".#faq.md")  # an Emacs lock file: a dangling link
    (pages / "folder.md").mkdir()
    ev = load.load_event(starter_copy)
    assert sorted(p.name for p in ev.pages) == ["competition_rules", "faq"]
    problems = load.check(starter_copy)
    assert not any(p.where.startswith("pages/.") for p in problems)
    assert errors(problems) == []


def test_linked_files_in_published_folders_are_errors(tmp_path, starter_copy):
    secret = starter_copy / "private" / "responses.csv"
    secret.parent.mkdir()
    secret.write_text("name,email\nAnn,ann@example.org\n")
    outside = tmp_path / "outside.md"
    outside.write_text("---\ntitle: Leak\n---\nleak\n")
    os.symlink("../private/responses.csv", starter_copy / "images" / "sponsor.png")
    os.symlink(str(outside), starter_copy / "pages" / "leak.md")
    (tmp_path / "maps_elsewhere").mkdir()
    os.symlink(str(tmp_path / "maps_elsewhere"), starter_copy / "maps")
    ev = load.load_event(starter_copy)
    assert "leak" not in [p.name for p in ev.pages]
    problems = load.check(starter_copy)
    assert found(problems, "images/sponsor.png", text="symbolic link")
    assert found(problems, "pages/leak.md", text="symbolic link")
    assert found(problems, "maps", text="symbolic link")


def test_linked_pages_folder_is_not_read(tmp_path, starter_copy):
    real = tmp_path / "real_pages"
    (starter_copy / "pages").rename(real)
    os.symlink(str(real), starter_copy / "pages")
    assert load.load_event(starter_copy).pages == []
    assert found(load.check(starter_copy), "pages", text="symbolic link")


# ---------------------------------------------------------------------------
# Images must be published
# ---------------------------------------------------------------------------

def test_image_outside_published_folders_is_an_error(starter_copy):
    (starter_copy / "logo.png").write_bytes(b"png")
    (starter_copy / "tracks").mkdir(exist_ok=True)
    (starter_copy / "tracks" / "a.png").write_bytes(b"png")
    def change(s):
        s["event"]["conference_logo"] = "logo.png"
        s["organizers"] = [{"name": "A", "image": "tracks/a.png"}]
    edit_json(starter_copy / "event.json", change)
    problems = load.check(starter_copy)
    assert found(problems, "event.json: event.conference_logo", text="images/")
    assert found(problems, "event.json: organizers[0].image", text="images/")


# ---------------------------------------------------------------------------
# bracket.json: results sheet settings
# ---------------------------------------------------------------------------

def test_sheet_names(example_copy):
    edit_json(example_copy / "bracket.json", lambda b: b["results_source"].__setitem__(
        "sheet_names", {"Carbonara (Turin)": "carbonara", "Fire Ball": "fireball"}))
    assert load.check(example_copy) == []
    edit_json(example_copy / "bracket.json", lambda b: b["results_source"].__setitem__(
        "sheet_names", {"Ghosts": "ghost", "": "fireball", "Num": 3}))
    problems = load.check(example_copy)
    assert found(problems, "bracket.json: results_source.sheet_names.Ghosts", text="ghost")
    assert found(problems, "bracket.json: results_source.sheet_names", text="team name")
    assert found(problems, "bracket.json: results_source.sheet_names.Num")
    edit_json(example_copy / "bracket.json",
              lambda b: b["results_source"].__setitem__("sheet_names", ["carbonara"]))
    assert found(load.check(example_copy), "bracket.json: results_source.sheet_names", text="object")


@pytest.mark.parametrize("value, ok", [(15, True), (60, True), (3600, True), (90.5, True), (14, False),
                                       (3601, False), (0, False), ("60", False), (True, False)])
def test_refresh_seconds_range(example_copy, value, ok):
    edit_json(example_copy / "bracket.json",
              lambda b: b["results_source"].__setitem__("refresh_seconds", value))
    assert found(load.check(example_copy), "bracket.json: results_source.refresh_seconds") is not ok


# ---------------------------------------------------------------------------
# Numbers: no NaN or Infinity, sensible ranges
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name, token", [("event.json", "NaN"), ("bracket.json", "Infinity"),
                                         ("teams.json", "-Infinity"), ("gallery.json", "NaN")])
def test_non_finite_json_is_refused(example_copy, name, token):
    path = example_copy / name
    text = path.read_text()
    if name == "teams.json":
        text = text.replace('"teams": [', f'"x": {token}, "teams": [', 1)
    else:
        text = text.replace("{", f'{{"x": {token},', 1)
    path.write_text(text)
    with pytest.raises(EventError) as info:
        load.load_event(example_copy)
    assert name in str(info.value) and token in str(info.value)
    problems = load.check(example_copy)
    assert found(problems, name, text=token)


def test_offsets_and_floats_have_ranges():
    s = schema.defaults()
    s["dates"]["offsets"]["qualification"] = 99999999999
    s["dates"]["offsets"]["track_setup"] = math.inf
    s["schedule"]["group_size"] = 0
    problems = schema.validate(s)
    assert any(p.where == "event.json: dates.offsets.qualification" and p.level == "error" for p in problems)
    assert any(p.where == "event.json: dates.offsets.track_setup" and "finite" in p.message for p in problems)
    assert any(p.where == "event.json: schedule.group_size" and p.level == "error" for p in problems)
    s = schema.defaults()
    s["schedule"]["group_size"] = math.nan
    assert any(p.where == "event.json: schedule.group_size" and p.level == "error" for p in schema.validate(s))
    s = schema.defaults()
    s["dates"]["offsets"]["registration_open"] = -3650
    s["dates"]["offsets"]["qualification"] = 3650
    assert errors(schema.validate(s)) == []


@pytest.mark.parametrize("settings", [
    None, [], {"dates": None}, {"dates": {"race_day": "2026-09-30", "offsets": {"q": 99999999999}}},
    {"dates": {"race_day": "9999-12-31", "offsets": {"q": 1}}},
    {"dates": {"race_day": "0001-01-01", "offsets": {"q": -1}}},
    {"dates": {"race_day": 20260930, "offsets": []}},
])
def test_computed_dates_never_raises(settings):
    result = dates.computed_dates(settings)
    assert isinstance(result, dict)
    assert isinstance(dates.date_problems(settings), list)


def test_date_problems_explain():
    ok = {"dates": {"race_day": "2026-09-30", "offsets": {"qualification": -1}}}
    assert dates.date_problems(ok) == []
    bad = {"dates": {"race_day": "2026-09-30", "offsets": {"qualification": 10**11}}}
    assert dates.computed_dates(bad) == {"race": {"date": "2026-09-30", "display": "September 30th"}}
    assert any("qualification" in p for p in dates.date_problems(bad))
    assert dates.date_problems({"dates": {"race_day": "soon"}})
