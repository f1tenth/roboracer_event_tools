"""`event-tools check`: the bundled events are clean, and each kind of problem is found."""

from __future__ import annotations

import json

from event_tools.event import load


def errors(problems):
    return [p for p in problems if p.level == "error"]


def edit_json(path, change):
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


def found(problems, where, level="error", text=""):
    return any(p.where == where and p.level == level and text in p.message for p in problems)


def test_example_has_no_problems(example_dir):
    assert load.check(example_dir) == []


def test_starter_has_no_problems(starter):
    assert load.check(starter) == []


def test_not_an_event_folder(tmp_path):
    assert [p.where for p in load.check(tmp_path)] == ["event.json"]
    assert errors(load.check(tmp_path / "missing"))


def test_broken_json_is_a_problem_not_a_crash(starter_copy):
    (starter_copy / "event.json").write_text("{ not json")
    problems = load.check(starter_copy)
    assert found(problems, "event.json", text="not valid JSON")
    (starter_copy / "event.json").write_text("{}")
    (starter_copy / "teams.json").write_text("{ not json")
    assert found(load.check(starter_copy), "teams.json", text="not valid JSON")


def test_wrong_types_and_unknown_keys(starter_copy):
    def change(s):
        s["event"]["year"] = 2027
        s["registration"]["hide_participants"] = True
    edit_json(starter_copy / "event.json", change)
    problems = load.check(starter_copy)
    assert found(problems, "event.json: event.year", text="must be text")
    assert found(problems, "event.json: registration.hide_participants", text="unknown key")


def test_missing_files_that_settings_point_to(starter_copy):
    def change(s):
        s["event"]["conference_logo"] = "images/logo.png"
        s["organizers"] = [{"name": "A", "image": "images/organizers/a.jpg"}]
        s["home"]["sponsors"] = [{"name": "S", "logo": "images/sponsors/s.png", "url": ""}]
    edit_json(starter_copy / "event.json", change)
    problems = load.check(starter_copy)
    assert found(problems, "event.json: event.conference_logo", text="images/logo.png")
    assert found(problems, "event.json: organizers[0].image", text="not found")
    assert found(problems, "event.json: home.sponsors[0].logo", text="not found")
    (starter_copy / "images" / "logo.png").write_bytes(b"png")
    assert not found(load.check(starter_copy), "event.json: event.conference_logo")


def test_unknown_placeholders_in_settings_and_pages(starter_copy):
    edit_json(starter_copy / "event.json",
              lambda s: s["results"].__setitem__("intro_text", "Congrats {{ winner }}"))
    faq = starter_copy / "pages" / "faq.md"
    faq.write_text(faq.read_text() + "\nSee {{ site.url }} and {% link pages/rules.md %}.\n")
    problems = load.check(starter_copy)
    assert found(problems, "event.json: results.intro_text", text="{{ winner }}")
    assert found(problems, "pages/faq.md", text="{{ site.url }}")
    assert found(problems, "pages/faq.md", text="Jekyll tag")


def test_bad_front_matter(starter_copy):
    rules = starter_copy / "pages" / "competition_rules.md"
    rules.write_text(rules.read_text().replace("section: race", "section: race\nlayout: page", 1))
    (starter_copy / "pages" / "extra.md").write_text("no front matter here\n")
    (starter_copy / "pages" / "rules.md").write_text("---\ntitle: Rules\n---\nmine\n")
    (starter_copy / "pages" / "notes.txt").write_text("x")
    problems = load.check(starter_copy)
    assert found(problems, "pages/competition_rules.md", text="unknown front matter key 'layout'")
    assert found(problems, "pages/extra.md", text="no front matter")
    assert found(problems, "pages/rules.md", text="page of the toolkit")
    assert found(problems, "pages/notes.txt", level="warning")


def test_toc_marker_and_flag_must_agree(starter_copy):
    faq = starter_copy / "pages" / "faq.md"
    faq.write_text(faq.read_text().replace("[[toc]]\n", ""))
    assert found(load.check(starter_copy), "pages/faq.md", level="warning", text="toc: true")


def test_missing_banner_is_a_warning(starter_copy):
    (starter_copy / "images" / "banner.jpg").unlink()
    # The hero video needs no photo
    assert not found(load.check(starter_copy), "images/banner.jpg")
    settings = json.loads((starter_copy / "event.json").read_text())
    settings["home"]["hero_video"] = False
    (starter_copy / "event.json").write_text(json.dumps(settings))
    problems = load.check(starter_copy)
    assert found(problems, "images/banner.jpg", level="warning", text="images/banner.png")
    assert errors(problems) == []
    assert load.banner_file(starter_copy) == ""


def test_banner_may_be_a_png(starter_copy):
    images = starter_copy / "images"
    assert load.banner_file(starter_copy) == "images/banner.jpg"
    (images / "banner.png").write_bytes((images / "banner.jpg").read_bytes())
    assert load.banner_file(starter_copy) == "images/banner.jpg"   # the JPEG comes first
    (images / "banner.jpg").unlink()
    assert load.banner_file(starter_copy) == "images/banner.png"
    assert not found(load.check(starter_copy), "images/banner.jpg")
    (images / "banner.png").unlink()
    (images / "banner.png").symlink_to(starter_copy / "event.json")
    assert load.banner_file(starter_copy) == ""   # a linked file is never published


