"""The JSON API: load, save, validation, changed-on-disk, dates preview, files, build."""

from __future__ import annotations

import json
import os

import pytest

from event_tools.event import schema
from event_tools.event.load import load_event
from event_tools.manager.registry import discover


FORM_SECTIONS = [s for s in discover() if s.form]


def section_keys(section) -> list[str]:
    return [e["key"] for g in section.form for e in g["fields"]]


def changed_value(key: str, value):
    """A different valid value for a settings key."""
    f = schema.FIELD_BY_KEY[key]
    if f.type == "bool":
        return not value
    if f.type == "int":
        return value - 1
    if f.type == "float":
        return value + 0.5
    if f.type == "choice":
        return next(c for c in f.choices if c != value)
    if f.type == "date":
        return "2027-01-02"
    if f.type == "url":
        return "https://example.org/changed"
    if f.type == "email":
        return "changed@example.org"
    if f.type == "domain":
        return "changed.example.org"
    if f.type == "path":
        return "images/banner.jpg"
    if f.type == "list":
        item = {i.key: ("images/banner.jpg" if i.type == "path" else
                        "2027-01-02" if i.type == "date" else
                        "https://example.org" if i.type == "url" else f"New {i.key}")
                for i in f.item}
        return list(reversed(value)) + [item]
    if f.type == "map":
        return {**value, "team-x": "Group 9"}
    return f"{value} (changed)"


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def test_state_has_everything_the_ui_needs(client, example_copy):
    st = client.state()
    assert st["event_dir"] == str(example_copy.resolve())
    assert st["settings"]["event"]["conference_name"] == "IROS"
    assert st["settings"] == load_event(example_copy).settings
    assert set(st["schema"]["fields"]) == set(schema.FIELD_BY_KEY)
    f = st["schema"]["fields"]["registration.status"]
    assert f["type"] == "choice" and f["choices"] == ["open", "closed"] and f["default"] == "closed"
    assert [i["key"] for i in st["schema"]["fields"]["organizers"]["item"]][:2] == ["name", "image"]
    assert [s["key"] for s in st["schema"]["sections"]][:2] == ["format_version", "event"]
    assert st["mtimes"]["event.json"] == (example_copy / "event.json").stat().st_mtime
    assert st["problems"] == []
    assert st["computed_dates"]["race"] == {"date": "2026-09-30", "display": "September 30th"}
    assert st["uploads"]["folders"]["images"] and st["uploads"]["max_bytes"] > 0
    assert st["built"] is False and st["load_error"] is None
    assert st["content"] == {"port": client.content_port, "prefix": client.content_prefix}
    core = ["event", "dates", "timeline", "registration", "home", "results", "resources", "site"]
    ids = [s["id"] for s in st["sections"]]
    assert [i for i in ids if i in core] == core      # other packages' sections may sit between
    event = next(s for s in st["sections"] if s["id"] == "event")
    assert "event.conference_name" in event["settings"] and "event.banner_logo_scale" not in event["settings"]


def test_state_applies_defaults(run_manager, starter_copy):
    (starter_copy / "event.json").write_text('{"format_version": 1, "event": {"conference_name": "XYZ"}}')
    st = run_manager(starter_copy).state()
    assert st["settings"]["event"]["conference_name"] == "XYZ"
    assert st["settings"]["registration"]["status"] == "closed"
    assert st["settings"]["dates"]["offsets"]["qualification"] == -1


def test_state_reports_problems_with_keys(run_manager, starter_copy):
    data = json.loads((starter_copy / "event.json").read_text())
    data["event"]["conference_logo"] = "images/missing.png"
    (starter_copy / "event.json").write_text(json.dumps(data))
    st = run_manager(starter_copy).state()
    p = next(p for p in st["problems"] if p["key"] == "event.conference_logo")
    assert p == {"level": "error", "where": "event.json: event.conference_logo", "file": "event.json",
                 "key": "event.conference_logo", "message": "file not found: images/missing.png"}


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------

