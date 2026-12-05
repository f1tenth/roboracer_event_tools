"""Registration: status, form links, date overrides, fee note, participants, sim racing."""

ID = "registration"
TITLE = "Registration"
ORDER = 40
SCRIPT = "settings_form.js"
HELP = "The registration status and forms, and the Sim Racing League that runs alongside."

FORM = [
    ("Status and forms", [
        "registration.status",
        "registration.form_link",
        "registration.video_demo_form_link",
        "registration.hardware_list_form_link",
    ]),
    ("Dates", [
        {"key": "registration.open_date_override", "date": "registration_open"},
        {"key": "registration.close_date_override", "date": "registration_closes"},
    ]),
    ("Registration page", [
        "registration.fee_note",
        "registration.show_participants",
    ]),
    ("Sim Racing League", [
        "sim_racing.enabled",
        "sim_racing.edition",
        "sim_racing.website_url",
        "sim_racing.registration_url",
    ]),
]
