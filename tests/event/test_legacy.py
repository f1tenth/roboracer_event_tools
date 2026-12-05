"""Converter: the old site's event/ folder -> an event folder."""

from __future__ import annotations

import json
import re
import shutil

import pytest

from event_tools.event import legacy, load, schema
from event_tools.event.legacy import UnmappedKeys


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# The real IROS event
# ---------------------------------------------------------------------------

def test_converting_iros_reproduces_the_example(old_iros, example_dir, tmp_path):
    out = tmp_path / "out"
    notes = legacy.convert(old_iros / "event_config.json", out)
    assert read_json(out / "event.json") == read_json(example_dir / "event.json")
    assert (out / "event.json").read_text() == (example_dir / "event.json").read_text()
    assert (out / "schedule.csv").read_bytes() == (example_dir / "schedule.csv").read_bytes()
    assert read_json(out / "gallery.json") == read_json(example_dir / "gallery.json")
    built = sorted(p.name for p in (out / "pages").iterdir())
    assert built == sorted(p.name for p in (example_dir / "pages").iterdir())
    for name in built:
        assert (out / "pages" / name).read_text() == (example_dir / "pages" / name).read_text(), name
    # images, maps and tracks are carried over file for file, except the banner: the old
    # site's has the logos composed into it, the example ships the plain photo
    # (docs/design.md, "The brand layer"), and the converter says so.
    for folder in ("images", "maps", "tracks"):
        ours = sorted(p.relative_to(out).as_posix() for p in (out / folder).rglob("*") if p.is_file())
        theirs = sorted(p.relative_to(example_dir).as_posix()
                        for p in (example_dir / folder).rglob("*") if p.is_file())
        if folder == "images":
            ours = [p.replace("images/banner.png", "images/banner.jpg") for p in ours]
        assert ours == theirs, folder
    assert any(n.startswith("images/banner.png: the old site's banner has the logos composed") for n in notes)
    assert any("dropped settings" in n for n in notes)
    # The certification block goes to private/, never into event.json.
    assert (out / "private" / "certification.json").is_file()
    assert "certification" not in (out / "event.json").read_text()
    assert not any(load.check(out)), load.check(out)


def test_folder_argument_works_too(old_iros, tmp_path):
    legacy.convert(old_iros, tmp_path / "out")
    assert (tmp_path / "out" / "event.json").is_file()


def test_every_key_of_the_old_configs_is_known(old_iros, old_event):
    for folder in (old_iros, old_event):
        config = read_json(folder / "event_config.json")
        assert legacy.unmapped_keys(config) == [], folder


def test_a_made_up_key_stops_the_conversion(old_iros, tmp_path):
    src = tmp_path / "old"
    src.mkdir()
    config = read_json(old_iros / "event_config.json")
    config["results"]["made_up_setting"] = "x"
    (src / "event_config.json").write_text(json.dumps(config))
    with pytest.raises(UnmappedKeys) as info:
        legacy.convert(src, tmp_path / "out")
    assert info.value.keys == ["results.made_up_setting"]
    assert not (tmp_path / "out" / "event.json").exists(), "nothing is written"


def test_a_made_up_key_in_the_dropped_list_passes(old_iros, tmp_path, monkeypatch):
    src = tmp_path / "old"
    src.mkdir()
    config = read_json(old_iros / "event_config.json")
    config["results"]["made_up_setting"] = "x"
    (src / "event_config.json").write_text(json.dumps(config))
    monkeypatch.setitem(legacy.DROPPED, "results.made_up_setting", "test")
    notes = legacy.convert(src, tmp_path / "out")
    assert any("results.made_up_setting (test)" in n for n in notes)


def test_converting_the_neutral_event(old_event, tmp_path):
    out = tmp_path / "out"
    legacy.convert(old_event, out)
    settings = read_json(out / "event.json")
    assert settings["home"]["format_text"].startswith("{{ conference }} will host")
    assert settings["home"]["sponsors"] == []
    assert settings["results"]["intro_text"] == ""
    assert settings["registration"]["show_participants"] is True
    assert not (out / "gallery.json").exists(), "an empty gallery.yml gives no gallery.json"
    assert errors_of(out) == []


def errors_of(folder):
    return [p for p in load.check(folder) if p.level == "error"]


def test_refuses_to_overwrite_an_event(old_iros, tmp_path):
    legacy.convert(old_iros, tmp_path / "out")
    with pytest.raises(FileExistsError):
        legacy.convert(old_iros, tmp_path / "out")


# ---------------------------------------------------------------------------
# Self-contained (no old tree needed)
# ---------------------------------------------------------------------------

