"""The browser UI: self-contained files, and a smoke test in headless Chrome."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from event_tools.manager import registry

UI = registry.UI_DIR


def ui_files():
    return sorted(p for p in UI.rglob("*") if p.is_file())


def test_ui_requests_no_other_host():
    for path in ui_files():
        text = path.read_text(encoding="utf-8")
        for url in re.findall(r"(?:https?:)?//[A-Za-z0-9.-]+\.[A-Za-z]{2,}[^\s\"'`)]*", text):
            assert "w3.org" in url, f"{path.relative_to(UI)} refers to {url}"
        assert not re.search(r"@import\s+url\(\s*['\"]?https?:", text), path


def test_every_section_script_exists():
    for section in registry.discover():
        assert section.error is None, section.error
        assert (UI / "sections" / section.script).is_file()


def field(soup, name):
    el = soup.find(attrs={"name": name})
    assert el is not None, f"no field named {name}"
    return el


def test_event_section_in_chrome(client, chrome):
    dom = chrome(f"{client.server.url}#event")
    soup = BeautifulSoup(dom, "html.parser")
    assert field(soup, "event.conference_name")["value"] == "IROS"
    assert field(soup, "event.contact_email")["value"] == "contact@roboracer.ai"
    label = soup.find("label", attrs={"for": field(soup, "event.conference_name")["id"]})
    assert label.get_text() == "Conference acronym"
    nav = [a.get_text(" ", strip=True) for a in soup.select("#nav a")]
    assert nav == ["Event", "Dates", "Timeline", "Registration", "Home", "Results", "Resources", "Site"]
    assert soup.select_one('#nav a[aria-current="page"]').get_text(strip=True) == "Event"
    assert "IROS 2026" in soup.select_one("#event-name").get_text()
    thumb = soup.select_one('[data-key="event.conference_logo"] .thumb img')
    assert thumb["src"] == "/files/images/IROS.png"


def test_other_sections_in_chrome(client, chrome):
    home = BeautifulSoup(chrome(f"{client.server.url}#home"), "html.parser")
    organizers = home.select('[data-key="organizers"] .list-item')
    assert len(organizers) == 10
    assert organizers[0].select_one(".item-title").get_text() == "Rahul Mangharam"
    assert field(home, "organizers[0].name")["value"] == "Rahul Mangharam"
    assert "The main focus" in field(home, "home.format_text").get_text()

    dates = BeautifulSoup(chrome(f"{client.server.url}#dates"), "html.parser")
    cells = [td.get_text(" ", strip=True) for td in dates.select(".dates-table td")]
    assert any("September 30th" in c for c in cells) and "Race day" in cells

    timeline = BeautifulSoup(chrome(f"{client.server.url}#timeline"), "html.parser")
    hint = timeline.select_one('[data-key="competition_days.track_setup.date_override"] .date-hint')
    assert "September 27th" in hint.get_text()

    site = BeautifulSoup(chrome(f"{client.server.url}#site"), "html.parser")
    assert site.find("button", string="Build the site") is not None
    assert "No problems found." in site.get_text()


def test_page_without_token_says_what_to_do(client, chrome):
    dom = chrome(f"{client.server.base_url}/#event")
    assert "Open the address from the terminal" in dom
    assert "IROS" not in BeautifulSoup(dom, "html.parser").select_one("main").get_text()
