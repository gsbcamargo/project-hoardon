"""Project Hoardon desktop tracker for Project Gorgon."""
import argparse
from contextlib import closing
from datetime import date
from pathlib import Path
import sqlite3
from time import monotonic

from hoardon import APP_NAME, game_credit
from hoardon.capture.linux import prefer_x11
from hoardon.combat.panel import CombatPanel
from hoardon.combat.sessions import poll_reader, start_reader
from hoardon.game.chat import last_login
from hoardon.game.paths import character_defaults, data_directory, find_chat_logs
from hoardon.resources.panel import ResourcePanel
from hoardon.storage import open_db, recent_activity
from hoardon.surveying.tab import survey_tab

APP_DIR = Path(__file__).resolve().parents[1]
RECENT_LIMIT = 30


def default_database():
    existing = sorted(APP_DIR.glob("live-*.sqlite3"))
    if existing:
        return existing[0]
    legacy = APP_DIR / "live.sqlite3"
    return legacy if legacy.is_file() else data_directory() / "live.sqlite3"


def choose_character(Gtk, args):
    dialog = Gtk.Dialog(title=APP_NAME)
    dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, f"Open {APP_NAME}", Gtk.ResponseType.OK)
    dialog.set_default_response(Gtk.ResponseType.OK)
    box = dialog.get_content_area()
    box.set_spacing(8)
    box.set_border_width(16)
    box.pack_start(Gtk.Label(label="Character name", xalign=0), False, False, 0)
    name = Gtk.Entry(activates_default=True, width_chars=40)
    box.pack_start(name, False, False, 0)
    location = Gtk.Label(xalign=0, selectable=True, wrap=True, max_width_chars=55)
    box.pack_start(location, False, False, 0)
    folder = Gtk.FileChooserButton.new("Choose ChatLogs folder", Gtk.FileChooserAction.SELECT_FOLDER)
    if args.log is None:
        box.pack_start(folder, False, False, 0)
    if args.log_dir:
        folder.set_filename(str(args.log_dir.resolve()))

    def detect(*_):
        try:
            logs = [args.log] if args.log else find_chat_logs(args.log_dir)
            if not logs:
                location.set_text("Enable chat logging in game or choose your ChatLogs folder.")
                return
            location.set_text(str(logs[0]))
            for log in logs[:7]:
                if log.parent != logs[0].parent:
                    continue
                if player := last_login(log):
                    name.set_text(player)
                    break
        except OSError as error:
            location.set_text(str(error))

    def validate(*_):
        dialog.set_response_sensitive(Gtk.ResponseType.OK, bool(name.get_text().strip()))

    name.connect("changed", validate)
    def choose_folder(widget):
        args.log_dir = widget.get_filename()
        name.set_text("")
        detect()

    folder.connect("file-set", choose_folder)
    detect()
    validate()
    dialog.show_all()
    try:
        if dialog.run() != Gtk.ResponseType.OK:
            return False
        args.player = name.get_text().strip()
        return True
    finally:
        dialog.destroy()


