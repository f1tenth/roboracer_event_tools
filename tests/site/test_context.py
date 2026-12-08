"""The template context: computed dates and every setting that switches part of a page
on or off. Events are changed in memory only."""

from __future__ import annotations

import pytest
from bs4 import BeautifulSoup

from event_tools.event.load import load_event, new_event, save_teams
from event_tools.site import context as ctx_mod
from event_tools.site.build import render_pages

TOP_LEVEL = {"site", "dates", "home", "timeline", "schedule", "resources", "registration",
             "results", "gallery", "rules", "pages"}


def context(event) -> dict:
    warnings: list[str] = []
    ctx = ctx_mod.build_context(event, warnings)
    ctx["_warnings"] = warnings
    return ctx


def pages(event) -> dict[str, str]:
    return render_pages(event, [])[1]


def page_soup(event, name: str) -> BeautifulSoup:
    return BeautifulSoup(pages(event)[name], "html.parser")


# ---------------------------------------------------------------------------
# Shape and dates
# ---------------------------------------------------------------------------

def test_top_level_names(example_event):
    ctx = context(example_event)
    assert set(ctx) - {"_warnings"} == TOP_LEVEL
    assert ctx["_warnings"] == []


def test_context_is_plain_data(example_event):
    def check(value, where="ctx"):
        if isinstance(value, dict):
            for k, v in value.items():
                assert isinstance(k, str), where
                check(v, f"{where}.{k}")
        elif isinstance(value, list):
            for n, v in enumerate(value):
                check(v, f"{where}[{n}]")
        else:
            assert value is None or type(value) in (str, int, float, bool), f"{where}: {type(value)}"
    check(context(example_event))


def test_computed_dates(example_event):
    dates = context(example_event)["dates"]
    assert dates["race"] == {"date": "2026-09-30", "display": "September 30th"}
    assert dates["registration_open"]["display"] == "June 9th"
    assert dates["orientation_1"]["date"] == "2026-08-26"
    assert dates["registration_closes"]["display"] == "September 12th"
    assert dates["qualification"]["display"] == "September 29th"


def test_timeline_rows(example_event):
    rows = context(example_event)["timeline"]
    assert [r["date"]["text"] for r in rows] == [
        "August 11th", "August 26th, 11:00 AM - 12:00 PM ET", "September 18th",
        "September 16th, 3:00 PM - 4:00 PM ET", "September 27th", "September 28th",
        "September 29th", "September 30th",
    ]
    # Overridden registration dates show the computed date struck through.
    assert rows[0]["date"]["struck"] == "June 9th"
    assert rows[2]["date"]["struck"] == "September 12th"
    assert rows[1]["date"]["struck"] == ""
    assert [t["text"] for t in rows[2]["title"]] == [
        "Registration Closes", "Video Demonstration Due", "Hardware List Due"]
    assert rows[1]["links"] == [{"text": "Slides & Video", "url": example_event.settings[
        "orientation_1"]["slides_link"]}]


def test_timeline_follows_the_race_day(example_event, set_setting):
    set_setting(example_event.settings, "dates.race_day", "2027-06-01")
    set_setting(example_event.settings, "registration.open_date_override", "")
    rows = context(example_event)["timeline"]
    assert rows[0]["date"] == {"struck": "", "text": "February 8th"}
    assert rows[-1]["date"]["text"] == "June 1st"


def test_bad_race_day_is_a_warning(example_event, set_setting):
    set_setting(example_event.settings, "dates.race_day", "soon")
    ctx = context(example_event)
    assert ctx["dates"] == {}
    assert any("race_day" in w for w in ctx["_warnings"])
    assert ctx["timeline"][0]["date"]["text"] == "August 11th"  # the override still shows


# ---------------------------------------------------------------------------
# Overrides
# ---------------------------------------------------------------------------

def test_orientation_override_and_meeting_link(example_event, set_setting):
    set_setting(example_event.settings, "orientation_1.date_override", "August 28th")
    set_setting(example_event.settings, "orientation_1.zoom_link", "https://zoom.example/o1")
    set_setting(example_event.settings, "orientation_1.video_link", "")
    row = context(example_event)["timeline"][1]
    assert row["date"] == {"struck": "August 26th, 11:00 AM - 12:00 PM ET",
                           "text": "August 28th, 11:00 AM - 12:00 PM ET"}
    assert row["title"][0]["url"] == "https://zoom.example/o1"
    assert [link["text"] for link in row["links"]] == ["Slide", "Video"]
    assert row["links"][1]["url"] == ""
    html = pages(example_event)["timeline.html"]
    assert '<s class="struck">August 26th, 11:00 AM - 12:00 PM ET</s>' in html
    assert 'href="https://zoom.example/o1"' in html


