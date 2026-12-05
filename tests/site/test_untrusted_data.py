"""Event data the builder must never publish as markup or follow out of the event
folder, and output folders it must not damage. Every event here is a fresh copy of the
starter (or the example) in a temporary folder."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from event_tools.event.load import new_event, save_teams
from event_tools.site import build as build_mod
from event_tools.site import context as ctx_mod
from event_tools.site.build import MARKER, build

REPO = Path(__file__).resolve().parents[2]
EVIL = "Evil <img src=x onerror=alert(1)> Team"
JS = "javascript:alert(1)"


def edit_settings(folder: Path, change) -> None:
    path = folder / "event.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def site_text(out: Path) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(out.glob("*.html")))


def all_bytes(out: Path) -> bytes:
    return b"".join(p.read_bytes() for p in out.rglob("*") if p.is_file())


# ---------------------------------------------------------------------------
# 1. Team names are plain text on the Schedule page
# ---------------------------------------------------------------------------

def test_team_names_on_the_schedule_are_plain_text(tmp_path):
    folder = new_event(tmp_path / "event")
    save_teams(folder, [
        {"id": "evil", "name": EVIL, "affiliation": "", "members": []},
        {"id": "pipe", "name": "Left | Right", "affiliation": "", "members": []},
        {"id": "md", "name": "*Star* _under_", "affiliation": "", "members": []},
    ])
    edit_settings(folder, lambda s: s["schedule"].__setitem__("groups", {"evil": "A", "pipe": "A", "md": "B"}))
    (folder / "schedule.csv").write_text(
        "Date,Start,End,Session,Group,Team,Notes\n"
        "2027-05-30,9:00,12:00,**Opening** session,,,See [the rules](rules.html)\n"
        ",13:00,13:20,Regulated Practice,,evil,\n"
        ",13:20,13:40,Regulated Practice,,pipe,\n"
        ",13:40,14:00,Regulated Practice,,md,\n", encoding="utf-8")
    out = tmp_path / "out"
    build(folder, out)
    html = (out / "race_schedule.html").read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")
    assert soup.select("main img") == [] and "onerror=alert" not in html.replace("onerror=alert(1)&gt;", "")
    cells = [td.get_text() for td in soup.select("main td")]
    for name in (EVIL, "Left | Right", "*Star* _under_"):
        assert name in cells, name
    groups = " ".join(li.get_text() for li in soup.select("main li"))
    assert EVIL in groups and "Left | Right" in groups and "*Star* _under_" in groups
    assert soup.select("main li em") == []
    # What the organizer writes in schedule.csv stays Markdown.
    assert soup.find("strong", string="Opening") is not None
    assert soup.find("a", href="rules.html") is not None


def test_schedule_content_is_data(example_event):
    data = ctx_mod.schedule_context(example_event, [])
    assert [day["heading"] for day in data["days"]] == [
        "Sunday, September 27", "Monday, September 28", "Tuesday, September 29", "Wednesday, September 30"]
    assert data["days"][0]["id"] == "sunday-september-27"
    assert data["days"][0]["table"]["rows"][0]["time"] == "8:00 AM - 10:30 AM"


# ---------------------------------------------------------------------------
# 2, 3, 4. The output folder
# ---------------------------------------------------------------------------

def test_symlinked_folder_in_output_is_replaced_not_followed(tmp_path, example_dir):
    out = tmp_path / "docs"
    build(example_dir, out)
    elsewhere = tmp_path / "elsewhere"
    shutil.copytree(out / "images", elsewhere)
    (elsewhere / "keep.txt").write_text("not the builder's", encoding="utf-8")
    before = sorted(p.relative_to(elsewhere).as_posix() for p in elsewhere.rglob("*"))
    shutil.rmtree(out / "images")
    os.symlink(elsewhere, out / "images")
    report = build(example_dir, out)
    assert not (out / "images").is_symlink() and (out / "images" / "banner.jpg").is_file()
    assert not (out / "images" / "keep.txt").exists()
    assert report.written > 0
    assert sorted(p.relative_to(elsewhere).as_posix() for p in elsewhere.rglob("*")) == before
    assert any("images" in w and "symbolic link" in w for w in report.warnings)


def test_git_file_in_output_is_kept(tmp_path, example_dir):
    out = tmp_path / "docs"
    build(example_dir, out)
    (out / ".git").write_text("gitdir: ../.git/worktrees/docs\n", encoding="utf-8")
    report = build(example_dir, out)
    assert (out / ".git").read_text(encoding="utf-8") == "gitdir: ../.git/worktrees/docs\n"
    assert report.removed == 0


def test_non_empty_folder_without_marker_is_refused(tmp_path, example_dir):
    out = tmp_path / "docs"
    out.mkdir()
    (out / "README.md").write_text("mine", encoding="utf-8")
    with pytest.raises(ValueError) as info:
        build(example_dir, out)
    assert MARKER in str(info.value) and "empty" in str(info.value)
    assert sorted(os.listdir(out)) == ["README.md"]


def test_empty_folder_is_adopted(tmp_path, example_dir):
    out = tmp_path / "docs"
    out.mkdir()
    build(example_dir, out)
    assert (out / MARKER).is_file() and (out / "index.html").is_file()


def test_marker_file_adopts_a_folder(tmp_path, example_dir):
    out = tmp_path / "docs"
    out.mkdir()
    (out / "old.html").write_text("old", encoding="utf-8")
    (out / MARKER).write_text("", encoding="utf-8")
    report = build(example_dir, out)
    assert not (out / "old.html").exists() and report.removed == 1


@pytest.fixture
def fake_toolkit(tmp_path, monkeypatch, example_dir):
    """A stand-in toolkit root in tmp_path (with a copy of the example), so a broken
    refusal could only ever write into the temporary folder, never into the repository."""
    root = tmp_path / "toolkit"
    for sub in ("event_tools", "tests", "starter"):
        (root / sub).mkdir(parents=True)
    shutil.copytree(example_dir, root / "examples" / "iros2026")
    monkeypatch.setattr(build_mod, "toolkit_root", lambda: root)
    return root


@pytest.mark.parametrize("target", [".", "examples/new-site", "starter/docs", "examples/iros2026/docs",
                                    "event_tools/out", "tests/out"])
def test_folders_inside_the_toolkit_are_refused(tmp_path, fake_toolkit, target):
    event = new_event(tmp_path / "event")
    path = fake_toolkit / target
    existed = path.exists()
    with pytest.raises(ValueError) as info:
        build(event, path)
    assert "toolkit" in str(info.value)
    assert path.exists() is existed


def test_bundled_example_cannot_be_built_in_place(fake_toolkit):
    example = fake_toolkit / "examples" / "iros2026"
    with pytest.raises(ValueError):
        build(example)
    assert not (example / "docs").exists()


def test_toolkit_root_is_the_repository():
    from event_tools.event.load import toolkit_root
    assert build_mod.toolkit_root is toolkit_root and toolkit_root() == REPO


# ---------------------------------------------------------------------------
# 5. Addresses other than http, https and mailto are never published
# ---------------------------------------------------------------------------

def test_unsafe_addresses_are_never_published(tmp_path):
    folder = new_event(tmp_path / "event")
    thumbs = folder / "images" / "gallery" / "thumbs"
    thumbs.mkdir(parents=True)
    (thumbs / "a.jpg").write_bytes(b"jpg")

    def change(s):
        s["registration"].update(status="open", form_link=JS, video_demo_form_link=JS,
                                 hardware_list_form_link=JS)
        s["event"].update(venue_url=JS, conference_url=JS, conference_logo="images/banner.jpg")
        s["orientation_1"].update(zoom_link=JS, slides_link=JS, video_link=JS)
        s["sim_racing"].update(enabled=True, edition="1st", website_url=JS, registration_url="  JavaScript:x")
        s["results"]["time_trial_sheet_link"] = JS
        s["home"]["sponsors"] = [{"name": "Sponsor", "logo": "images/banner.jpg", "url": JS}]
        s["organizers"] = [{"name": "Olga Organizer", "image": "images/banner.jpg", "profile_url": JS,
                            "title": "", "department": "", "institution": ""}]
    edit_settings(folder, change)
    (folder / "gallery.json").write_text(json.dumps({
        "base_url": JS, "photos": [{"file": "a.jpg", "w": 1, "h": 1, "size_mb": 1}],
        "zip": {"file": "all.zip", "size_mb": 1}}), encoding="utf-8")
    out = tmp_path / "out"
    report = build(folder, out)
    text = site_text(out).lower()
    assert "javascript:" not in text
    for key in ("registration.form_link", "event.venue_url", "event.conference_url",
                "orientation_1.zoom_link", "sim_racing.website_url", "sim_racing.registration_url",
                "results.time_trial_sheet_link", "home.sponsors[0].url", "organizers[0].profile_url",
                "gallery.json: base_url"):
        assert any(key in w for w in report.warnings), key
    index = BeautifulSoup((out / "index.html").read_text(encoding="utf-8"), "html.parser")
    assert index.select_one(".sponsor-row img")["alt"] == "Sponsor"  # the logo stays, unlinked
    assert index.select_one(".sponsor-row a").get("href") is None
    assert "Olga Organizer" in index.get_text()


# ---------------------------------------------------------------------------
# 7, 12. Placeholders are plain text, found on the parsed Markdown
# ---------------------------------------------------------------------------

def test_placeholder_values_are_plain_text(tmp_path):
    folder = new_event(tmp_path / "event")
    edit_settings(folder, lambda s: (s["event"].__setitem__("venue_name", "Hall <A> & *B*"),
                                     s["home"].__setitem__("format_text", "Meet at {{ venue }}.")))
    (folder / "pages" / "extra.md").write_text(
        "---\ntitle: Extra\n---\n\n"
        "A stray ` backtick and {{ conference }}.\n\n"
        "Code `{{ conference }}` stays.\n\n"
        "    {{ conference }} indented\n\n"
        "<p class=\"raw\" title=\"{{ venue }}\">{{ venue }}</p>\n\n"
        "[Mail us](mailto:{{contact_email}})\n", encoding="utf-8")
    out = tmp_path / "out"
    report = build(folder, out)
    index = (out / "index.html").read_text(encoding="utf-8")
    assert "Meet at Hall &lt;A&gt; &amp; *B*." in index
    extra = (out / "extra.html").read_text(encoding="utf-8")
    soup = BeautifulSoup(extra, "html.parser")
    assert "A stray ` backtick and CONF 2027." in soup.get_text()
    assert soup.find("code", string="{{ conference }}") is not None
    assert "{{ conference }} indented" in soup.find("pre").get_text()
    raw = soup.find("p", class_="raw")
    assert raw.get_text() == "Hall <A> & *B*" and raw["title"] == "Hall <A> & *B*" and raw.find("a") is None
    assert soup.find("a", string="Mail us")["href"] == "mailto:contact@roboracer.ai"
    assert not any("placeholder" in w for w in report.warnings)


def test_placeholders_in_page_titles(tmp_path):
    folder = new_event(tmp_path / "event")
    (folder / "pages" / "travel.md").write_text(
        "---\ntitle: Travel to {{ conference }}\nshort_title: {{ year }} travel\n---\n\nText.\n", encoding="utf-8")
    (folder / "pages" / "odd.md").write_text("---\ntitle: The {{ nope }} page\n---\n\nText.\n", encoding="utf-8")
    out = tmp_path / "out"
    report = build(folder, out)
    soup = BeautifulSoup((out / "travel.html").read_text(encoding="utf-8"), "html.parser")
    assert soup.title.get_text() == "Roboracer CONF 2027 | 2027 travel"
    assert soup.select_one("header.page-head h2").get_text() == "Travel to CONF 2027"
    assert any("pages/odd.md" in w and "{{ nope }}" in w for w in report.warnings)
    assert "The {{ nope }} page" in (out / "odd.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 9. Images outside the published folders
# ---------------------------------------------------------------------------

def test_image_outside_published_folders_is_left_out(tmp_path):
    folder = new_event(tmp_path / "event")
    (folder / "logo.png").write_bytes(b"png")
    edit_settings(folder, lambda s: s["event"].__setitem__("conference_logo", "logo.png"))
    out = tmp_path / "out"
    report = build(folder, out)
    assert 'src="logo.png"' not in (out / "index.html").read_text(encoding="utf-8")
    assert any("event.conference_logo" in w and "images/" in w for w in report.warnings)


# ---------------------------------------------------------------------------
# 11. A gallery without base_url
# ---------------------------------------------------------------------------

def test_gallery_without_base_url_links_local_files(tmp_path, reference_compare):
    folder = new_event(tmp_path / "event")
    gallery = folder / "images" / "gallery"
    (gallery / "thumbs").mkdir(parents=True)
    (gallery / "video").mkdir()
    (gallery / "thumbs" / "photo #1.jpg").write_bytes(b"jpg")
    (gallery / "video" / "clip #2_poster.jpg").write_bytes(b"jpg")
    (gallery / "video" / "clip #2_preview.mp4").write_bytes(b"mp4")
    (folder / "gallery.json").write_text(json.dumps({
        "intro": "Hi.", "alt": "Photo", "zip": {"file": "all.zip", "size_mb": 3},
        "photos": [{"file": "photo #1.jpg", "w": 10, "h": 10, "size_mb": 1}],
        "videos": [{"file": "clip #2.mp4", "stem": "clip #2", "duration": "0:10", "size_mb": 2}]}),
        encoding="utf-8")
    out = tmp_path / "out"
    build(folder, out)
    html = (out / "photos.html").read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")
    addresses = [el.get(a) for el in soup.find_all(True) for a in ("href", "src", "poster", "data-full",
                                                                  "data-download", "data-poster") if el.get(a)]
    assert not any(a.startswith("/") for a in addresses)
    assert "images/gallery/thumbs/photo%20%231.jpg" in addresses
    assert "all.zip" not in html
    assert reference_compare.broken_local_addresses(out) == []


# ---------------------------------------------------------------------------
# 13. Missing race day, missing contact email, a bracket-only folder
# ---------------------------------------------------------------------------

def test_no_race_day_shows_to_be_announced(tmp_path):
    folder = new_event(tmp_path / "event")
    edit_settings(folder, lambda s: s["dates"].__setitem__("race_day", ""))
    out = tmp_path / "out"
    build(folder, out)
    soup = BeautifulSoup((out / "timeline.html").read_text(encoding="utf-8"), "html.parser")
    assert [td.get_text(strip=True) for td in soup.select("td.timeline__date")] == ["To be announced"] * 8


def test_no_contact_email_leaves_the_sentence_out(tmp_path):
    folder = new_event(tmp_path / "event")
    edit_settings(folder, lambda s: s["event"].__setitem__("contact_email", ""))
    out = tmp_path / "out"
    build(folder, out)
    html = (out / "registration.html").read_text(encoding="utf-8")
    assert "mailto:" not in html and "contact us at" not in html


def test_bracket_only_folder_is_refused(tmp_path, example_dir):
    folder = tmp_path / "race"
    folder.mkdir()
    for name in ("teams.json", "bracket.json"):
        shutil.copy(example_dir / name, folder / name)
    with pytest.raises(ValueError) as info:
        build(folder, tmp_path / "out")
    assert "bracket export" in str(info.value)
    assert not (tmp_path / "out").exists()


# ---------------------------------------------------------------------------
# 14. The rules submodule really absent
# ---------------------------------------------------------------------------

def test_build_without_the_rules_checkout(tmp_path, monkeypatch, example_dir):
    monkeypatch.setattr(ctx_mod, "RULES_DIR", tmp_path / "empty-rules")
    out = tmp_path / "out"
    report = build(example_dir, out)
    rules = (out / "rules.html").read_text(encoding="utf-8")
    assert ctx_mod.RULES_REPO_URL in rules and 'id="general"' not in rules and "<i>Version:" not in rules
    assert not (out / ctx_mod.NUMBERING_CSS).exists()
    assert ctx_mod.NUMBERING_CSS not in (out / "competition_rules.html").read_text(encoding="utf-8")
    assert any("rules_v3.md" in w for w in report.warnings)
    assert any("style.css" in w for w in report.warnings)


# ---------------------------------------------------------------------------
# 15. Symbolic links in the event folder are never followed
# ---------------------------------------------------------------------------

SECRET = "ann.secret@example.org,TOP-SECRET-RESPONSE"


def _plant_private(folder: Path) -> Path:
    (folder / "private").mkdir()
    secret = folder / "private" / "responses.csv"
    secret.write_text(f"Date,Start,End,Session,Group,Team,Notes\n2027-05-30,9:00,10:00,{SECRET},,,\n",
                      encoding="utf-8")
    return secret


def test_linked_files_never_reach_the_site(tmp_path):
    folder = new_event(tmp_path / "event")
    _plant_private(folder)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "leak.md").write_text(f"---\ntitle: Leak\n---\n\n{SECRET}\n", encoding="utf-8")
    (outside / "map.yaml").write_text(SECRET, encoding="utf-8")
    os.symlink("../private/responses.csv", folder / "images" / "sponsor.png")
    (folder / "maps").mkdir()
    os.symlink(outside / "map.yaml", folder / "maps" / "outside.yaml")
    os.symlink(outside / "leak.md", folder / "pages" / "leak.md")
    edit_settings(folder, lambda s: s["home"].__setitem__(
        "sponsors", [{"name": "S", "logo": "images/sponsor.png", "url": ""}]))
    out = tmp_path / "out"
    report = build(folder, out)
    assert SECRET.encode() not in all_bytes(out)
    assert not (out / "images" / "sponsor.png").exists() and not (out / "maps" / "outside.yaml").exists()
    assert not (out / "leak.html").exists()
    for name in ("images/sponsor.png", "maps/outside.yaml", "pages/leak.md"):
        assert any(name in w and "symbolic link" in w for w in report.warnings), name


def test_linked_folder_and_data_files_never_reach_the_site(tmp_path):
    folder = new_event(tmp_path / "event")
    secret = _plant_private(folder)
    (folder / "private" / "teams.json").write_text(json.dumps({"teams": [
        {"id": "x", "name": SECRET, "affiliation": "", "members": []}]}), encoding="utf-8")
    shutil.rmtree(folder / "images")
    os.symlink("private", folder / "images")
    os.symlink(folder / "private", folder / "maps")
    (folder / "teams.json").unlink()
    os.symlink("private/teams.json", folder / "teams.json")
    (folder / "schedule.csv").unlink()
    os.symlink(secret, folder / "schedule.csv")
    out = tmp_path / "out"
    report = build(folder, out)
    assert SECRET.encode() not in all_bytes(out)
    assert not (out / "images").exists() and not (out / "maps").exists()
    for name in ("images", "maps", "teams.json", "schedule.csv"):
        assert any(name in w and "symbolic link" in w for w in report.warnings), name


def test_linked_event_json_is_refused(tmp_path):
    folder = new_event(tmp_path / "event")
    (folder / "private").mkdir()
    (folder / "event.json").rename(folder / "private" / "event.json")
    os.symlink("private/event.json", folder / "event.json")
    with pytest.raises(ValueError) as info:
        build(folder, tmp_path / "out")
    assert "symbolic link" in str(info.value)


# ---------------------------------------------------------------------------
# 10. serve: local only, and no temporary folders left behind
# ---------------------------------------------------------------------------

class _Stop(Exception):
    pass


def test_serve_binds_to_localhost_only(tmp_path, monkeypatch):
    seen = {}

    class FakeServer:
        def __init__(self, address, handler):
            seen["address"] = address
            raise _Stop

    monkeypatch.setattr(build_mod, "ThreadingHTTPServer", FakeServer)
    monkeypatch.setattr(build_mod.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(_Stop):
        build_mod.serve(new_event(tmp_path / "event"), port=0, open_browser=False)
    assert seen["address"] == ("127.0.0.1", 0)
    assert not any(p.name.startswith("event-tools-") for p in tmp_path.iterdir())


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_serve_removes_its_folders_when_stopped(tmp_path, sig):
    event = new_event(tmp_path / "event")
    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir()
    port = _free_port()
    code = f"from event_tools.site.build import serve; serve({str(event)!r}, {port}, False)"
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=dict(os.environ, TMPDIR=str(tmpdir)))
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/index.html", timeout=2):
                    break
            except OSError:
                time.sleep(0.2)
        assert any(tmpdir.iterdir()), "serve keeps its preview in the temporary folder"
        proc.send_signal(sig)
        proc.wait(timeout=15)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert list(tmpdir.iterdir()) == []
