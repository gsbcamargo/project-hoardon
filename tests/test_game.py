"""Game file discovery and profile isolation."""
from contextlib import closing
from datetime import date
from pathlib import Path
import sys
from unittest.mock import patch

from hoardon import desktop
from hoardon.combat.sessions import start_reader
from hoardon.game import paths
from hoardon.game.chat import last_login
from hoardon.resources.loot import LootHistory
from hoardon.storage import load_selected_skills, open_db, save_skill
from tests.support import PlayerFiles


class ProfileTests(PlayerFiles):
    def test_existing_database_beside_launcher_takes_priority(self):
        self.assertEqual(desktop.APP_DIR, Path(__file__).resolve().parents[1])
        with patch.object(desktop, "APP_DIR", self.root):
            legacy = self.root / "live.sqlite3"
            legacy.touch()
            self.assertEqual(desktop.default_database(), legacy)
            dated = self.root / "live-260105.sqlite3"
            dated.touch()
            self.assertEqual(desktop.default_database(), dated)

    def test_windows_and_linux_discovery(self):
        with patch.object(Path, "home", return_value=self.root):
            for platform, base in (("win32", "AppData/LocalLow"), ("linux", ".config/unity3d"),
                                   ("linux", Path(".local/share/Steam") / paths.PROTON)):
                with self.subTest(base=base), patch.object(sys, "platform", platform):
                    folder = self.root / base / paths.GAME
                    folder.mkdir(parents=True)
                    path = folder / self.log.name
                    path.touch()
                    self.assertIn(path.resolve(), paths.find_chat_logs())
                    path.unlink()
        self.assertEqual(paths.find_chat_logs(self.folder), [self.log.resolve()])

    def test_hoardon_finds_existing_player_data(self):
        for platform, base in (("linux", self.root / "data"),
                               ("win32", self.root / "AppData/Local")):
            with self.subTest(platform=platform), patch.object(sys, "platform", platform), \
                    patch.object(desktop, "APP_DIR", self.root):
                current = base / "project-hoardon"
                old = base / "project-gorgon-tracker"
                self.assertEqual(paths.data_directory(), current)
                old.mkdir(parents=True)
                (old / "profiles.json").write_text('{"clover":{"skills":["Archery","Mentalism"]}}')
                self.assertEqual(paths.character_defaults("Clover")[1], ("Archery", "Mentalism"))
                current.mkdir()
                with closing(open_db(old / "live.sqlite3")) as db:
                    save_skill(db, "Clover", 0, "Mentalism")
                self.assertEqual(desktop.default_database(), old / "live.sqlite3")
                with closing(open_db(desktop.default_database())) as db:
                    self.assertEqual(load_selected_skills(db, "Clover"), ["Mentalism", None])
                (current / "live.sqlite3").touch()
                self.assertEqual(desktop.default_database(), current / "live.sqlite3")

    def test_profile_isolation_and_storage(self):
        self.assertEqual(last_login(self.log), "Clover")
        with patch.object(desktop, "APP_DIR", self.root):
            db_path = desktop.default_database()
            self.assertEqual(db_path.parent, paths.data_directory())
            self.assertEqual(paths.character_defaults("Maple"), (None, ("", "")))
            with closing(open_db(db_path)) as db:
                with self.assertRaises(ValueError):
                    start_reader(db, self.log, "Maple")
                start_reader(db, self.log, "Clover")
            (db_path.parent / "profiles.json").write_text('{"maple":{"loot_since":"2026-01-06"}}')
            self.assertEqual(paths.character_defaults("Maple")[0], date(2026, 1, 6))
        self.assertEqual(LootHistory().totals([self.log], "Maple")[0]["magic sand"], 2)
        self.assertEqual(LootHistory().totals([self.log], "Clover")[0]["magic sand"], 0)
        self.assertEqual(LootHistory("2026-01-06").totals([self.log], "Maple")[0]["magic sand"], 0)
