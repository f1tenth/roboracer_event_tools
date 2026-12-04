"""The generated format document is current; the bundled events hold no private data."""

from __future__ import annotations

import json
import re

from event_tools.event import schema

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")


def test_event_format_doc_is_current(repo):
    committed = (repo / "docs" / "event-format.md").read_text(encoding="utf-8")
    assert committed == schema.to_markdown(), (
        "docs/event-format.md is stale: run `uv run python -m event_tools.event.schema`")


def _text_files(folder):
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or ".venv" in path.parts:
            continue
        try:
            yield path, path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # images, videos


def test_only_published_email_addresses(repo, reference_dir):
    published = set()
    for _, text in _text_files(reference_dir):
        published |= set(EMAIL_RE.findall(text))
    allowed = published.copy()
    for folder in ("examples", "starter"):
        for event_json in (repo / folder).rglob("event.json"):
            allowed.add(json.loads(event_json.read_text())["event"]["contact_email"])
    seen = {}
    for folder in ("examples", "starter"):
        for path, text in _text_files(repo / folder):
            for address in EMAIL_RE.findall(text):
                seen.setdefault(address, path)
    unexpected = {a: str(p) for a, p in seen.items() if a not in allowed}
    assert unexpected == {}, f"email addresses that no published page shows: {unexpected}"
    assert "contact@roboracer.ai" in seen


def test_no_private_folders_or_certification_data(repo):
    for folder in ("examples", "starter"):
        assert not list((repo / folder).rglob("private")), folder
        for path, text in _text_files(repo / folder):
            if path.suffix == ".json":
                data = json.loads(text)
                assert not (isinstance(data, dict) and "certification" in data), path
                for key in ("csv_paths", "ticks", "member_overrides", "manual_teams"):
                    assert f'"{key}"' not in text, path


def test_teams_hold_only_names(example_dir):
    teams = json.loads((example_dir / "teams.json").read_text())["teams"]
    for team in teams:
        assert set(team) == {"id", "name", "affiliation", "members"}
        assert not any("@" in m for m in team["members"])
