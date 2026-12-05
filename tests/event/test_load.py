"""Loader: reading, saving (atomic, ChangedOnDisk), front matter, new events."""

from __future__ import annotations

import json
import os

import pytest

from event_tools.event import load, schema
from event_tools.event.load import ChangedOnDisk, EventError


def test_load_example(example_dir):
    ev = load.load_event(example_dir)
    assert ev.dir == example_dir.resolve()
    assert ev.settings["event"]["conference_name"] == "IROS"
    assert ev.settings["format_version"] == 1
    assert [t["name"] for t in ev.teams][:3] == ["CarBonara", "Fireball", "Mountaineers 1"]
    assert len(ev.teams) == 9
    assert ev.bracket["seeds"][0] == "team 3"
    assert ev.bracket["scores"]["team 3"] == 18
    assert len(ev.gallery["photos"]) == 45
    assert ev.private is None
    assert [p.name for p in ev.pages] == ["competition_rules", "faq"]
    rules, faq = ev.pages
    assert (rules.title, rules.short_title, rules.section) == ("Competition Rules", "Competition Rules", "race")
    assert rules.numbered_headings and not rules.toc
    assert (faq.title, faq.short_title, faq.toc, faq.numbered_headings) == (
        "Frequently Asked Questions", "FAQ", True, False)
    assert faq.body.lstrip().startswith("<style>")
    assert "---" not in faq.body.splitlines()[0]
    assert faq.path == example_dir.resolve() / "pages" / "faq.md"
    assert set(ev.mtimes) == {"event.json", "teams.json", "bracket.json", "gallery.json",
                              "pages/competition_rules.md", "pages/faq.md"}
    assert ev.page("faq") is faq and ev.page("nope") is None
    assert ev.team_names()["slip stream"] == "Slip Stream"


def test_load_starter(starter):
    ev = load.load_event(starter)
    assert ev.teams == [] and ev.bracket is None and ev.gallery is None and ev.private is None
    assert ev.settings["event"]["conference_name"] == "CONF"
    assert {p.name for p in ev.pages} == {"competition_rules", "faq"}


def test_settings_get_defaults(tmp_path):
    (tmp_path / "event.json").write_text('{"event": {"conference_name": "ICRA"}}')
    ev = load.load_event(tmp_path)
    assert ev.settings["event"]["conference_name"] == "ICRA"
    assert ev.settings["registration"]["status"] == "closed"
    assert ev.teams == [] and ev.pages == []


def test_missing_or_broken_event_json(tmp_path):
    with pytest.raises(EventError, match="not an event folder"):
        load.load_event(tmp_path)
    (tmp_path / "event.json").write_text('{"event": ')
    with pytest.raises(EventError, match="event.json: not valid JSON"):
        load.load_event(tmp_path)
    (tmp_path / "event.json").write_text("{}")
    (tmp_path / "teams.json").write_text("[]")
    with pytest.raises(EventError, match="teams.json"):
        load.load_event(tmp_path)


def test_round_trip(example_copy):
    ev = load.load_event(example_copy)
    before = {name: (example_copy / name).read_text() for name in
              ("event.json", "teams.json", "bracket.json", "gallery.json")}
    load.save_settings(example_copy, ev.settings, ev.mtimes["event.json"])
    load.save_teams(example_copy, ev.teams, ev.mtimes["teams.json"])
    load.save_bracket(example_copy, ev.bracket, ev.mtimes["bracket.json"])
    load.save_gallery(example_copy, ev.gallery, ev.mtimes["gallery.json"])
    after = {name: (example_copy / name).read_text() for name in before}
    assert after == before, "saving what was loaded changes nothing"
    again = load.load_event(example_copy)
    assert (again.settings, again.teams, again.bracket, again.gallery) == (
        ev.settings, ev.teams, ev.bracket, ev.gallery)


def test_save_private_creates_folder(starter_copy):
    assert not (starter_copy / "private").exists()
    load.save_private(starter_copy, {"ticks": {}})
    path = starter_copy / "private" / "certification.json"
    assert json.loads(path.read_text()) == {"ticks": {}}
    assert path.stat().st_mode & 0o077 == 0, "private file is readable by its owner only"
    assert load.load_event(starter_copy).private == {"ticks": {}}


