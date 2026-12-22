"""Combat sessions, XP progress and transaction boundaries."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from hoardon.combat.sessions import poll_reader, start_reader
from hoardon.combat.skills import RecentCombatPair, SkillProgress
from hoardon.storage import load_selected_skills, open_db, recent_activity, save_skill
from tests.support import PlayerFiles


class SessionTests(PlayerFiles):
    def test_live_reader_rollover_and_character_settings(self):
        path = self.root / "session.sqlite3"
        with closing(open_db(path)) as db:
            reader = start_reader(db, self.log, "Clover")
            save_skill(db, "Clover", 0, "Archery")
            with self.log.open("ab") as out:
                out.write(b'26-01-05 23:59:59\t[JSON:EarnedXP] {"Skill":"Archery","XP":11}')
            reader.read(db)
            self.assertEqual(reader.xp, 0)
            with self.log.open("ab") as out:
                out.write(b"\n")
            reader.read(db)
            tomorrow = self.folder / "Chat-26-01-06.log"
            tomorrow.write_bytes(
                b'26-01-06 00:00:01\t[JSON:EarnedXP] {"Skill":"Archery","XP":7}\n'
                b'26-01-06 00:00:02\t[Combat] Clover: Shot on Bat #80! Dmg: 20 health. (FATALITY!)\n'
                b'26-01-06 00:00:03\t******** Logged Out\n'
                b'26-01-06 00:00:04\t[JSON:EarnedXP] {"Skill":"Archery","XP":99}\n'
            )
            reader, boundary = poll_reader(db, reader, [tomorrow, self.log])
            self.assertTrue(boundary)
            self.assertEqual(reader.skill_xp["Archery"], 18)
            self.assertEqual(reader.xp, 18)
        with closing(open_db(path)) as db:
            self.assertEqual(recent_activity(db, "Clover")[0], 1)
            self.assertEqual(recent_activity(db, "Maple")[0], 0)
            self.assertEqual(load_selected_skills(db, "clover"), ["Archery", None])
            self.assertEqual(load_selected_skills(db, "Maple"), [None, None])

    def test_failed_batch_does_not_advance_offset(self):
        with closing(open_db(self.root / "session.sqlite3")) as db:
            reader = start_reader(db, self.log, "Clover")
            start = self.log.stat().st_size
            with self.log.open("ab") as out:
                for mob in ("Bat", "Spider"):
                    out.write(f"26-01-05 10:02:00\t[Combat] Clover: Hit on {mob} #8! Dmg: 1 health. (FATALITY!)\n".encode())
            with self.assertRaisesRegex(ValueError, "changed names"):
                reader.read(db)
            self.assertEqual(recent_activity(db, "Clover")[0], 0)
            self.assertEqual(db.execute("SELECT position FROM offsets").fetchone()[0], start)


class SkillTests(unittest.TestCase):
    def test_two_skill_rates_after_report_and_logout(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "ChatLogs").mkdir()
            (root / "Reports").mkdir()
            log = root / "ChatLogs" / "Chat-26-01-05.log"
            report = root / "Reports" / "Character_Clover_Test.json"
            report.write_text(json.dumps({
                "Character": "Clover", "ServerName": "Test", "Timestamp": "2026-01-05T10:00:01Z",
                "Skills": {s: {"Level": 10, "XpNeededForNextLevel": 120, "XpTowardNextLevel": 20}
                           for s in ("Archery", "Mentalism")},
            }), encoding="utf-8")
            log.write_text(
                "26-01-05 10:00:00\t******** Logged In As Clover. Server Test. Timezone Offset +00:00:00.\n"
                '26-01-05 10:00:01\t[JSON:EarnedXP] {"Skill":"Archery","NewLevel":10,"XP":20}\n'
                "26-01-05 10:00:02\t[Combat] Clover: Shot on Bat #11! Dmg: 20 health. (FATALITY!)\n"
                '26-01-05 10:00:02\t[JSON:EarnedXP] {"Skill":"Archery","NewLevel":10,"XP":25}\n'
                '26-01-05 10:00:02\t[JSON:EarnedXP] {"Skill":"Mentalism","NewLevel":10,"XP":10}\n'
                "26-01-05 10:00:03\t******** Logged Out\n", encoding="utf-8")
            modified = datetime(2026, 1, 5, 10, 0, 4, tzinfo=timezone.utc).timestamp()
            os.utime(log, (modified, modified))
            self.assertEqual(RecentCombatPair("Clover").get([log]), ("Archery", "Mentalism"))
            progress = SkillProgress("Clover")
            progress.refresh([log])
            progress.refresh([log])
            self.assertIn("Measuring", progress.describe("Archery", 25, 59))
            self.assertEqual(progress.describe("Archery", 25, 60), "75 XP to level 11 · ~3m")
            self.assertEqual(progress.describe("Mentalism", 10, 60), "90 XP to level 11 · ~9m")
