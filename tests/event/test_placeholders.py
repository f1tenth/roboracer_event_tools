"""Placeholders: values, expansion, unknown names."""

from __future__ import annotations

import pytest

from event_tools.event import load
from event_tools.event.load import UnknownPlaceholder


@pytest.fixture(scope="module")
def iros(example_dir):
    return load.load_event(example_dir)


def test_values(iros):
    assert load.placeholders(iros) == {
        "conference": "IROS 2026",
        "conference_full": "2026 IEEE/RSJ International Conference on Intelligent Robots and Systems",
        "year": "2026",
        "race_number": "31st",
        "venue": "David L. Lawrence Convention Center",
        "contact_email": "contact@roboracer.ai",
    }


def test_expand(iros):
    text = "The {{ race_number }} race at {{conference}} ({{  year  }}), {{ venue }}. Mail {{ contact_email }}."
    assert load.expand(text, iros) == (
        "The 31st race at IROS 2026 (2026), David L. Lawrence Convention Center. "
        "Mail contact@roboracer.ai.")
    assert load.expand("", iros) == ""
    assert load.expand("no placeholders", iros) == "no placeholders"


def test_expand_the_example_texts(iros):
    out = load.expand(iros.settings["home"]["format_text"], iros)
    assert out.startswith("IROS 2026 will host an in-person competition in the form of the 31st ")
    for page in iros.pages:
        assert "{{" not in load.expand(page.body, iros)


def test_unknown_placeholder_raises(iros):
    with pytest.raises(UnknownPlaceholder) as info:
        load.expand("Hello {{ site.title }}", iros)
    assert info.value.name == "site.title"
    assert "conference" in str(info.value)
    with pytest.raises(UnknownPlaceholder):
        load.expand("{{ Conference }}", iros)


def test_code_is_left_alone():
    """Markdown is scanned on its parsed form: code spans and code blocks are not prose."""
    text = (
        "Run `echo {{ conference }}` or ``{{ x }}``.\n\n"
        "```yaml\nname: {{ anything_goes }}\n{% raw %}\n```\n\n"
        "~~~\n{{ also }}\n~~~\n\n"
        "    {{ indented }}\n\n"
        "After: {{ conference }}\n"
    )
    assert load.markdown_placeholders(text) == ["conference"]
    assert load.text_problems(text, "t") == []


def test_expand_does_not_parse_markdown(iros):
    """expand is for plain text (titles): every placeholder is replaced, backticks or not."""
    assert load.expand("`{{ conference }}`", iros) == "`IROS 2026`"
    with pytest.raises(UnknownPlaceholder):
        load.expand("`{{ x }}`", iros)


def test_text_problems():
    problems = load.text_problems("A {{ venue }} and {{ nope }}. {% link pages/x.md %}\n- ToC\n{:toc}\n", "p")
    messages = [p.message for p in problems]
    assert len(problems) == 3
    assert "unknown placeholder {{ nope }}" in messages[0]
    assert "Jekyll tag" in messages[1]
    assert "[[toc]]" in messages[2]
    assert all(p.level == "error" and p.where == "p" for p in problems)
