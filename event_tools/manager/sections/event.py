"""Event: the conference, its venue, the contact address and the site's domain."""

ID = "event"
TITLE = "Event"
ORDER = 10
SCRIPT = "settings_form.js"
HELP = "The conference that hosts the race, its venue, and how to reach the organizers."

FORM = [
    ("Conference", [
        "event.conference_name",
        "event.conference_full_name",
        "event.year",
        "event.race_number",
        "event.conference_dates",
        "event.conference_url",
        {"key": "event.conference_logo", "folder": "images"},
    ]),
    ("Venue", [
        "event.venue_name",
        "event.location",
        "event.venue_url",
    ]),
    ("Contact and address", [
        "event.contact_email",
        "event.domain",
    ]),
]
