"""Schema: defaults, validation, documentation."""

from __future__ import annotations

import copy

from event_tools.event import schema


def errors(problems):
    return [p for p in problems if p.level == "error"]


def wheres(problems):
    return {p.where for p in problems}


def test_every_field_has_a_default_in_defaults():
    d = schema.defaults()
    for f in schema.FIELDS:
        missing = object()
        assert schema._get_path(d, f.key, missing) is not missing, f.key
    assert d["format_version"] == schema.FORMAT_VERSION


def test_defaults_are_fresh_copies():
    a, b = schema.defaults(), schema.defaults()
    a["organizers"].append({"name": "x"})
    assert b["organizers"] == []


def test_sections_and_fields_agree():
    section_keys = [s.key for s in schema.SECTIONS]
    assert len(section_keys) == len(set(section_keys))
    for f in schema.FIELDS:
        assert f.section in section_keys, f.key
        assert f.type in schema.TYPES, f.key
        assert f.label, f.key
        for i in f.item:
            assert i.type in schema.TYPES, f"{f.key}.{i.key}"
    for s in section_keys:
        assert any(f.section == s for f in schema.FIELDS), s
    assert len(schema.FIELD_BY_KEY) == len(schema.FIELDS)


def test_plan_sections_are_present():
    keys = {f.key for f in schema.FIELDS}
    for key in ("event.conference_dates", "event.domain",
                "home.format_text", "home.sponsors", "registration.show_participants",
                "registration.open_date_override", "registration.close_date_override",
                "results.intro_text", "results.show_placeholder", "resources.extra_markdown",
                "schedule.groups", "schedule.days"):
        assert key in keys
    for dropped in ("results.youtube_stream_id", "sim_racing.timeline_url", "ui_scale",
                    "schedule.csv_path", "registration.hide_participants", "event.cname",
                    "event.banner_logo_scale"):
        assert dropped not in keys
    assert len([k for k in keys if k.startswith("dates.offsets.")]) == 7
    assert len([k for k in keys if k.startswith("competition_days.")]) == 4 * 3


def test_defaults_validate_without_errors():
    problems = schema.validate(schema.defaults())
    assert errors(problems) == []
    # Only the race day is unset.
    assert wheres(problems) == {"event.json: dates.race_day"}


def test_wrong_types_are_errors():
    s = schema.defaults()
    s["event"]["year"] = 2026
    s["registration"]["status"] = "maybe"
    s["registration"]["show_participants"] = "yes"
    s["dates"]["offsets"]["qualification"] = 1.5
    s["dates"]["race_day"] = "30/09/2026"
    s["event"]["contact_email"] = "nobody"
    s["event"]["domain"] = "https://example.org/"
    s["schedule"]["groups"] = {"team a": 1}
    s["organizers"] = [{"name": "A", "image": 3}]
    found = wheres(errors(schema.validate(s)))
    assert found == {
        "event.json: event.year",
        "event.json: registration.status", "event.json: registration.show_participants",
        "event.json: dates.offsets.qualification", "event.json: dates.race_day",
        "event.json: event.contact_email", "event.json: event.domain",
        "event.json: schedule.groups.team a", "event.json: organizers[0].image",
    }


def test_a_section_that_is_not_an_object_is_an_error():
    s = schema.defaults()
    s["event"] = "IROS"
    assert "event.json: event" in wheres(errors(schema.validate(s)))


def test_unknown_keys_are_errors():
    s = schema.defaults()
    s["made_up"] = 1
    s["event"]["cname"] = "old.example.org"
    s["dates"]["offsets"]["lunch"] = -1
    s["home"]["sponsors"] = [{"name": "A", "logo": "", "url": "", "colour": "red"}]
    problems = errors(schema.validate(s))
    assert wheres(problems) == {
        "event.json: made_up", "event.json: event.cname", "event.json: dates.offsets.lunch",
        "event.json: home.sponsors[0].colour",
    }
    assert all(p.message == "unknown key" for p in problems)


def test_paths_must_stay_in_the_event_folder():
    s = schema.defaults()
    s["event"]["conference_logo"] = "/home/someone/logo.png"
    s["organizers"] = [{"image": "../outside.jpg"}]
    assert wheres(errors(schema.validate(s))) == {
        "event.json: event.conference_logo", "event.json: organizers[0].image"}


def test_newer_format_version_is_an_error():
    s = schema.defaults()
    s["format_version"] = 2
    assert "event.json: format_version" in wheres(errors(schema.validate(s)))


def test_apply_defaults_fills_missing_and_keeps_unknown():
    raw = {"event": {"conference_name": "ICRA", "extra": 1},
           "organizers": [{"name": "A"}], "custom": True}
    out = schema.apply_defaults(raw)
    assert out["event"]["conference_name"] == "ICRA"
    assert out["event"]["extra"] == 1
    assert out["custom"] is True
    assert out["event"]["contact_email"] == "contact@roboracer.ai"
    assert out["organizers"] == [{"name": "A", "image": "", "profile_url": "", "title": "",
                                  "department": "", "institution": ""}]
    assert out["dates"]["offsets"]["registration_open"] == -113
    assert raw == {"event": {"conference_name": "ICRA", "extra": 1},
                   "organizers": [{"name": "A"}], "custom": True}, "input is not changed"


def test_apply_defaults_of_complete_settings_is_identity():
    d = schema.defaults()
    assert schema.apply_defaults(copy.deepcopy(d)) == d


def test_front_matter_validation():
    assert schema.validate_front_matter(
        {"title": "FAQ", "short_title": "FAQ", "section": "race", "toc": True,
         "numbered_headings": False}, "pages/faq.md") == []
    problems = schema.validate_front_matter({"title": "", "layout": "page", "toc": "yes"}, "p")
    messages = " | ".join(p.message for p in problems)
    assert "unknown front matter key 'layout'" in messages
    assert "toc must be true or false" in messages
    assert "needs a title" in messages
    assert [p.level for p in schema.validate_front_matter(
        {"title": "x", "section": "nowhere"}, "p")] == ["warning"]


def test_doc_mentions_every_field_and_placeholder():
    text = schema.to_markdown()
    for f in schema.FIELDS:
        assert f"`{f.key}`" in text
    for name in schema.PLACEHOLDERS:
        assert f"{{{{ {name} }}}}" in text
    for key in schema.PAGE_KEYS:
        assert f"`{key}`" in text
    assert "`scores`" in text


def test_a_retired_setting_is_a_warning_and_is_dropped():
    s = schema.defaults()
    s["event"]["banner_logo_scale"] = float("nan")
    problems = schema.validate(s)
    retired = [p for p in problems if p.where == "event.json: event.banner_logo_scale"]
    assert len(retired) == 1 and retired[0].level == "warning" and "no longer used" in retired[0].message
    assert errors(problems) == []
    assert "banner_logo_scale" not in schema.apply_defaults(s)["event"]
    assert "banner_logo_scale" in s["event"], "the settings given are not changed"