def test_changed_on_disk_is_not_overwritten(starter_copy):
    ev = load.load_event(starter_copy)
    path = starter_copy / "event.json"
    # Someone else edits the file after it was loaded.
    other = json.loads(path.read_text())
    other["event"]["venue_name"] = "Edited elsewhere"
    path.write_text(json.dumps(other))
    os.utime(path, (ev.mtimes["event.json"] + 5, ev.mtimes["event.json"] + 5))
    settings = ev.settings
    settings["event"]["venue_name"] = "Mine"
    with pytest.raises(ChangedOnDisk):
        load.save_settings(starter_copy, settings, expected_mtime=ev.mtimes["event.json"])
    assert json.loads(path.read_text())["event"]["venue_name"] == "Edited elsewhere"
    # Without an expected time the save goes through.
    load.save_settings(starter_copy, settings)
    assert json.loads(path.read_text())["event"]["venue_name"] == "Mine"


def test_changed_on_disk_when_removed(starter_copy):
    ev = load.load_event(starter_copy)
    (starter_copy / "teams.json").unlink()
    with pytest.raises(ChangedOnDisk):
        load.save_teams(starter_copy, [], expected_mtime=ev.mtimes["teams.json"])


def test_save_returns_the_new_mtime(starter_copy):
    ev = load.load_event(starter_copy)
    m1 = load.save_teams(starter_copy, [{"id": "a", "name": "A", "affiliation": "", "members": []}],
                         expected_mtime=ev.mtimes["teams.json"])
    assert m1 == (starter_copy / "teams.json").stat().st_mtime
    m2 = load.save_teams(starter_copy, [], expected_mtime=m1)
    assert m2 == (starter_copy / "teams.json").stat().st_mtime
    for name in ("bracket.json", "gallery.json"):
        assert not (starter_copy / name).exists()
    load.save_bracket(starter_copy, {"seeds": []})
    load.save_gallery(starter_copy, {"photos": []})
    assert load.load_event(starter_copy).bracket == {"seeds": []}


def test_saves_leave_no_temporary_files(starter_copy):
    ev = load.load_event(starter_copy)
    load.save_settings(starter_copy, ev.settings)
    load.save_teams(starter_copy, [])
    leftovers = [p.name for p in starter_copy.rglob("*") if p.name.endswith(".tmp")]
    assert leftovers == []


def test_failed_write_keeps_the_old_file(starter_copy, monkeypatch):
    path = starter_copy / "teams.json"
    before = path.read_text()

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(load.os, "replace", boom)
    with pytest.raises(OSError):
        load.save_teams(starter_copy, [{"id": "x", "name": "X", "affiliation": "", "members": []}])
    assert path.read_text() == before
    assert not [p for p in starter_copy.iterdir() if p.name.endswith(".tmp")]


def test_save_page_round_trip(starter_copy):
    ev = load.load_event(starter_copy)
    faq = ev.page("faq")
    load.save_page(starter_copy, "faq", {"title": faq.title, "short_title": "FAQ", "toc": True},
                   faq.body, expected_mtime=ev.mtimes["pages/faq.md"])
    again = load.load_event(starter_copy).page("faq")
    assert (again.title, again.short_title, again.toc, again.body) == (faq.title, "FAQ", True, faq.body)
    with pytest.raises(ValueError):
        load.save_page(starter_copy, "../evil", {"title": "x"}, "")


def test_event_path_stays_inside(example_dir):
    ev = load.load_event(example_dir)
    assert ev.path("images/IROS.png") == ev.dir / "images" / "IROS.png"
    assert ev.path("pages/../teams.json") == ev.dir / "teams.json"
    for bad in ("../outside", "/etc/passwd", "images/../../x"):
        with pytest.raises(ValueError):
            ev.path(bad)