def test_competition_day_override_and_switch(example_event, set_setting):
    set_setting(example_event.settings, "competition_days.race.date_override", "October 1st")
    set_setting(example_event.settings, "competition_days.race.time_display", "9:00 AM")
    set_setting(example_event.settings, "competition_days.team_training.enabled", False)
    rows = context(example_event)["timeline"]
    assert len(rows) == 7
    assert rows[-1]["date"] == {"struck": "", "text": "October 1st, 9:00 AM"}
    assert "Training/practice sessions" not in pages(example_event)["timeline.html"]


def test_no_form_links_drop_the_deadlines(example_event, set_setting):
    set_setting(example_event.settings, "registration.video_demo_form_link", "")
    set_setting(example_event.settings, "registration.hardware_list_form_link", "")
    set_setting(example_event.settings, "registration.form_link", "")
    rows = context(example_event)["timeline"]
    assert [t["text"] for t in rows[2]["title"]] == ["Registration Closes"]
    assert rows[0]["title"] == [{"text": "Registration Opens", "url": ""}]


# ---------------------------------------------------------------------------
# Switches
# ---------------------------------------------------------------------------

def test_sim_racing_on(example_event):
    ctx = context(example_event)
    assert ctx["home"]["sim"]["edition"] == "6th"
    assert ctx["registration"]["sim"]["registration_url"]
    html = pages(example_event)
    assert "6th RoboRacer Sim Racing League" in html["index.html"]
    assert "To register in the 6th RoboRacer Sim Racing League" in html["registration.html"]
    assert "This simulator will be used for the" in html["roboracer_resources.html"]


def test_sim_racing_off(example_event, set_setting):
    set_setting(example_event.settings, "sim_racing.enabled", False)
    ctx = context(example_event)
    assert ctx["home"]["sim"] is None and ctx["registration"]["sim"] is None
    html = pages(example_event)
    assert "Sim Racing League" not in html["index.html"]
    assert "Sim Racing" not in html["registration.html"]
    assert "This simulator can be used to prototype" in html["roboracer_resources.html"]


def test_participants_shown(example_event, set_setting):
    set_setting(example_event.settings, "registration.show_participants", True)
    ctx = context(example_event)
    first = example_event.teams[0]
    assert ctx["registration"]["participants"][0] == {
        "name": first["name"], "affiliation": first["affiliation"],
        "members": ", ".join(first["members"])}
    s = page_soup(example_event, "registration.html")
    section = s.find("div", class_="participants")
    assert not section.has_attr("hidden")
    rows = section.find("tbody").find_all("tr")
    assert len(rows) == len(example_event.teams)
    assert rows[0].find_all("td")[2].get_text() == ", ".join(first["members"])


def test_participants_hidden(example_event):
    assert example_event.settings["registration"]["show_participants"] is False
    s = page_soup(example_event, "registration.html")
    section = s.find("div", class_="participants")
    assert section.has_attr("hidden")
    assert section.find("h3", id="participants") is not None
    assert section.find("tbody").find_all("tr") == []
    assert example_event.teams[0]["members"][0] not in str(s)


def test_registration_open(example_event, set_setting):
    set_setting(example_event.settings, "registration.status", "open")
    s = page_soup(example_event, "registration.html")
    buttons = {a.get_text(): a.get("href") for a in s.select("main .actions a.button")}
    reg = example_event.settings["registration"]
    assert buttons == {"Registration Open": reg["form_link"], "Submit Video": reg["video_demo_form_link"],
                       "Submit Hardware List": reg["hardware_list_form_link"]}


def test_registration_open_without_links(example_event, set_setting):
    set_setting(example_event.settings, "registration.status", "open")
    set_setting(example_event.settings, "registration.form_link", "")
    set_setting(example_event.settings, "registration.video_demo_form_link", "")
    s = page_soup(example_event, "registration.html")
    buttons = {a.get_text(): a.get("href") for a in s.select("main .actions a.button")}
    assert buttons == {"Registration Closed": None, "Submit Video": None,
                       "Submit Hardware List": example_event.settings["registration"]["hardware_list_form_link"]}