def test_a_converted_event_gets_the_scaffold_and_the_readme(tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    (old / "event_config.json").write_text("{}")
    out = tmp_path / "out"
    legacy.convert(old, out)
    for name in (".gitignore", "event-tools", "event-tools.cmd", "README.md"):
        assert (out / name).read_bytes() == (load.starter_dir() / name).read_bytes(), name


def test_unmapped_keys_on_a_small_config():
    config = {"event": {"conference_name": "X", "made_up": 1},
              "organizers": [{"name": "A", "email": "a@example.org"}],
              "certification": {"anything": {"goes": 1}},
              "ui_scale": None}
    assert legacy.unmapped_keys(config) == ["event.made_up", "organizers[0].email"]


def test_mapping_targets_exist_in_the_schema():
    for old, new in legacy.MAPPING.items():
        assert new in schema.FIELD_BY_KEY, f"{old} -> {new}"
    assert legacy.ORGANIZER_KEYS == {i.key for i in schema.FIELD_BY_KEY["organizers"].item}
    assert not set(legacy.MAPPING) & set(legacy.DROPPED)
    assert not set(legacy.MAPPING) & set(legacy.SPECIAL)
    # The plan's dropped list
    for key in ("results.youtube_stream_id", "results.twitch_parent_domains",
                "results.show_stream_placeholder", "results.stream_placeholder_text",
                "results.bracket_link", "results.bracket_embed_url", "sim_racing.timeline_url",
                "ui_scale"):
        assert key in legacy.DROPPED


def test_settings_mapping_on_a_synthetic_config():
    notes = []
    settings = legacy.convert_settings({
        "event": {"conference_name": "ICRA", "year": 2027, "cname": " race.example.org ",
                  "conference_dates_display": "May 1st - 5th",
                  "conference_logo": "event/images/ICRA.png"},
        "registration": {"hide_participants": True, "registration_open_date_override": "May 1st",
                         "registration_closes_date_override": "June 1st",
                         "fee_note": "Fee at {% include event/conf_with_year.html %}."},
        "results": {"show_results_placeholder": False, "results_placeholder_text": "Soon",
                    "bracket_link": "https://challonge.com/x"},
        "extra_resources": "\n- [Sim]({% link pages/multi_car_sim.md %})\n",
        "organizers": [{"name": "A", "image": "event/images/organizers/a.jpg"}],
    }, notes)
    assert settings["event"]["year"] == "2027"
    assert settings["event"]["domain"] == "race.example.org"
    assert settings["event"]["conference_dates"] == "May 1st - 5th"
    assert settings["event"]["conference_logo"] == "images/ICRA.png"
    assert settings["registration"]["show_participants"] is False
    assert settings["registration"]["open_date_override"] == "May 1st"
    assert settings["registration"]["close_date_override"] == "June 1st"
    assert settings["registration"]["fee_note"] == "Fee at {{ conference }}."
    assert settings["results"]["show_placeholder"] is False
    assert settings["results"]["placeholder_text"] == "Soon"
    assert settings["resources"]["extra_markdown"] == "- [Sim](multi_car_sim.html)"
    assert settings["organizers"][0]["image"] == "images/organizers/a.jpg"
    assert settings["organizers"][0]["institution"] == ""
    assert any("results.bracket_link" in n for n in notes)
    assert [p for p in schema.validate(settings) if p.level == "error"] == []


def test_link_targets():
    assert legacy.link_target("pages/rules.md") == "rules.html"
    assert legacy.link_target("event/competition_rules.md") == "competition_rules.html"
    assert legacy.link_target("pages/photos.html") == "photos.html"
    assert legacy.link_target("event/maps/IROS2026.png") == "maps/IROS2026.png"
    assert legacy.link_target("/assets/css/gallery.css") == "assets/css/gallery.css"


def test_page_conversion():
    old = (
        "---\ntitle: Competition Rules\nlayout: page\nsection: race\n---\n"
        "<style>\n{% capture style %}{% include roboracer_rules/style.css %}{% endcapture %}"
        "{{ style | replace: \"h4\", \"h5\" | replace: \"h1\", \"h2\" }}\n</style>\n\n"
        "{% comment %}\nKeep this heading.\n{% endcomment %}\n\n"
        "- ToC\n{:toc}\n\n"
        "The {% include event/race_number.html %} race at {% include event/conf_with_year.html %} "
        "({% include event/conf_full_with_year.html %}). See [rules]({% link pages/rules.md %}#green-flag), "
        "[FAQ]({% link event/faq.md %}).\n\n"
        "<img src=\"event/images/venue/a.png\" /> ![map](event/maps/m.png)\n\n"
        "```\n{% raw %} stays: real content\n```\n"
    )
    notes = []
    new = legacy.convert_page(old, notes, "p.md")
    meta, body, problems = load.parse_front_matter(new)
    assert problems == []
    assert meta == {"title": "Competition Rules", "section": "race", "toc": True,
                    "numbered_headings": True}
    assert "<style>" not in body and "roboracer_rules" not in body
    assert "<!--\nKeep this heading.\n-->" in body
    assert "\n[[toc]]\n" in "\n" + body
    assert ("The {{ race_number }} race at {{ conference }} ({{ conference_full }}). "
            "See [rules](rules.html#green-flag), [FAQ](faq.html).") in body
    assert '<img src="images/venue/a.png" /> ![map](maps/m.png)' in body
    assert "{% raw %} stays" in body
    assert load.text_problems(body, "p.md") == []
    assert any("{% raw %}" in n for n in notes), "a leftover tag is reported"


def test_snippets_to_settings():
    notes = []
    home = ("<p> {% include event/conf_with_year.html %} hosts the\n\t\t\t"
            "{% include event/race_number.html %} race.\n\t\tTeams <strong>bring</strong> cars.</p>")
    assert legacy.html_paragraphs_to_markdown(home, notes, "h") == (
        "{{ conference }} hosts the {{ race_number }} race. Teams **bring** cars.")
    standings = ('<h3 id="final-standings">Final Standings</h3>\n\n<p>\nNine teams. '
                 "Congratulations to\n<strong>A</strong>.\n</p>\n\n"
                 '<div class="table-wrapper">\n<table class="results-table"><tr><td>1st</td></tr></table>\n</div>\n')
    assert legacy.html_paragraphs_to_markdown(standings, notes, "s", drop_headings_and_tables=True) == (
        "Nine teams. Congratulations to **A**.")
    assert legacy.html_paragraphs_to_markdown("{% comment %}\nnothing yet\n{% endcomment %}\n",
                                              notes, "s") == ""
    sponsors = ('<section class="post"><h2>Sponsored By:</h2><div class="sponsor-logos">\n'
                '<a href="https://a.example" class="sponsor-logo" target="_blank">\n'
                '<img src="event/images/sponsors/a.png" alt="A Corp" />\n</a>\n</div></section>')
    assert legacy.sponsors_from_html(sponsors, notes, "sp") == [
        {"name": "A Corp", "logo": "images/sponsors/a.png", "url": "https://a.example"}]
    assert notes == []


def test_synthetic_old_folder_with_private_data(tmp_path):
    """Form exports and the certification block end up in private/, teams.json gets names only."""
    old = tmp_path / "old"
    (old / "images").mkdir(parents=True)
    (old / "images" / "banner.png").write_bytes(b"png")
    (old / "times.csv").write_text("Date,Start,End,Session,Group,Team,Notes\n2027-01-01,9:00,10:00,Open,,,\n")
    (old / "Registration Form Responses.csv").write_text("Timestamp,Email\n")
    (old / "notes.txt").write_text("scratch")
    manual = [{"team_key": "the testers", "display_name": "The Testers", "affiliation": "Uni",
               "leader_name": "Pat Example", "leader_email": "pat@example.org",
               "members": [["Pat Example", "pat@example.org"], ["Sam Example", ""]]}]
    config = {
        "event": {"conference_name": "TEST", "year": "2027"},
        "dates": {"race_day": "2027-01-02"},
        "schedule": {"csv_path": "times.csv"},
        "certification": {"csv_paths": {"registration": "", "video": "", "hardware": ""},
                          "ticks": {},
                          "manual_teams": manual},
    }
    (old / "event_config.json").write_text(json.dumps(config))
    out = tmp_path / "out"
    notes = legacy.convert(old, out)
    assert (out / "schedule.csv").read_text() == (old / "times.csv").read_text()
    assert (out / "private" / "Registration Form Responses.csv").is_file()
    assert read_json(out / "private" / "certification.json")["manual_teams"] == manual
    assert any("notes.txt" in n for n in notes)
    public = "".join(p.read_text(errors="ignore") for p in out.rglob("*")
                     if p.is_file() and "private" not in p.parts)
    assert "pat@example.org" not in public
    teams = read_json(out / "teams.json")["teams"]
    # A manual team counts as certified unless unticked.
    assert teams == [{"id": "the testers", "name": "The Testers", "affiliation": "Uni",
                      "members": ["Pat Example", "Sam Example"]}]
    assert (out / ".gitignore").read_text().count("private/") == 1
    assert errors_of(out) == []


def test_no_jekyll_left_in_the_bundled_events(example_dir, starter):
    for folder in (example_dir, starter):
        for path in list(folder.rglob("*.md")) + list(folder.rglob("*.json")):
            text = path.read_text(encoding="utf-8")
            prose = "".join(piece for code, piece in load._prose_segments(text) if not code)
            assert "{%" not in prose, path
            assert not re.search(r"^\{:toc\}", prose, re.M), path