def test_save_and_read_back(client, example_copy, hashes):
    before = hashes(example_copy, skip={"event.json"})
    raw_before = json.loads((example_copy / "event.json").read_text())
    r = client.save({"event.conference_name": "IROS-X", "event.contact_email": "x@example.org"})
    assert r.status == 200, r.text
    body = r.json()
    assert body["mtime"] == (example_copy / "event.json").stat().st_mtime
    assert body["settings"]["event"]["conference_name"] == "IROS-X"
    assert body["warnings"] == []
    st = client.state()
    assert st["settings"]["event"]["conference_name"] == "IROS-X"
    assert st["mtimes"]["event.json"] == body["mtime"]
    raw_after = json.loads((example_copy / "event.json").read_text())
    assert raw_after["event"]["contact_email"] == "x@example.org"
    raw_before["event"]["conference_name"] = "IROS-X"
    raw_before["event"]["contact_email"] = "x@example.org"
    assert raw_after == raw_before                       # nothing else in event.json changed
    assert hashes(example_copy, skip={"event.json"}) == before   # no other file changed
    assert not list(example_copy.glob(".event.json.*"))  # no temporary file left


def test_save_keeps_the_shape_of_a_sparse_file(run_manager, starter_copy):
    (starter_copy / "event.json").write_text('{"format_version": 1, "event": {"year": "2030"}}\n')
    c = run_manager(starter_copy)
    assert c.save({"results.placeholder_text": "Soon."}).status == 200
    assert json.loads((starter_copy / "event.json").read_text()) == {
        "format_version": 1, "event": {"year": "2030"}, "results": {"placeholder_text": "Soon."}}


@pytest.mark.parametrize("section", FORM_SECTIONS, ids=lambda s: s.id)
def test_every_settings_section_saves(client, example_copy, section, hashes):
    st = client.state()
    keys = section_keys(section)
    values = {k: changed_value(k, schema._get_path(st["settings"], k)) for k in keys}
    others = hashes(example_copy, skip={"event.json"})
    r = client.save(values)
    assert r.status == 200, r.text
    after = client.state()["settings"]
    for k, v in values.items():
        got = schema._get_path(after, k)
        if schema.FIELD_BY_KEY[k].type == "list":
            # the loader fills in item defaults; compare the keys that were sent
            assert [{i: e[i] for i in x} for x, e in zip(v, got)] == v
        else:
            assert got == v, k
    untouched = {f.key for f in schema.FIELDS} - set(keys)
    for k in untouched:
        assert schema._get_path(after, k) == schema._get_path(st["settings"], k), k
    assert hashes(example_copy, skip={"event.json"}) == others


def test_validation_error_writes_nothing(client, example_copy):
    path = example_copy / "event.json"
    text, mtime = path.read_bytes(), path.stat().st_mtime
    r = client.save({"event.contact_email": "not an email", "event.year": "2031"})
    assert r.status == 422
    body = r.json()
    assert [p["key"] for p in body["problems"] if p["level"] == "error"] == ["event.contact_email"]
    assert "not an email address" in body["problems"][0]["message"]
    assert path.read_bytes() == text and path.stat().st_mtime == mtime


@pytest.mark.parametrize("values, key", [
    ({"dates.offsets.qualification": "soon"}, "dates.offsets.qualification"),
    ({"dates.race_day": "30/09/2026"}, "dates.race_day"),
    ({"registration.status": "maybe"}, "registration.status"),
    ({"event.domain": "https://x.org/"}, "event.domain"),
    ({"registration.show_participants": "yes"}, "registration.show_participants"),
    ({"home.sponsors": [{"name": "A", "logo": "../x.png"}]}, "home.sponsors[0].logo"),
    ({"organizers": [{"name": "A", "shoe_size": "9"}]}, "organizers[0].shoe_size"),
])
def test_invalid_values_answer_422_with_the_key(client, example_copy, values, key):
    text = (example_copy / "event.json").read_bytes()
    r = client.save(values)
    assert r.status == 422, r.text
    assert key in [p["key"] for p in r.json()["problems"]]
    assert (example_copy / "event.json").read_bytes() == text


