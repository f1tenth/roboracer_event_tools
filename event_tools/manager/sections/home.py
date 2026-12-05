"""Home: the race-format paragraph, the sponsors and the organizers."""

ID = "home"
TITLE = "Home"
ORDER = 50
SCRIPT = "settings_form.js"
HELP = "What the home page says about the race, and who sponsors and organizes it."

FORM = [
    ("Race format", ["home.format_text"]),
    ("Sponsors", [
        {"key": "home.sponsors", "item_label": "sponsor", "folder": "images/sponsors"},
    ]),
    ("Organizers", [
        {"key": "organizers", "item_label": "organizer", "folder": "images/organizers"},
    ]),
]
