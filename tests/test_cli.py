"""Replay synthetic game messages through the public commands."""
import csv
from datetime import date
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent


class CommandTests(unittest.TestCase):
    def test_both_launchers_credit_the_game_in_help(self):
        for script in ("tracker.py", "desktop.py"):
            with self.subTest(script=script):
                result = subprocess.run(
                    [sys.executable, "-B", HERE.parent / script, "--help"],
                    capture_output=True, text=True, check=True, timeout=20,
                )
                self.assertIn(f"Some portions copyright {date.today().year} Elder Game, LLC.",
                              " ".join(result.stdout.split()))

    def test_import_resume_review_and_export(self):
        with TemporaryDirectory(prefix="Tracker test ") as folder:
            def cli(command, *args):
                result = subprocess.run(
                    [sys.executable, "-B", HERE.parent / "tracker.py", command,
                     "--session", "demo", *args],
                    cwd=folder, capture_output=True, text=True, timeout=20,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

            # A restart at logout must not count the same receipt twice.
            for _ in range(2):
                cli("import", "--player", "Clover", "--zone", "Test", "--build", "demo",
                    "--log", HERE / "fixtures" / "combat.txt")
            for entity in ("11", "12", "13"):
                cli("review", "--entity", entity)
            report = Path(folder) / "report.csv"
            cli("report", "--output", report)
            with report.open(encoding="utf-8", newline="") as stream:
                row, = csv.DictReader(stream)
            self.assertEqual(row["item"], "Magic Sand")
            self.assertEqual((row["confirmed_kills"], row["reviewed_corpses"]), ("2", "2"))
            self.assertEqual((row["corpses_with_item"], row["units"]), ("1", "2"))
            self.assertEqual(float(row["observed_percent"]), 50)
