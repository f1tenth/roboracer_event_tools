"""Home: the hero video, the introduction, the race format and its picture, the sponsors
and the organizers."""

ID = "home"
TITLE = "Home"
ORDER = 50
SCRIPT = "settings_form.js"
HELP = "What the home page says about the race, and who sponsors and organizes it."

FORM = [
    ("Hero", ["home.hero_video"]),
    ("About the race", [
        "home.intro",
        "home.format_text",
        {"key": "home.about_image", "folder": "images"},
        "home.about_image_alt",
    ]),
    ("Sponsors", [
        {"key": "home.sponsors", "item_label": "sponsor", "folder": "images/sponsors"},
    ]),
    ("Organizers", [
        {"key": "organizers", "item_label": "organizer", "folder": "images/organizers"},
    ]),
]