def test_bracket_with_unknown_teams(example_copy):
    def change(b):
        b["seeds"][0] = "team 33"
        b["results"]["A"][0][1] = "fireballs"
        b["scores"]["nobody"] = 1
        b["format"]["cars"] = "four"
        b["extra"] = True
    edit_json(example_copy / "bracket.json", change)
    problems = load.check(example_copy)
    assert found(problems, "bracket.json: seeds[0]", text="unknown team id 'team 33'")
    assert found(problems, "bracket.json: results.A[0][1]", text="unknown team id 'fireballs'")
    assert found(problems, "bracket.json: scores.nobody")
    assert found(problems, "bracket.json: format.cars")
    assert found(problems, "bracket.json: extra", text="unknown key")


def test_bracket_names_a_team_twice(example_copy):
    edit_json(example_copy / "bracket.json",
              lambda b: b["results"]["A"].__setitem__(0, ["carbonara", "carbonara", "unics", "fireball"]))
    assert found(load.check(example_copy), "bracket.json: results.A[0]", text="twice")


def test_teams_problems(starter_copy):
    teams = [
        {"id": "a", "name": "A", "affiliation": "", "members": ["Ann <ann@example.org>"]},
        {"id": "a", "name": "A again", "affiliation": "", "members": []},
        {"id": "", "name": "", "affiliation": "", "members": [], "email": "x"},
    ]
    (starter_copy / "teams.json").write_text(json.dumps({"teams": teams}))
    problems = load.check(starter_copy)
    assert found(problems, "teams.json: teams[0].members", text="email")
    assert found(problems, "teams.json: teams[1].id", text="used twice")
    assert found(problems, "teams.json: teams[2].id")
    assert found(problems, "teams.json: teams[2].name")
    assert found(problems, "teams.json: teams[2].email", text="unknown key")


def test_gallery_problems(example_copy):
    (example_copy / "images" / "gallery" / "thumbs" / "RoboRacer_IROS_001.jpg").unlink()
    edit_json(example_copy / "gallery.json", lambda g: g.__setitem__("cover", "x"))
    problems = load.check(example_copy)
    assert found(problems, "gallery.json: photos[0]", level="warning", text="RoboRacer_IROS_001.jpg")
    assert found(problems, "gallery.json: cover", text="unknown key")


def test_schedule_header_and_groups(example_copy):
    (example_copy / "schedule.csv").write_text("Day,Start,End\n")
    edit_json(example_copy / "event.json",
              lambda s: s["schedule"].__setitem__("groups", {"carbonara": "1", "ghost": "2"}))
    problems = load.check(example_copy)
    assert found(problems, "schedule.csv", text="Date")
    assert found(problems, "event.json: schedule.groups.ghost", level="warning")
    assert not found(problems, "event.json: schedule.groups.carbonara", level="warning")


def test_private_file_must_be_an_object(starter_copy):
    (starter_copy / "private").mkdir()
    (starter_copy / "private" / "certification.json").write_text("[]")
    assert found(load.check(starter_copy), "private/certification.json")


def test_garbage_content_never_crashes(starter_copy):
    (starter_copy / "event.json").write_text(json.dumps({
        "event": "IROS", "dates": [], "organizers": {"a": 1}, "home": {"sponsors": [1, None]},
        "schedule": {"groups": ["x"], "days": "monday"}}))
    (starter_copy / "teams.json").write_text(json.dumps({"teams": [1, {"id": ["x"], "members": "A"}]}))
    (starter_copy / "bracket.json").write_text(json.dumps({
        "seeds": [["x"], 3, None], "scores": [], "results": {"A": [[["x"]], "y"], "B": 3},
        "format": [], "timing": "now", "order": "A"}))
    (starter_copy / "gallery.json").write_text(json.dumps({"photos": [3, {}], "videos": {"a": 1}}))
    problems = load.check(starter_copy)
    assert len(errors(problems)) > 10
    ev = load.load_event(starter_copy)
    assert load.placeholders(ev)["conference"] == ""


def test_event_json_holding_null(starter_copy):
    (starter_copy / "event.json").write_text("null")
    assert found(load.check(starter_copy), "event.json", text="must be an object")


def test_bracket_only_folder(tmp_path, example_dir):
    """A race with no website: teams.json and bracket.json, nothing else."""
    for name in ("teams.json", "bracket.json"):
        (tmp_path / name).write_text((example_dir / name).read_text())
    problems = load.check(tmp_path)
    assert [(p.level, p.where) for p in problems] == [("warning", "event.json")]
    ev = load.load_event(tmp_path)
    assert ev.bracket["seeds"][0] == "team 3" and len(ev.teams) == 9
    assert "event.json" not in ev.mtimes and ev.pages == []
    (tmp_path / "bracket.json").write_text('{"seeds": ["ghost"]}')
    assert found(load.check(tmp_path), "bracket.json: seeds[0]", text="ghost")
