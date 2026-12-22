"""Survey controls and native desktop smoke tests."""
from contextlib import closing
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from hoardon import desktop
from hoardon.combat.panel import CombatPanel
from hoardon.resources.catalog import ItemCatalog
from hoardon.resources.panel import ResourcePanel
from hoardon.storage import load_selected_skills, open_db
from tests.support import PlayerFiles


class DesktopTests(PlayerFiles):
    def test_combat_panel_saves_selection_and_displays_hourly_rate(self):
        gtk = MagicMock()
        gtk.Label.side_effect = lambda **kwargs: MagicMock()
        gtk.ComboBoxText.side_effect = [MagicMock(), MagicMock()]
        with closing(open_db(self.root / "combat.sqlite3")) as db:
            panel = CombatPanel(gtk, db, "Clover", ("", ""), MagicMock())
            panel.refresh_xp(SimpleNamespace(xp=100, skill_xp={"Archery": 80}), 120)
            panel.xp.set_text.assert_called_with("100 XP · 3,000 XP/hour")
            panel.refresh([self.log], refresh_report=True)
            selector, detail = panel.skill_rows[1]
            selector.get_active_id.return_value = "Archery"
            _, callback, label, slot = selector.connect.call_args.args
            callback(selector, label, slot)
            self.assertEqual(load_selected_skills(db, "Clover"), [None, "Archery"])
            detail.set_text.assert_called_with("Export a character report to show XP remaining")

    def test_resource_panel_refreshes_values_without_recounting_drops(self):
        gtk = MagicMock()
        gtk.Label.side_effect = lambda **kwargs: MagicMock()
        glib = SimpleNamespace(idle_add=lambda callback, *args: callback(*args))
        panel = ResourcePanel(gtk, glib, "Maple", None)
        loot = [("10:00:01", "Spider", 1, 3, "Magic Sand", 2)]
        self.assertFalse(panel.refresh([self.log], loot, 30)["Loot"][0][-1])
        with patch("hoardon.resources.panel.update_catalog", return_value=ItemCatalog("492", {3: 1001})):
            panel.fetch_catalog()
        rows = panel.refresh([self.log], loot, 30)
        self.assertEqual(set(rows), {"Skinning", "Butchering", "Loot"})
        self.assertTrue(rows["Loot"][0][-1])
        panel.valuable.set_text.assert_called_with("Drops worth over 1,000 councils · 2")
        self.assertIn("Magic Sand 2", panel.loot_totals.set_text.call_args.args[0])

    def test_overlay_follows_pickups_and_can_find_arrow_again(self):
        from hoardon.surveying.tab import survey_tab

        gtk = MagicMock()
        buttons = {}

        def make_button(label, **kwargs):
            buttons[label] = MagicMock()
            return buttons[label]

        def click(label):
            button = buttons[label]
            callback = button.connect.call_args.args[1]
            callback(button)

        gtk.Button.side_effect = make_button
        selection = gtk.TreeView.return_value.get_selection.return_value
        selection.get_selected_rows.return_value = (None, [])
        gtk.SpinButton.new_with_range.return_value.get_value_as_int.return_value = 0
        reacquire = MagicMock()
        with patch("hoardon.surveying.overlay.create_overlay", return_value=(MagicMock(), None, reacquire)) as create:
            _, tick = survey_tab(gtk, lambda: [self.log], "Clover")
            click("Start capture")
            with self.log.open("ab") as out:
                out.write(b"26-01-05 10:00:04\t[Status] The Azurite is 25m east.\n"
                          b"26-01-05 10:00:05\t[Status] The Amethyst is 70m east.\n")
            click("Start capture")  # Same button now reads Finish capture.
            click("Show map overlay")
            click("Find player arrow")
            reacquire.assert_called_once_with()
            entries = create.call_args.args[7]
            self.assertEqual(len(entries()), 2)
            with self.log.open("ab") as out:
                out.write(b"26-01-05 10:00:10\t[Status] Amethyst collected!\n")
            tick([self.log])
            self.assertEqual([(s.name, r, c) for s, r, c in entries()], [("Azurite", 1, 1)])

    @unittest.skipUnless(os.environ.get("TRACKER_TEST_GUI"), "requires a graphical session")
    def test_launch(self):
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib, Gtk
        self.assertTrue(Gtk.init_check()[0], "GTK needs a desktop display or a running Xvfb server.")
        args = SimpleNamespace(player=None, log_dir=self.folder, log=None)

        def accept():
            for window in Gtk.Window.list_toplevels():
                if isinstance(window, Gtk.Dialog) and window.get_visible():
                    window.response(Gtk.ResponseType.OK)
                    return False
            return True

        GLib.timeout_add(200, accept)
        self.assertTrue(desktop.choose_character(Gtk, args))
        self.assertEqual(args.player, "Clover")
        opened = []

        def close():
            for window in Gtk.Window.list_toplevels():
                if window.get_title() == "Project Hoardon" and window.get_visible():
                    opened.append(True)
                    window.destroy()
                    return False
            Gtk.main_quit()
            return False

        GLib.timeout_add(500, close)
        with closing(open_db(self.root / "test.sqlite3")) as db:
            desktop.run_window(db, args.player, None, self.folder)
        self.assertTrue(opened)

    @unittest.skipUnless(sys.platform == "win32" and os.environ.get("TRACKER_TEST_GUI"),
                         "requires the Windows graphical runner")
    def test_windows_overlay(self):
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        from hoardon.surveying.overlay import overlay_window, pass_clicks
        from hoardon.capture.windows import capture_map

        parent = Gtk.Window(title="Tracker test")
        self.addCleanup(parent.destroy)
        parent.show_all()
        window = overlay_window(Gtk, parent, "Test overlay", lambda: None)
        window.show_all()
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        self.assertIsNotNone(capture_map(window, 10, 10, 40, 40))
        pass_clicks(window, True)
        pass_clicks(window, False)
        window.destroy()