def test_front_matter_parsing():
    text = "---\ntitle: Q: and A\nshort_title: 'FAQ'\ntoc: true\n# a comment\n\nnumbered_headings: False\n---\n\n# Body\n"
    meta, body, problems = load.parse_front_matter(text)
    assert meta == {"title": "Q: and A", "short_title": "FAQ", "toc": True, "numbered_headings": False}
    assert body == "# Body\n"
    assert problems == []
    meta, body, problems = load.parse_front_matter("# no front matter\n", "p.md")
    assert meta == {} and problems and problems[0].level == "error"
    _, _, problems = load.parse_front_matter("---\ntitle: x\nnot a pair\ntitle: y\n---\n", "p.md")
    assert len(problems) == 2
    _, _, problems = load.parse_front_matter("---\ntitle: x\n", "p.md")
    assert "closing" in problems[0].message


def test_format_front_matter_round_trip():
    meta = {"title": "Rules", "section": "race", "toc": False, "numbered_headings": True}
    text = load.format_front_matter(meta) + "\nbody\n"
    assert load.parse_front_matter(text)[0] == meta


def test_new_event_from_starter(tmp_path, starter):
    target = load.new_event(tmp_path / "ev")
    assert (target / "event.json").read_text() == (starter / "event.json").read_text()
    assert os.access(target / "event-tools", os.X_OK)
    assert (target / "event-tools.cmd").is_file()
    assert "private/" in (target / ".gitignore").read_text()
    assert not (target / "bracket.json").exists() and not (target / "gallery.json").exists()
    assert load.check(target) == []
    with pytest.raises(FileExistsError):
        load.new_event(tmp_path / "ev")


def test_new_event_from_example(tmp_path, example_dir):
    target = load.new_event(tmp_path / "ev", from_example="iros2026")
    settings = json.loads((target / "event.json").read_text())
    assert settings["event"]["domain"] == "", "another event's domain is never reused"
    assert settings["event"]["conference_name"] == "IROS"
    assert (target / "bracket.json").read_text() == (example_dir / "bracket.json").read_text()
    assert (target / "event-tools").is_file() and (target / ".gitignore").is_file()
    # An event made from an example gets the event repository's README too.
    assert (target / "README.md").read_text() == (load.starter_dir() / "README.md").read_text()
    assert not (target / "private").exists() and not (target / "docs").exists()
    assert "iros2026" in load.list_examples()
    with pytest.raises(ValueError, match="no example named"):
        load.new_event(tmp_path / "other", from_example="nope")


def _fresh_event_repository(folder):
    """What `git init` and `git submodule add ... roboracer_event_tools` leave behind."""
    (folder / ".git").mkdir(parents=True)
    (folder / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (folder / ".gitmodules").write_text('[submodule "roboracer_event_tools"]\n'
                                        "\tpath = roboracer_event_tools\n")
    (folder / "roboracer_event_tools").mkdir()
    (folder / "roboracer_event_tools" / ".git").write_text("gitdir: ../.git/modules/x\n")
    return folder


@pytest.mark.parametrize("from_example", [None, "iros2026"])
def test_new_event_in_a_fresh_event_repository(tmp_path, from_example):
    """`event-tools new .` in a repository that holds only the toolkit submodule."""
    repo = _fresh_event_repository(tmp_path / "my-event")
    before = {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    target = load.new_event(repo, from_example=from_example)
    assert target == repo.resolve()
    assert (repo / "event.json").is_file() and (repo / "event-tools").is_file()
    assert (repo / "README.md").read_text() == (load.starter_dir() / "README.md").read_text()
    assert {p: p.read_bytes() for p in before} == before, "the repository's own files are kept"
    assert load.check(repo) == []


@pytest.mark.parametrize("extra", ["README.md", "notes.txt", ".gitignore", "event.json", "docs",
                                   "roboracer_event_tools_old"])
def test_new_event_refuses_a_repository_holding_anything_else(tmp_path, extra):
    repo = _fresh_event_repository(tmp_path / "my-event")
    if extra in ("docs", "roboracer_event_tools_old"):
        (repo / extra).mkdir()
    else:
        (repo / extra).write_text("mine\n")
    names = sorted(p.name for p in repo.iterdir())
    with pytest.raises(FileExistsError, match="not empty"):
        load.new_event(repo)
    assert sorted(p.name for p in repo.iterdir()) == names


def test_toolkit_folders():
    assert (load.starter_dir() / "event.json").is_file()
    assert (load.examples_dir() / "iros2026" / "event.json").is_file()
    assert schema.doc_path() == load.toolkit_root() / "docs" / "event-format.md"
