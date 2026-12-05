"""Timeline: the four competition days and the two online orientations."""

from ...event.schema import COMPETITION_DAYS

ID = "timeline"
TITLE = "Timeline"
ORDER = 30
SCRIPT = "settings_form.js"
HELP = ("Rows of the Timeline page. Each date is computed from the Dates section unless "
        "an override is set.")


def _day(key: str, label: str, text: str) -> dict:
    return {"title": label, "help": f"Timeline row: {text}.", "fields": [
        {"key": f"competition_days.{key}.enabled", "label": "Shown on the timeline", "help": ""},
        {"key": f"competition_days.{key}.date_override", "label": "Date override", "date": key},
        {"key": f"competition_days.{key}.time_display", "label": "Time"},
    ]}


def _orientation(key: str, title: str) -> tuple:
    return (title, [
        f"{key}.description",
        {"key": f"{key}.date_override", "date": key},
        f"{key}.time_display",
        f"{key}.zoom_link",
        f"{key}.slides_link",
        f"{key}.video_link",
    ])


FORM = [
    *[_day(key, label, text) for key, label, text in COMPETITION_DAYS],
    _orientation("orientation_1", "Orientation 1"),
    _orientation("orientation_2", "Orientation 2"),
]
