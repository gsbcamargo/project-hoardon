"""Project Hoardon command line for Project Gorgon kills, loot and harvesting."""
import argparse
import csv
from contextlib import closing, nullcontext
import json
from pathlib import Path
import sqlite3
import sys
import time

from hoardon import storage, game_credit
from hoardon.combat.sessions import LogReader
from hoardon.game.paths import find_chat_logs


def ingest(db, args):
    storage.register(db, args.session, args.player, args.zone, args.build)
    reader = LogReader(args.log, args.session, args.player, args.command == "import")
    if args.command == "import":
        while True:
            _, boundary, advanced = reader.read(db)
            if boundary or not advanced:
                break
        print_summary(db, args.session)
        if boundary:
            print("Stopped at a login/logout boundary.", file=sys.stderr)
        return

    if args.calibration:
        from hoardon.capture.ocr import LiveVision
        screen = LiveVision(args.calibration, args.window_id, args.fps, args.db, args.session)
    else:
        screen = nullcontext()
    _, boundary, _ = reader.read(db)
    if boundary:
        print("Login/logout detected. Start a new session after logging in.")
        return
    print(f"Watching {args.log}. Press Ctrl+C to stop.", flush=True)
    print_summary(db, args.session)
    with screen:
        while True:
            count, boundary, _ = reader.read(db)
            if count:
                print_summary(db, args.session)
            if boundary:
                print("Login/logout detected. Start a new session after logging in.")
                return
            time.sleep(0.25)


def print_summary(db, session):
    for row in storage.session_summary(db, session):
        print(f"{row['mob']}: {row['kills']} confirmed kills, {row['verified']} reviewed corpses",
              flush=True)


def review(db, args):
    extra = []
    for entry in args.add:
        fields = entry.split(":", 2)
        if len(fields) != 3:
            raise ValueError("Use --add 'TYPE_ID:QUANTITY:ITEM_NAME'.")
        item_id, quantity = map(int, fields[:2])
        name = fields[2].strip()
        if not (0 < item_id < 2**63 and 0 < quantity < 2**63 and name):
            raise ValueError("Item ID, quantity, and name must be present.")
        extra.append((item_id, name, quantity))
    mob = storage.review_corpse(db, args.session, args.entity, extra, args.capture, args.reopen)
    print(f"{mob} #{args.entity} {'reopened' if args.reopen else 'reviewed'}.")


def report(db, args):
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("session", "zone", "build", "mob", "item_type_id", "item",
                         "confirmed_kills", "reviewed_corpses", "corpses_with_item",
                         "units", "observed_percent"))
        writer.writerows(storage.drop_report(db, args.session))
    print(args.output)


def list_corpses(db, args):
    for row in storage.corpses(db, args.session):
        print(f"#{row['entity']} {row['mob']} | {row['killed_at'] or 'pickup only'} | "
              f"{'reviewed' if row['reviewed'] else 'pending'} | {row['items'] or 'no receipts'}")


def list_captures(db, args):
    for row in storage.captures(db, args.session):
        print(json.dumps(dict(row), ensure_ascii=False))


def compare(db, args):
    from hoardon.resources.comparisons import glogger_counts, monitor_counts, community_counts
    output = {"tracker": storage.mob_counts(db, args.session, args.mob)}
    if args.glogger_db:
        player = storage.session_player(db, args.session)
        if not player or not args.since or not args.until or not args.server:
            raise ValueError("Glogger comparison needs an existing session, --since, --until and --server.")
        output["glogger"] = glogger_counts(args.glogger_db, player, args.server, args.mob,
                                           args.since, args.until)
    if args.monitor_log:
        output["monitor_markers"] = monitor_counts(args.monitor_log, args.mob)
    if args.community:
        output["gorgonzola_community"] = community_counts(args.mob)
    print(json.dumps(output, ensure_ascii=False, indent=2))


def arguments():
    parser = argparse.ArgumentParser(description=__doc__, epilog=game_credit())
    parser.add_argument("--db", type=Path, default=Path("gorgon.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("watch", "import", "corpses", "captures", "review", "report", "compare"):
        sub = commands.add_parser(command)
        sub.add_argument("--session", required=True)
        if command in ("watch", "import"):
            sub.add_argument("--log", required=True, type=Path)
            sub.add_argument("--player", required=True)
            sub.add_argument("--zone", required=True)
            sub.add_argument("--build", required=True)
        if command == "watch":
            sub.add_argument("--calibration", type=Path)
            sub.add_argument("--window-id")
            sub.add_argument("--fps", type=int, default=20)
        if command == "review":
            sub.add_argument("--entity", required=True, type=int)
            sub.add_argument("--capture", type=int)
            sub.add_argument("--add", action="append", default=[])
            sub.add_argument("--reopen", action="store_true")
        if command == "report":
            sub.add_argument("--output", required=True, type=Path)
        if command == "compare":
            sub.add_argument("--mob", required=True)
            sub.add_argument("--glogger-db", type=Path)
            sub.add_argument("--server")
            sub.add_argument("--since")
            sub.add_argument("--until")
            sub.add_argument("--monitor-log", type=Path)
            sub.add_argument("--community", action="store_true")
    logs = commands.add_parser("logs", help="List local chat logs, newest first")
    logs.add_argument("--log-dir", type=Path)
    harvest = commands.add_parser("harvest", help="Inspect harvest yields or estimate sample rates")
    source = harvest.add_mutually_exclusive_group(required=True)
    source.add_argument("--log", type=Path)
    source.add_argument("--sample", type=Path)
    harvest.add_argument("--item", action="append", default=[],
                         help="Include an item in sample estimates even if it has zero hits")
    calibrate = commands.add_parser("calibrate")
    calibrate.add_argument("screenshot", type=Path)
    calibrate.add_argument("--output", type=Path, default=Path("calibration.json"))
    inspect = commands.add_parser("inspect")
    inspect.add_argument("screenshot", type=Path)
    inspect.add_argument("--calibration", required=True, type=Path)
    return parser.parse_args()


def main():
    args = arguments()
    actions = {"watch": ingest, "import": ingest, "corpses": list_corpses,
               "captures": list_captures, "review": review, "report": report, "compare": compare}
    try:
        if args.command == "harvest":
            from hoardon.resources.harvest import report as harvest_report
            harvest_report(args)
        elif args.command == "logs":
            logs = find_chat_logs(args.log_dir)
            if not logs:
                raise ValueError("No Project Gorgon chat logs found.")
            for log in logs:
                print(log)
        elif args.command in ("calibrate", "inspect"):
            from hoardon.capture.ocr import calibrate, inspect_frame
            if args.command == "calibrate":
                calibrate(args.screenshot, args.output)
            else:
                inspect_frame(args.screenshot, args.calibration)
        else:
            with closing(storage.open_db(args.db)) as db:
                actions[args.command](db, args)
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
    except (OSError, sqlite3.Error, ImportError, ValueError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
