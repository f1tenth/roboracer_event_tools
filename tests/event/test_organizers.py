"""event-tools import-organizers: the organizers of a past race, with their photos."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from event_tools import cli
from event_tools.event import organizers as orgs
from event_tools.event.load import InsideToolkit, check

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "iros2026"


@pytest.fixture
def target(tmp_path) -> Path:
    """A fresh event (the starter) to import into."""
    folder = tmp_path / "icra"
    shutil.copytree(REPO / "starter", folder)
    return folder


def organizers_of(folder: Path) -> list[dict]:
    return json.loads((folder / "event.json").read_text())["organizers"]


def test_from_an_event_folder(target):
    report = orgs.import_organizers(target, str(EXAMPLE))
    people = organizers_of(target)
    source = json.loads((EXAMPLE / "event.json").read_text())["organizers"]
    assert [p["name"] for p in people] == [p["name"] for p in source]
    first = people[0]
    assert first == {"name": "Rahul Mangharam", "title": source[0]["title"],
                     "department": source[0]["department"], "institution": source[0]["institution"],
                     "image": "images/organizers/rahul-mangharam.jpeg",
                     "profile_url": source[0]["profile_url"]}
    for person, old in zip(people, source):
        assert (target / person["image"]).read_bytes() == (EXAMPLE / old["image"]).read_bytes()
    assert len(report.imported) == len(source) and report.already == [] and report.left_out == []
    assert [p for p in check(target) if p.level == "error"] == []
    # Again: everyone is already there, nothing changes
    before = (target / "event.json").read_text()
    again = orgs.import_organizers(target, str(EXAMPLE))
    assert again.imported == [] and len(again.already) == len(source)
    assert (target / "event.json").read_text() == before


def test_except_and_only(target):
    report = orgs.import_organizers(target, str(EXAMPLE), exclude=["rahul", "Cedric Hollande", "Samak", "Nobody"])
    names = [p["name"] for p in organizers_of(target)]
    assert "Rahul Mangharam" not in names and "Cedric Hollande" not in names
    assert not any("Samak" in n for n in names)
    assert set(report.left_out) == {"Rahul Mangharam", "Cedric Hollande", "Chinmay Samak", "Tanmay Samak"}
    assert report.unmatched == ["Nobody"]
    other = target.parent / "other"
    shutil.copytree(REPO / "starter", other)
    orgs.import_organizers(other, str(EXAMPLE), only=["Venkat", "wenshan wang"])
    assert [p["name"] for p in organizers_of(other)] == ["Venkat Krovi", "Wenshan Wang"]


def test_dry_run_writes_nothing(target):
    before = (target / "event.json").read_text()
    report = orgs.import_organizers(target, str(EXAMPLE), dry_run=True)
    assert report.imported and (target / "event.json").read_text() == before
    assert not (target / "images" / "organizers").exists()


def test_a_different_photo_of_the_same_name_is_kept(target):
    folder = target / "images" / "organizers"
    folder.mkdir(parents=True)
    (folder / "rahul-mangharam.jpeg").write_bytes(b"someone else's file")
    orgs.import_organizers(target, str(EXAMPLE), only=["Rahul"])
    assert organizers_of(target)[0]["image"] == "images/organizers/rahul-mangharam-2.jpeg"
    assert (folder / "rahul-mangharam.jpeg").read_bytes() == b"someone else's file"


OLD_HOME = """
<h2>Sponsored By:</h2>
<div class="box alt"><img src="images/sponsor.png" alt="" /></div>
<h2>Organizers:</h2>
<div class="box alt">
  <div class="row gtr-50 gtr-uniform">
    <div class="col-2"><span class="image fit"><img src="images/organizer/a.jpg" alt="" /></span></div>
    <div class="col-2"><span class="image fit"><img src="/images/organizer/b.png" alt="" /></span></div>
  </div>
</div>
<div class="box alt">
  <div class="row gtr-50 gtr-uniform">
    <div class="col-2" , align="center">
      <b><a href="https://a.example/">Ana &amp; Avila</a></b>
      <h6>Professor</h6>
      <h6>Department of Racing</h6>
      <h6>Some University</h6>
    </div>
    <div class="col-2" , align="center">
      <b><a href="mailto:b@x.org">Bo Berg</a></b>
      <h6>Ph.D. Candidate</h6>
    </div>
  </div>
</div>
<h2>Contact</h2>
<b>Not an organizer</b>
"""


def test_the_old_jekyll_home_page(tmp_path, target):
    old = tmp_path / "old_race"
    (old / "images" / "organizer").mkdir(parents=True)
    (old / "images" / "organizer" / "a.jpg").write_bytes(b"A")
    (old / "images" / "organizer" / "b.png").write_bytes(b"B")
    (old / "index.html").write_text(OLD_HOME)
    people = orgs.read_organizers(old)
    assert [(p["name"], p["title"], p["department"], p["institution"], p["profile_url"]) for p in people] == [
        ("Ana & Avila", "Professor", "Department of Racing", "Some University", "https://a.example/"),
        ("Bo Berg", "Ph.D. Candidate", "", "", "")]
    orgs.import_organizers(target, str(old))
    assert [p["image"] for p in organizers_of(target)] == ["images/organizers/ana-avila.jpg",
                                                          "images/organizers/bo-berg.png"]


def test_the_old_site_layout(tmp_path, target):
    old = tmp_path / "old_layout"
    (old / "event" / "images" / "organizers").mkdir(parents=True)
    (old / "event" / "images" / "organizers" / "c.jpg").write_bytes(b"C")
    (old / "event" / "event_config.json").write_text(json.dumps({"organizers": [
        {"name": "Cy Chen", "image": "event/images/organizers/c.jpg", "title": "Lecturer"}]}))
    orgs.import_organizers(target, str(old))
    assert organizers_of(target) == [{"name": "Cy Chen", "title": "Lecturer", "department": "",
                                      "institution": "", "image": "images/organizers/cy-chen.jpg",
                                      "profile_url": ""}]


def test_sources_and_refusals(tmp_path, target):
    assert orgs.git_address("iv2027_race") == "https://github.com/f1tenth/iv2027_race.git"
    assert orgs.git_address("f1tenth/iros2026_race") == "https://github.com/f1tenth/iros2026_race.git"
    assert orgs.git_address("https://github.com/f1tenth/iv2027_race") == "https://github.com/f1tenth/iv2027_race.git"
    assert orgs.git_address("https://gitlab.com/x/y.git") == "https://gitlab.com/x/y.git"
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="found no organizers"):
        orgs.import_organizers(target, str(empty))
    with pytest.raises(ValueError, match="this event itself"):
        orgs.import_organizers(target, str(target))
    with pytest.raises(InsideToolkit):
        orgs.import_organizers(EXAMPLE, str(target))


def test_cli(target, capsys):
    assert cli.main(["import-organizers", str(EXAMPLE), str(target), "--except", "Rahul", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Would import 9 organizer(s)" in out and "Left out: Rahul Mangharam" in out
    assert organizers_of(target) == []
    assert cli.main(["import-organizers", str(EXAMPLE), str(target), "--only", "Ahmad"]) == 0
    assert "+ Ahmad Amine (images/organizers/ahmad-amine.jpg)" in capsys.readouterr().out
    assert [p["name"] for p in organizers_of(target)] == ["Ahmad Amine"]
