"""The `event-tools` command.

Every command that acts on an event takes its folder as an optional argument and
defaults to the current directory. Each one calls a single entry function of its
package; an error is one line on standard error and exit status 1.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__

DESCRIPTION = "Tools for a Roboracer race event: site builder, Event Manager and bracket."
EPILOG = """\
Commands that act on an event take its folder as an optional argument; it defaults
to the current directory. `event-tools <command> -h` shows the options of a command.
"""

EXIT_OK = 0
EXIT_FAILED = 1


def _event_dir(args) -> Path:
    return Path(args.dir) if args.dir else Path.cwd()


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_new(args) -> int:
    from .event.load import new_event
    target = new_event(args.target, from_example=args.from_example)
    origin = f"example {args.from_example}" if args.from_example else "the starter"
    print(f"Created {target} from {origin}.")
    print("Next: fill in event.json (or run `event-tools manage` there), then `event-tools build`.")
    return EXIT_OK


def cmd_convert(args) -> int:
    from .event.legacy import convert
    notes = convert(args.source, args.target)
    for note in notes:
        print(f"- {note}")
    print(f"Converted into {Path(args.target).resolve()}. "
          f"Run `event-tools check {args.target}` next.")
    return EXIT_OK


def cmd_import_organizers(args) -> int:
    from .event.organizers import import_organizers
    report = import_organizers(_event_dir(args), args.source, exclude=args.exclude, only=args.only,
                               dry_run=args.dry_run)
    verb = "Would import" if args.dry_run else "Imported"
    print(f"{verb} {len(report.imported)} organizer(s) from {args.source}"
          + ("" if args.dry_run else " into event.json") + ":")
    for person in report.imported:
        photo = f" ({person['image']})" if person.get("image") else " (no photo)"
        print(f"  + {person['name']}{photo}")
    if report.left_out:
        print("Left out: " + ", ".join(report.left_out))
    if report.already:
        print("Already listed, skipped: " + ", ".join(report.already))
    for word in report.unmatched:
        print(f"warning: {word!r} matches none of the organizers of {args.source}")
    for note in report.notes:
        print(f"note: {note}")
    if report.imported and not args.dry_run:
        print("Reorder or edit them in the Event Manager (Home > Organizers), then build.")
    return EXIT_OK


def cmd_manage(args) -> int:
    from .manager.server import run
    run(_event_dir(args), port=args.port, open_browser=not args.no_browser)
    return EXIT_OK


def cmd_build(args) -> int:
    from .site.build import build
    report = build(_event_dir(args), out_dir=args.out)
    for warning in report.warnings:
        print(f"warning: {warning}")
    print(f"Built {len(report.pages)} page(s) into {report.out_dir}: {report.written} written, "
          f"{report.removed} removed, {report.unchanged} unchanged.")
    return EXIT_OK


def cmd_serve(args) -> int:
    from .site.build import serve
    serve(_event_dir(args), port=args.port, open_browser=not args.no_browser)
    return EXIT_OK


def cmd_check(args) -> int:
    from .event.load import check
    folder = _event_dir(args)
    problems = check(folder)
    for p in problems:
        print(p)
    errors = sum(p.level == "error" for p in problems)
    warnings = len(problems) - errors
    if not problems:
        print(f"{folder}: no problems found.")
    else:
        print(f"{folder}: {errors} error(s), {warnings} warning(s).")
    return EXIT_FAILED if errors else EXIT_OK


def cmd_bracket_sheet(args) -> int:
    from .bracket.sheet import write_sheet
    path = write_sheet(_event_dir(args), out_file=args.out)
    print(f"Wrote {path}. Upload it to Google Sheets once, share it as \"anyone with the "
          "link can view\", and paste its link into the Event Manager.")
    return EXIT_OK


def cmd_bracket_freeze(args) -> int:
    from .bracket.sheet import freeze
    summary = freeze(_event_dir(args))
    print(f"Saved the results of {summary['races']} race(s), {summary['heats']} heat(s), "
          "into bracket.json.")
    skipped = summary["skipped"]
    if skipped:
        print(f"{len(skipped)} row{'s' if len(skipped) != 1 else ''} of the sheet "
              f"{'were' if len(skipped) != 1 else 'was'} skipped:")
        for s in skipped:
            print(f"  row {s['row']}, race {s['race'] or '?'}, heat {s['heat'] or '?'}: {s['reason']}")
    print(summary["note"])
    return EXIT_OK


def cmd_bracket_serve(args) -> int:
    from .bracket.serve import run
    run(_event_dir(args), port=args.port, host=args.host, open_browser=not args.no_browser)
    return EXIT_OK


def cmd_bracket_export(args) -> int:
    from .bracket.render import export
    folder = _event_dir(args)
    out = Path(args.out) if args.out else Path.cwd() / "bracket.html"
    path = export(folder, out)
    print(f"Wrote {path}.")
    return EXIT_OK


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="event-tools", description=DESCRIPTION, epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"event-tools {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>", title="commands")
    sub.required = True

    def add(name: str, func, help_text: str, folder: bool = True) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text, description=help_text)
        if folder:
            p.add_argument("dir", nargs="?", help="event folder (default: current directory)")
        p.set_defaults(func=func, command_name=name)
        return p

    p = add("new", cmd_new, "copy the starter (or an example) into a new event folder", folder=False)
    p.add_argument("target", help="folder to create; must not exist or be empty")
    p.add_argument("--from", dest="from_example", metavar="NAME",
                   help="copy this example instead of the starter, e.g. iros2026")

    p = add("convert", cmd_convert, "turn an event of the old site layout into an event folder",
            folder=False)
    p.add_argument("source", help="the old event_config.json (or the folder holding it)")
    p.add_argument("target", help="event folder to write")

    p = add("import-organizers", cmd_import_organizers,
            "copy the organizers of a past race, with their photos, into this event", folder=False)
    p.add_argument("source", help="the past race: a GitHub repository (f1tenth/iv2027_race, its "
                   "address, or just iv2027_race for one of f1tenth's), or a folder")
    p.add_argument("dir", nargs="?", help="event folder (default: current directory)")
    p.add_argument("--except", dest="exclude", action="append", default=[], metavar="NAME",
                   help="leave this person out: full name, or a first or last name (repeatable)")
    p.add_argument("--only", action="append", default=[], metavar="NAME",
                   help="import only these people (repeatable)")
    p.add_argument("--dry-run", action="store_true", help="list who would be imported; change nothing")

    p = add("manage", cmd_manage, "start the Event Manager and open the browser")
    p.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free port)")
    p.add_argument("--no-browser", action="store_true", help="do not open the browser")

    p = add("build", cmd_build, "build the site into docs/")
    p.add_argument("--out", metavar="DIR", help="build into DIR instead of <event>/docs")

    p = add("serve", cmd_serve, "preview the built site locally, rebuilding on change")
    p.add_argument("--port", type=int, default=8000, help="port (default: 8000)")
    p.add_argument("--no-browser", action="store_true", help="do not open the browser")

    add("check", cmd_check, "validate the event folder and report problems")

    p = sub.add_parser("bracket", help="results sheet, freeze, export and serving of the bracket",
                       description="results sheet, freeze, export and serving of the bracket")
    bsub = p.add_subparsers(dest="bracket_command", metavar="<bracket command>", title="commands")
    bsub.required = True

    def badd(name: str, func, help_text: str) -> argparse.ArgumentParser:
        q = bsub.add_parser(name, help=help_text, description=help_text)
        q.add_argument("dir", nargs="?", help="event folder (default: current directory)")
        q.set_defaults(func=func, command_name=f"bracket {name}")
        return q

    q = badd("sheet", cmd_bracket_sheet, "write the results sheet (.xlsx) to upload to Google once")
    q.add_argument("--out", metavar="FILE", help="where to write the .xlsx")
    badd("freeze", cmd_bracket_freeze, "save the sheet's results into bracket.json")
    q = badd("export", cmd_bracket_export, "write the bracket as one self-contained HTML file")
    q.add_argument("--out", metavar="FILE", help="where to write it (default: bracket.html in the current directory)")
    q = badd("serve", cmd_bracket_serve,
             "show the full-screen bracket at a local web address, where it can read the live sheet")
    q.add_argument("--port", type=int, default=8000, help="port (default: 8000)")
    q.add_argument("--host", default="127.0.0.1",
                   help="address to listen on (default: 127.0.0.1, this computer only; "
                        "0.0.0.0 lets phones on the same network watch)")
    q.add_argument("--no-browser", action="store_true", help="do not open the browser")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    name = getattr(args, "command_name", args.command)
    from .event.load import ChangedOnDisk, EventError
    try:
        return args.func(args)
    except (EventError, ChangedOnDisk, OSError, ValueError) as e:
        if os.environ.get("EVENT_TOOLS_DEBUG"):
            raise
        print(f"event-tools {name}: {e}", file=sys.stderr)
        return EXIT_FAILED
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