def run_window(db, player, explicit_log, log_dir=None, since=None):
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk, GLib

    if not Gtk.init_check()[0]:
        raise RuntimeError("GTK could not connect to the desktop display. Launch from a graphical session.")

    def current_logs():
        return [explicit_log] if explicit_log else find_chat_logs(log_dir)

    window = Gtk.Window(title=APP_NAME)
    window.set_default_size(850, 430)
    window.connect("destroy", lambda *_: Gtk.main_quit())
    layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=16)
    window.add(layout)
    controls = Gtk.Box(spacing=8)
    layout.pack_start(controls, False, False, 0)
    start = Gtk.Button(label="Start tracking")
    start.get_style_context().add_class("suggested-action")
    stop = Gtk.Button(label="Stop tracking", sensitive=False)
    close = Gtk.Button(label="Close")
    close.connect("clicked", lambda *_: window.destroy())
    for button in (start, stop, close):
        controls.pack_start(button, False, False, 0)
    total = Gtk.Label(xalign=0)
    controls.pack_end(total, False, False, 0)
    status = Gtk.Label(label="Tracking stopped", xalign=0, selectable=True)
    layout.pack_start(status, False, False, 0)
    configured_since, defaults = character_defaults(player)
    combat = CombatPanel(Gtk, db, player, defaults, status)
    resources = ResourcePanel(Gtk, GLib, player, since or configured_since)
    for widget in (combat.xp, resources.loot_totals, resources.valuable, combat.grid):
        layout.pack_start(widget, False, False, 0)

    tabs = Gtk.Notebook()
    layout.pack_start(tabs, True, True, 0)
    models = {}
    for category, columns in (
        ("Kills", ("Time", "Entity", "Evidence")),
        ("Loot", ("Time", "Entity", "Item", "Councils each")),
        ("Skinning", ("Time", "Entity", "Skill", "Inferred yield")),
        ("Butchering", ("Time", "Entity / species", "Action / level", "Inferred yield")),
    ):
        column_types = [str] * len(columns)
        if category == "Loot":
            column_types.append(bool)
        model = Gtk.ListStore(*column_types)
        view = Gtk.TreeView(model=model)
        for index, heading in enumerate(columns):
            cell = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(heading, cell, text=index)
            if category == "Loot":
                cell.set_property("cell-background", "#fff0b8")
                cell.set_property("foreground", "#392d12")
                column.add_attribute(cell, "cell-background-set", len(columns))
                column.add_attribute(cell, "foreground-set", len(columns))
            column.set_resizable(True)
            view.append_column(column)
        empty = Gtk.Label(label=f"No recent {category.lower()} recorded")
        empty.set_margin_top(16)
        pane = Gtk.Stack()
        scroll = Gtk.ScrolledWindow()
        scroll.add(view)
        pane.add_named(scroll, "rows")
        pane.add_named(empty, "empty")
        tabs.append_page(pane, Gtk.Label(label=category))
        models[category] = (model, pane)

    surveying, refresh_survey = survey_tab(Gtk, current_logs, player)
    tabs.append_page(surveying, Gtk.Label(label="Surveying"))

    layout.pack_start(resources.footer, False, False, 0)
    reader = None
    started_at = 0.0

    def render(category, rows):
        model, pane = models[category]
        if list(map(tuple, model)) != rows:
            model.clear()
            for row in rows:
                model.append(row)
        pane.set_visible_child_name("rows" if rows else "empty")

    def refresh(logs, *, tracking):
        count, kills, loot = recent_activity(db, player, RECENT_LIMIT)
        total.set_text(f"{player} · {count:,} confirmed lifetime kills")
        render("Kills", [(at, f"{mob} #{entity}", evidence) for at, mob, entity, evidence in kills])
        combat.refresh(logs, refresh_report=tracking)
        for category, rows in resources.refresh(logs, loot, RECENT_LIMIT).items():
            render(category, rows)

    def set_stopped(message):
        nonlocal reader
        if reader is not None:
            combat.refresh_xp(reader, monotonic() - started_at)
        reader = None
        start.set_sensitive(True)
        stop.set_sensitive(False)
        status.set_text(message)

    def tick():
        nonlocal reader
        try:
            logs = current_logs()
            refresh_survey(logs)
            tracking = reader is not None
            if tracking:
                previous = reader
                reader, boundary = poll_reader(db, reader, [] if explicit_log else logs)
                if boundary:
                    set_stopped("Login or logout detected. Start tracking after logging in.")
                else:
                    if reader is not previous:
                        status.set_text(f"Tracking {reader.path.name}")
                    combat.refresh_xp(reader, monotonic() - started_at)
            refresh(logs, tracking=tracking)
        except (OSError, ValueError, sqlite3.Error) as error:
            set_stopped(str(error))
        return True

    def on_start(_):
        nonlocal reader, started_at
        try:
            logs = current_logs()
            if not logs:
                raise ValueError("No Project Gorgon chat logs found.")
            started_at = monotonic()
            reader = start_reader(db, logs[0], player)
            start.set_sensitive(False)
            stop.set_sensitive(True)
            status.set_text(f"Tracking {logs[0].name}")
            tick()
        except (OSError, ValueError, sqlite3.Error) as error:
            set_stopped(str(error))

    start.connect("clicked", on_start)
    stop.connect("clicked", lambda *_: set_stopped("Tracking stopped"))
    window.show_all()
    tick()
    timer = GLib.timeout_add_seconds(2, tick)
    try:
        Gtk.main()
    finally:
        GLib.source_remove(timer)


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=game_credit())
    parser.add_argument("--db", type=Path, default=default_database())
    parser.add_argument("--player", type=str.strip, help="Skip character selection")
    parser.add_argument("--since", type=date.fromisoformat, help="First date for historical loot (YYYY-MM-DD)")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--log", type=Path)
    source.add_argument("--log-dir", type=Path, help="ChatLogs folder, including daily log rollover")
    args = parser.parse_args()
    prefer_x11()
    try:
        if not args.player:
            import gi
            gi.require_version("Gtk", "3.0")
            from gi.repository import Gtk
            if not Gtk.init_check()[0]:
                raise RuntimeError("GTK could not connect to the desktop display.")
            if not choose_character(Gtk, args):
                return
        with closing(open_db(args.db)) as db:
            run_window(db, args.player, args.log, args.log_dir, args.since)
    except (ImportError, RuntimeError, OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
