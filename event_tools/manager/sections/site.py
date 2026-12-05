"""Site: build the site into docs/, preview it, and list what `check` finds.

The build itself is the manager's own route (POST /api/build), so this section
registers no routes of its own.
"""

ID = "site"
TITLE = "Site"
ORDER = 120
SCRIPT = "site.js"
HELP = "Build the site into docs/ and preview it. Building does not publish anything."