def test_registration_closed(example_event):
    s = page_soup(example_event, "registration.html")
    buttons = s.select("main .actions a.button")
    assert [a.get_text() for a in buttons] == ["Registration Closed", "Submit Video", "Submit Hardware List"]
    assert all(a.get("href") is None and "is-disabled" in a["class"] and a["aria-disabled"] == "true"
               for a in buttons)


def test_fee_note(example_event, set_setting):
    set_setting(example_event.settings, "registration.fee_note", "Fees: **none** at {{ conference }}.")
    assert "Fees: <strong>none</strong> at IROS 2026." in pages(example_event)["registration.html"]


@pytest.mark.parametrize("show", [True, False])
def test_results_placeholder(example_event, set_setting, show):
    set_setting(example_event.settings, "results.show_placeholder", show)
    html = pages(example_event)["results.html"]
    assert ("Results will be posted after the competition." in html) is show


def test_results_intro_and_time_trial(example_event, set_setting):
    s = page_soup(example_event, "results.html")
    assert s.find("h3", id="final-standings") is not None
    assert "Congratulations to <strong>CarBonara</strong>" in str(s)
    assert "TIME TRIAL" not in str(s)
    set_setting(example_event.settings, "results.intro_text", "")
    set_setting(example_event.settings, "results.time_trial_sheet_link", "https://sheet.example/tt")
    s = page_soup(example_event, "results.html")
    assert s.find("h3", id="final-standings") is None
    assert s.find("a", href="https://sheet.example/tt").get_text() == "Mapping Schedule, Qualification"
    assert s.find("a", href="photos.html") is not None


def test_results_holds_the_bracket_block(example_event):
    from event_tools.bracket import render
    block = render.results_block(example_event)
    assert block and block in pages(example_event)["results.html"]


def test_conference_logo(example_event, set_setting):
    assert context(example_event)["home"]["logo"] == {"src": "images/IROS.png",
                                                      "url": "https://2026.ieee-iros.org"}
    s = page_soup(example_event, "index.html")
    # Over the hero photo only (tests/reference/compare.py, intended difference 8)
    assert [a["href"] for a in s.select("a.logo-plate")] == ["https://2026.ieee-iros.org"]
    assert [img["src"] for img in s.select("section.hero a.logo-plate img")] == ["images/IROS.png"]
    assert s.select('[data-compare="content"] img[src="images/IROS.png"]') == []
    set_setting(example_event.settings, "event.conference_logo", "")
    assert context(example_event)["home"]["logo"] is None
    assert "logo-plate" not in pages(example_event)["index.html"]


def test_organizers(example_event, set_setting):
    rows = context(example_event)["home"]["organizer_rows"]
    assert [len(r) for r in rows] == [4, 4, 2]
    assert ">Organizers</h2>" in pages(example_event)["index.html"]
    set_setting(example_event.settings, "organizers", [])
    assert context(example_event)["home"]["organizer_rows"] == []
    assert ">Organizers</h2>" not in pages(example_event)["index.html"]


def test_hero_video(example_event, set_setting):
    """By default the hero plays roboracer.ai's clips over their poster (hero.js)."""
    home = context(example_event)["home"]
    assert home["hero_image"] == ctx_mod.HERO_POSTER and home["hero_loop_from"] == 1
    assert [len(clip) for clip in home["hero_clips"]] == [4, 2, 2, 2, 4]
    assert all(s["src"].startswith(ctx_mod.HERO_MEDIA_BASE) and s["src"].endswith(".mp4")
               for clip in home["hero_clips"] for s in clip)
    s = page_soup(example_event, "index.html")
    hero = s.select_one("section.hero")
    assert "hero--video" in hero["class"] and len(hero.select(".hero__footage video")) == 2
    clips = hero.select_one("template.hero__clips")
    assert clips["data-loop-from"] == "1"
    first = clips.select_one("div").select("source")
    assert [(x["data-width"], x["data-mbps"], x["data-bytes"]) for x in first] == [
        ("960", "1.56", "979877"), ("1280", "3.17", "1984079"), ("1920", "7.89", "4939005"),
        ("2560", "11.39", "7132201")]
    assert hero.select_one("button.hero__pause[hidden]") is not None
    assert s.select_one(f'script[src="{ctx_mod.ASSETS["hero_js"]}"]') is not None
    # Off: the photo, and no script
    set_setting(example_event.settings, "home.hero_video", False)
    s = page_soup(example_event, "index.html")
    assert s.select_one(".hero__photo")["src"] == "images/banner.jpg"
    assert s.select(".hero__footage, template.hero__clips, .hero__pause, .hero--video") == []
    assert s.select_one(f'script[src="{ctx_mod.ASSETS["hero_js"]}"]') is None


