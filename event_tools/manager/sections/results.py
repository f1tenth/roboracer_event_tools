"""Results: the placeholder, the standings introduction and the time-trial link."""

ID = "results"
TITLE = "Results"
ORDER = 60
SCRIPT = "settings_form.js"
HELP = "The Results page. The standings and the bracket come from bracket.json."

FORM = [
    ("Placeholder", [
        "results.show_placeholder",
        "results.placeholder_text",
    ]),
    ("Standings and links", [
        "results.intro_text",
        "results.time_trial_sheet_link",
    ]),
]
