"""Exercise package checks with temporary builds and synthetic mistakes."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from harness import packages
from harness.release import check_files, check_zip, release


class PackageTests(unittest.TestCase):
    def test_all_python_modules_are_in_their_release_manifests(self):
        for directory, manifest in (("hoardon", packages.FILES), ("tests", packages.SOURCE_FILES),
                                    ("harness", packages.SOURCE_FILES)):
            with self.subTest(directory=directory):
                modules = (packages.ROOT / directory).rglob("*.py")
                self.assertCountEqual(
                    [path.relative_to(packages.ROOT).as_posix() for path in modules],
                    [name for name in manifest if name.startswith(directory + "/") and name.endswith(".py")],
                )

    def test_project_skills_ship_only_in_source(self):
        paths = (".agents/skills/*/SKILL.md", ".agents/skills/*/agents/openai.yaml", "harness/skills/*.md")
        for pattern in paths:
            for path in packages.ROOT.glob(pattern):
                name = path.relative_to(packages.ROOT).as_posix()
                with self.subTest(name=name):
                    self.assertIn(name, packages.SOURCE_FILES)
                    self.assertNotIn(name, packages.FILES)

    def test_manifest_is_portable_and_excludes_local_data(self):
        files = packages.SOURCE_FILES
        self.assertEqual(len(files), len(set(name.casefold() for name in files)))
        for name in files:
            with self.subTest(name=name):
                path = packages.ROOT / name
                self.assertTrue(path.is_file())
                self.assertFalse(path.is_symlink())
                self.assertNotIn("..", Path(name).parts)
                self.assertFalse(Path(name).is_absolute())
                self.assertIn(path.suffix.lower(), {".md", ".py", ".txt", ".cmd", ".sh", ".toml", ".yml", ".yaml", ""})
                if path.suffix == ".py":
                    compile(path.read_bytes(), name, "exec")

    def test_every_distribution_carries_the_license_and_game_notice(self):
        for name in ("LICENSE", "NOTICE"):
            self.assertIn(name, packages.FILES)
            self.assertIn(name, packages.SOURCE_FILES)
        license_text = (packages.ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn('THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY', license_text)
        notice = (packages.ROOT / "NOTICE").read_text(encoding="utf-8")
        self.assertIn("Elder Game, LLC", notice)

    def test_docker_context_only_allows_runtime_modules_and_notices(self):
        rules = (packages.ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        self.assertEqual(rules[0], "**")
        self.assertCountEqual(rules[1:], ["!" + name for name in packages.FILES
                                          if name.endswith(".py") or name in packages.NOTICES])

    def test_windows_setup_rejects_extra_database(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            name = packages.NAME
            packages.windows(root / name, root, None)
            path = root / f"{name}-windows-setup.zip"
            with ZipFile(path, "a") as archive:
                archive.writestr(f"{name}/live.sqlite3", b"synthetic")
            with self.assertRaisesRegex(ValueError, "live.sqlite3"):
                check_zip(path, root / "unpacked")

    def test_missing_and_duplicate_entries(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            check_files(["a"], ["a", "b"])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            check_files(["a", "a"], ["a"])

    def test_failed_build_preserves_previous_release(self):
        with TemporaryDirectory() as temp:
            output = Path(temp)
            previous = output / f"{packages.NAME}-source.zip"
            previous.write_bytes(b"previous")
            with patch.object(packages, "build") as build:
                with self.assertRaisesRegex(ValueError, "missing"):
                    release(output)
                build.assert_called_once()
            self.assertEqual(list(output.iterdir()), [previous])
            self.assertEqual(previous.read_bytes(), b"previous")