def test_intro_and_about_image(example_event, set_setting):
    s = page_soup(example_event, "index.html")
    intro = s.select_one("p.home-about__intro")
    assert intro.strong.get_text() == "Fast cars, no drivers."
    assert "race it at IROS 2026." in intro.get_text()
    assert s.select_one(".home-about__media img")["src"] == "assets/roboracer/car.webp"
    assert s.select(".home-kicker") == []   # no "About the race" line
    set_setting(example_event.settings, "home.intro", "**Hello** {{ race_number }} race.")
    set_setting(example_event.settings, "home.about_image", "images/IROS.png")
    set_setting(example_event.settings, "home.about_image_alt", "The IROS logo")
    s = page_soup(example_event, "index.html")
    assert str(s.select_one("p.home-about__intro")) == (
        '<p class="home-about__intro" data-compare="skip"><strong>Hello</strong> 31st race.</p>')
    img = s.select_one(".home-about__media img")
    assert (img["src"], img["alt"]) == ("images/IROS.png", "The IROS logo")
    # A picture that is not a published file: the car, with a warning
    set_setting(example_event.settings, "home.about_image", "images/missing.png")
    ctx = context(example_event)
    assert ctx["home"]["about_image"]["src"] == "assets/roboracer/car.webp"
    assert any("home.about_image" in w for w in ctx["_warnings"])


def test_sponsors(example_event, set_setting):
    s = page_soup(example_event, "index.html")
    logos = s.select(".sponsor-row a.sponsor-row__item")
    assert [(a["href"], a.img["src"], a.img["alt"]) for a in logos] == [
        ("https://tier4.co.jp/en/", "images/sponsors/tierIV.png", "TIER IV"),
        ("https://autoware.org/", "images/sponsors/autoware.png", "Autoware")]
    set_setting(example_event.settings, "home.sponsors", [])
    assert "Sponsored by" not in pages(example_event)["index.html"]


def test_venue_without_link(example_event, set_setting):
    set_setting(example_event.settings, "event.venue_url", "")
    hero = page_soup(example_event, "index.html").find("section", class_="hero")
    assert hero.find("a", string="David L. Lawrence Convention Center") is None
    assert "David L. Lawrence Convention Center, Pittsburgh, PA, United States" in hero.get_text()


def test_contact_email_in_the_footer(example_event, set_setting):
    s = page_soup(example_event, "faq.html")
    email = s.select_one('.site-footer__social a[href="mailto:contact@roboracer.ai"]')
    assert email is not None and email.get_text() == "Email" and email.find("svg") is not None
    set_setting(example_event.settings, "event.contact_email", "")
    labels = [a.get_text() for a in page_soup(example_event, "faq.html").select(".site-footer__social a")]
    assert labels == ["X (Twitter)", "RoboRacer website", "Slack", "GitHub"]


def test_navigation_lists_the_eight_pages_and_marks_the_current_one(example_event):
    html = pages(example_event)
    eight = ["About", "Timeline", "Schedule", "Race Resources", "Getting Started", "Registration",
             "Results", "Photos"]
    for name, label, current in (("index.html", "About", "page"), ("faq.html", "Race Resources", "true"),
                                 ("rules.html", "Race Resources", "true"),
                                 ("registration.html", "Registration", "page"),
                                 ("photos.html", "Photos", "page")):
        soup = BeautifulSoup(html[name], "html.parser")
        links = soup.select("header.site-bar nav#site-nav a")
        assert [a.get_text() for a in links] == eight, name
        assert [a["href"] for a in links] == [href for _, _, href in ctx_mod.NAV], name
        marked = [(a.get_text(), a["aria-current"]) for a in links if a.has_attr("aria-current")]
        assert marked == [(label, current)], name
        assert soup.select_one("a.site-brand")["href"] == "index.html"