def test_unknown_or_partial_keys_are_refused(client, example_copy):
    text = (example_copy / "event.json").read_bytes()
    for values in ({"made_up": 1}, {"event": {"year": "2000"}}, {"event.made_up": "x"}):
        r = client.save(values)
        assert r.status == 422
        assert r.json()["problems"][0]["message"] == "not a setting of event.json"
    assert (example_copy / "event.json").read_bytes() == text


def test_warnings_do_not_block_a_save(client):
    r = client.save({"event.conference_url": "www.example.org"})
    assert r.status == 200
    assert [w["key"] for w in r.json()["warnings"]] == ["event.conference_url"]


def test_problems_elsewhere_do_not_block_a_save(run_manager, starter_copy):
    data = json.loads((starter_copy / "event.json").read_text())
    data["event"]["contact_email"] = "broken"
    (starter_copy / "event.json").write_text(json.dumps(data))
    c = run_manager(starter_copy)
    assert c.save({"results.placeholder_text": "Later."}).status == 200


def test_changed_on_disk_answers_409(client, example_copy):
    path = example_copy / "event.json"
    loaded = client.state()["mtimes"]["event.json"]
    edited = path.read_text().replace('"IROS"', '"EDITED"')
    path.write_text(edited)
    os.utime(path, (loaded + 5, loaded + 5))
    r = client.save({"event.year": "2040"}, expected_mtime=loaded)
    assert r.status == 409
    body = r.json()
    assert body["file"] == "event.json" and body["current_mtime"] == loaded + 5
    assert "changed on disk" in body["error"]
    assert path.read_text() == edited


def test_removed_file_answers_409(client, example_copy):
    loaded = client.state()["mtimes"]["event.json"]
    (example_copy / "event.json").rename(example_copy / "moved.json")
    r = client.save({"event.year": "2040"}, expected_mtime=loaded)
    assert r.status == 409
    assert not (example_copy / "event.json").exists()


def test_two_saves_in_a_row_with_returned_mtime(client):
    first = client.save({"event.year": "2041"})
    assert first.status == 200
    second = client.post("/api/settings", {"section": "event", "values": {"event.location": "Elsewhere"},
                                           "expected_mtime": first.json()["mtime"]})
    assert second.status == 200
    stale = client.post("/api/settings", {"section": "event", "values": {"event.location": "Again"},
                                          "expected_mtime": first.json()["mtime"]})
    assert stale.status == 409


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"values": []}', b'{"values": {}}',
                                  b'{"values": {"event.year": "1"}, "expected_mtime": "x"}'])
def test_malformed_save_requests(client, body):
    r = client.post("/api/settings", body=body, headers={"Content-Type": "application/json"})
    assert r.status == 400


# ---------------------------------------------------------------------------
# Dates, check, files
# ---------------------------------------------------------------------------

def test_dates_preview_uses_unsaved_values(client, example_copy):
    text = (example_copy / "event.json").read_bytes()
    r = client.post("/api/dates/preview", {"race_day": "2027-06-01",
                                           "offsets": {"qualification": -1, "orientation_1": -66}})
    assert r.status == 200
    dates = r.json()["dates"]
    assert dates["race"] == {"date": "2027-06-01", "display": "June 1st"}
    assert dates["qualification"]["date"] == "2027-05-31"
    assert dates["orientation_1"]["display"] == "March 27th"
    assert client.post("/api/dates/preview", {"race_day": "nope", "offsets": {}}).json() == {"dates": {}}
    bad = client.post("/api/dates/preview", {"race_day": "2027-06-01", "offsets": {"qualification": "x"}})
    assert "qualification" not in bad.json()["dates"]
    assert (example_copy / "event.json").read_bytes() == text


