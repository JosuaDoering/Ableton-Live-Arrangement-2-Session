"""Command-line interface for headless use and quick inspection."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .als import AlsError
from .prepare import prepare_set


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ableton-live-arrangement-2-session",
        description="Turn arrangement locators into a prepared Session View.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    prepare = sub.add_parser("prepare", help="Build the Session View from the arrangement")
    prepare.add_argument("file", help="Live set (.als)")
    prepare.add_argument("--no-backup", action="store_true", help="do not back up the set")
    prepare.add_argument("--no-next", action="store_true", help="do not add the NEXT MIDI track")
    prepare.add_argument("--json", action="store_true", help="print report as JSON")

    inspect = sub.add_parser("inspect", help="preview the generated scenes without writing")
    inspect.add_argument("file", help="Live set (.als)")
    inspect.add_argument("--json", action="store_true", help="print summary as JSON")

    sub.add_parser("gui", help="start the graphical interface")
    return parser


def _print_report(report: dict) -> None:
    project = report["project"]
    summary = report["summary"]
    print(f"{report['name']}  ({project['live_version']}, {project['time_signature']})")
    print(
        f"  {summary['scenes_created']} scenes · {summary['clips_copied']} clips · "
        f"{summary['warped_tracks']} warped tracks · {summary['ltc_tracks']} LTC tracks"
    )
    print(f"  Scenes were: {project['scene_count_before']}")
    for scene in report["scenes"]:
        print(
            f"  {scene['index'] + 1:>2}. {scene['name']}  "
            f"[{scene['start_beat']:g}–{scene['end_beat']:g}, {scene['clips']} clips]"
        )
    for track in report["tracks"]:
        print(
            f"  [{track['warp_mode']:>20}] {track['name']}  "
            f"({track['clips_copied']} clips)"
        )
    for warning in report["warnings"]:
        print(f"  Warning: {warning}")
    if report.get("backup_path"):
        print(f"\nOriginal backup: {report['backup_path']}")
    if report.get("written"):
        print("Set saved. Reopen it in Ableton Live.")


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command in (None, "gui"):
        try:
            from .gui import main as gui_main
        except ImportError as exc:  # pragma: no cover
            print(f"Could not load GUI: {exc}", file=sys.stderr)
            return 1
        gui_main()
        return 0

    try:
        if args.command == "inspect":
            report = prepare_set(args.file, apply=False)
            if args.json:
                print(json.dumps(report, indent=2, ensure_ascii=False))
            else:
                _print_report(report)
            return 0

        if args.command == "prepare":
            report = prepare_set(
                args.file, apply=True, backup=not args.no_backup, add_next=not args.no_next
            )
            if args.json:
                print(json.dumps(report, indent=2, ensure_ascii=False))
            else:
                _print_report(report)
            return 0
    except AlsError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        return 130
    parser.print_help()
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