def test_gallery(example_event):
    g = context(example_event)["gallery"]
    assert g["has_items"] and len(g["videos"]) == 3 and len(g["photos"]) == 45
    assert g["videos"][1]["poster"] == "images/gallery/video/RoboRacer_IROS_Video_02_poster.jpg"
    assert g["photos"][0]["thumb"] == "images/gallery/thumbs/RoboRacer_IROS_001.jpg"
    assert g["photos"][0]["original"].endswith("/photos/original/RoboRacer_IROS_001.jpg")


def test_no_gallery(example_event):
    example_event.gallery = None
    assert context(example_event)["gallery"]["has_items"] is False
    html = pages(example_event)["photos.html"]
    assert "Photos and videos will be posted here after the event." in html
    assert "rr-gallery-grid" not in html


def test_orientation_resources(example_event, set_setting):
    res = context(example_event)["resources"]
    assert [link["text"] for link in res["orientation"]] == ["Orientation Slides and Recordings"]
    set_setting(example_event.settings, "orientation_2.video_link", "https://video.example/o2")
    res = context(example_event)["resources"]
    assert [link["text"] for link in res["orientation"]] == [
        "Orientation 1 Meeting Slides", "Orientation 1 Recording", "Orientation 2 Meeting Slides",
        "Orientation 2 Recording"]


def test_extra_resources_continue_the_list(example_event, set_setting):
    s = page_soup(example_event, "race_resources.html")
    lists = s.select("main ul")
    assert len(lists) == 1
    assert [a["href"] for a in lists[0].find_all("a")][:4] == [
        "rules.html", "competition_rules.html", "faq.html",
        example_event.settings["orientation_1"]["slides_link"]]
    set_setting(example_event.settings, "resources.extra_markdown", "")
    s = page_soup(example_event, "race_resources.html")
    assert len(s.select("main li")) == 4


def test_starter_context(starter_event):
    ctx = context(starter_event)
    assert ctx["_warnings"] == []
    assert ctx["site"]["conference"] == "CONF 2027"
    assert ctx["home"]["logo"] is None and ctx["home"]["sponsors"] == []
    assert ctx["home"]["sim"] is None
    assert ctx["registration"]["show_participants"] is True
    assert ctx["registration"]["participants"] == []
    assert ctx["results"]["show_placeholder"] is True and ctx["results"]["bracket_html"] == ""
    assert ctx["gallery"]["has_items"] is False
    assert ctx["schedule"]["groups"] == [] and ctx["schedule"]["days"] == []


def test_schedule_uses_team_names(tmp_path):
    folder = new_event(tmp_path / "event")
    save_teams(folder, [{"id": "team-a", "name": "Team Alpha", "affiliation": "", "members": []}])
    (folder / "schedule.csv").write_text(
        "Date,Start,End,Session,Group,Team,Notes\n"
        "2027-05-30,9:00,9:20,Regulated Practice,,team-a,\n"
        ",10:00,12:00,Open Practice,A,,\n", encoding="utf-8")
    event = load_event(folder)
    event.settings["schedule"]["groups"] = {"team-a": "A"}
    schedule = context(event)["schedule"]
    assert schedule["groups"] == [{"label": "A", "teams": ["Team Alpha"]}]
    assert schedule["days"][0]["bookings"][0]["rows"] == [{"slot": 1, "time": "09:00 - 09:20",
                                                          "team": "Team Alpha"}]
    assert "team-a" not in str(schedule)
    soup = BeautifulSoup(pages(event)["race_schedule.html"], "html.parser")
    assert soup.find("h5", id="sunday-may-30").get_text() == "Sunday, May 30"
    assert soup.find("h4", id="practice-groups").get_text() == "Practice Groups"


def test_page_titles(example_event):
    html = pages(example_event)
    titles = {name: BeautifulSoup(text, "html.parser").title.get_text() for name, text in html.items()}
    assert titles["index.html"] == "RoboRacer IROS 2026"
    assert titles["faq.html"] == "RoboRacer IROS 2026 | FAQ"
    assert titles["timeline.html"] == "RoboRacer IROS 2026 | Timeline"
    assert titles["multi_car_sim.html"] == "RoboRacer IROS 2026 | Multi-Car Simulation"


def test_shift_headings():
    css = "h1 { a } h2::before { counter-increment: h2; content: counter(h2) } .post h4, th {}"
    assert ctx_mod.shift_headings(css, 1) == \
        "h2 { a } h3::before { counter-increment: h3; content: counter(h3) } .post h5, th {}"
