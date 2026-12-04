"""`python -m event_tools` is the same as the `event-tools` command."""

import sys

from .cli import main

sys.exit(main())
