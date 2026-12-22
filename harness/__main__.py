"""Run the tracker tests and optionally build and verify community downloads."""
import argparse
import os
from pathlib import Path
import sys
import unittest

from harness import packages


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m harness", description=__doc__)
    parser.add_argument("--gui", action="store_true", help="Include native GTK checks on a display")
    parser.add_argument("--release", action="store_true", help="Check new packages before writing dist/")
    platform = parser.add_mutually_exclusive_group()
    platform.add_argument("--deb", action="store_true", help="Include a Debian package with --release")
    platform.add_argument("--windows-runtime", type=Path, help="Build only a portable ZIP with --release")
    args = parser.parse_args(argv)
    if (args.deb or args.windows_runtime) and not args.release:
        parser.error("--deb and --windows-runtime require --release")

    if args.gui:
        os.environ["TRACKER_TEST_GUI"] = "1"
    else:
        os.environ.pop("TRACKER_TEST_GUI", None)
    suite = unittest.defaultTestLoader.discover(
        str(packages.ROOT / "tests"), top_level_dir=str(packages.ROOT)
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or not result.testsRun:
        return 1
    if args.release:
        from harness.release import release
        release(packages.ROOT / "dist", deb=args.deb, windows_runtime=args.windows_runtime)
    return 0


if __name__ == "__main__":
    sys.exit(main())