def test_check_route(client, example_copy):
    assert client.get("/api/check").json() == {"problems": []}
    # The hero photo is images/banner.jpg, or .png (docs/design.md, "The brand layer"),
    # needed only when the hero video is off.
    (example_copy / "images" / "banner.jpg").unlink()
    keys = [p["where"] for p in client.get("/api/check").json()["problems"]]
    assert "images/banner.jpg" not in keys
    settings = json.loads((example_copy / "event.json").read_text())
    settings["home"]["hero_video"] = False
    (example_copy / "event.json").write_text(json.dumps(settings))
    keys = [p["where"] for p in client.get("/api/check").json()["problems"]]
    assert "images/banner.jpg" in keys


def test_list_files(client, example_copy):
    r = client.get("/api/files?dir=images/organizers")
    assert r.status == 200
    body = r.json()
    assert body["dir"] == "images/organizers" and body["exists"] is True
    names = [f["name"] for f in body["files"]]
    assert "rahul.jpeg" in names
    entry = next(f for f in body["files"] if f["name"] == "rahul.jpeg")
    assert entry["path"] == "images/organizers/rahul.jpeg" and entry["type"] == "file"
    assert entry["size"] == (example_copy / entry["path"]).stat().st_size
    top = client.get("/api/files?dir=images").json()["files"]
    assert {"name": "organizers", "type": "dir"}.items() <= next(f for f in top if f["name"] == "organizers").items()
    assert client.get("/api/files?dir=images/none").json() == {"dir": "images/none", "exists": False, "files": []}
    assert client.get("/api/files?dir=event.json").status == 400


def test_list_files_hides_private_and_hidden(client, example_copy):
    (example_copy / "private").mkdir()
    (example_copy / "private" / "secret.csv").write_text("a@b.c")
    (example_copy / ".git").mkdir()
    names = [f["name"] for f in client.get("/api/files?dir=").json()["files"]]
    assert "private" not in names and ".git" not in names and "images" in names


# ---------------------------------------------------------------------------
# Build and the built site
# ---------------------------------------------------------------------------

def test_build_and_serve_the_site(client, example_copy):
    r = client.post("/api/build")
    assert r.status == 200, r.text
    report = r.json()["report"]
    assert report["pages"], report
    assert report["out_dir"] == "docs"
    for key in ("written", "removed", "unchanged", "warnings"):
        assert key in report
    page = report["pages"][0]
    served = client.content(f"docs/{page}")          # the content origin, not the manager's
    assert served.status == 200
    assert served.body == (example_copy / "docs" / page).read_bytes()
    assert "sandbox" in served.headers["content-security-policy"]
    index = client.content("docs/")
    assert index.status == 200 and index.body == (example_copy / "docs" / "index.html").read_bytes()
    assert client.get(f"/site/{page}").status == 404
    assert client.state()["built"] is True


def test_site_before_build(client):
    assert client.content("docs/index.html").status == 404


def test_build_failure_is_reported(client, monkeypatch):
    import event_tools.site.build as site_build

    def broken(event_dir, out_dir=None):
        raise RuntimeError("template exploded")

    monkeypatch.setattr(site_build, "build", broken)
    r = client.post("/api/build")
    assert r.status == 500
    assert "template exploded" in r.json()["error"]
    assert "RuntimeError" in r.json()["detail"]


def test_event_files_are_served_for_previews(client, example_copy):
    r = client.content("images/IROS.png")
    assert r.status == 200
    assert r.body == (example_copy / "images" / "IROS.png").read_bytes()
    assert r.headers["content-type"] == "image/png"
    assert "sandbox" in r.headers["content-security-policy"]
    assert client.content("maps/IROS2026.yaml").status == 200
    assert client.content("images/organizers/Mohamed.jpeg").status == 200
    assert client.content("images/nothing.png").status == 404
    assert client.content("images%2Forganizers%2Frahul.jpeg").status == 200
    assert client.get("/files/images/IROS.png").status == 404     # never on the manager origin


def test_head_requests(client):
    r = client.request("HEAD", "/api/state")
    assert r.status == 200 and r.body == b"" and int(r.headers["content-length"]) > 0
    assert client.request("HEAD", "/api/state", token=None).status == 401


def test_unknown_api_route(client):
    assert client.get("/api/nothing").status == 404
    assert client.get("/api/settings").status == 405
    assert client.get("/nothing", token=None).status == 404
