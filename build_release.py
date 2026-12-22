"""Run the release checks and build the community downloads."""
import sys

from harness.__main__ import main


if __name__ == "__main__":
    raise SystemExit(main(["--release", *sys.argv[1:]]))
