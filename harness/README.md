# Testing and release checks

From the source root, run `python3 -m harness` with Python 3.10 or newer. On Windows use `python`. The default suite uses the standard library, temporary files and synthetic game messages.

| Where | What runs |
| --- | --- |
| `tests/test_game.py` | Log discovery, profiles and existing database locations |
| `tests/test_combat.py` | Rollover, transaction rollback, skill selection and XP estimates |
| `tests/test_resources.py` | Catalog caching, loot sources and value thresholds |
| `tests/test_surveying.py` | Pickup matching, inventory shifts, skipped stops and motherlode positions |
| `tests/test_desktop.py` | Panel callbacks, overlay controls and native GTK tests |
| `tests/test_cli.py` | Import, resume, review and CSV export |
| `tests/test_release.py` | File lists, accidental database inclusion and failed builds |
| `harness/packages.py`, `harness/release.py` | Build, verify, test extracted source and write SHA-256 checksums |

### Reproduce a bug

Run one test during development, then run the entire suite before sharing a build.

```bash
python3 -m unittest -v tests.test_combat
python3 -m unittest -v tests.test_surveying.SurveyPickupTests
python3 -m harness
```

`tests/fixtures/combat.txt` contains two confirmed kills, a stack of two on one corpse, an unrelated receipt and another player's kill. Reviewing all three corpses should yield one hit in two reviewed kills (50%). Reimporting the same file should leave that result unchanged.

For a new scenario, invent the shortest sequence of game messages that triggers it. Write changing logs to a temporary directory. Add test modules and permanent fixture paths to `SOURCE_FILES` in `harness/packages.py` so the extracted source suite can read them.

### Native checks

The default run skips both graphical tests. With desktop dependencies installed, run `python3 -m harness --gui` on a display. Linux runs the GTK launch test. Windows also exercises overlay click-through and capture.

On a Linux build host with Xvfb and xauth installed, run

```bash
xvfb-run -a /usr/bin/python3 -m harness --gui --release --deb
```

### Container checks

Run `docker compose --profile '*' config -q` to validate all services without a running daemon. The offline suite checks that the Docker build context includes only the runtime modules.

On a Linux Docker host with Compose, Xvfb and xauth, run `xvfb-run -a sh harness/docker-smoke.sh`. It builds all three targets, imports the combat fixture, reopens the database in another container, checks read-only inputs, imports the OCR module and opens GTK under Xvfb. It uses a temporary project and removes its test data and images on exit.

### Build locally

| Command | Downloads |
| --- | --- |
| `python3 -m harness --release` | Source ZIP, Windows setup ZIP and Linux tarball |
| `python3 -m harness --release --deb` | Same files plus the Debian installer. Requires `dpkg-deb`. |
| `python -m harness --release --windows-runtime /ucrt64` | Windows portable ZIP from a clean MSYS2 UCRT64 build environment |

The harness stages new downloads under `dist/`. It checks archive contents and runs both entry points with `--help` in temporary folders. It also reruns the offline suite from the source ZIP. A failed check leaves existing downloads in place.

The portable build copies the runtime's bin, etc, lib and share directories. Use a fresh prefix as in the manual **Community builds** workflow. The local checks verify required runtime files. The Windows job runs the bundled Python and GTK tests after extraction.

### Before publishing

- Run **Community builds** on the intended revision. Check both jobs and review skipped tests.
- Try the packaged launchers with paths containing spaces. Check character selection, XP updates and a restart with the last skill pair.
- On Windows and composited Linux X11, align the map and collect the second of two nearby surveys first. Confirm the bag, route and arrow still agree. Check the route list on Wayland.
- Share only the intended packages and their matching `.sha256` files. Other build variants from earlier runs may still exist in `dist/`.

To check a downloaded file on Linux, run `sha256sum -c project-hoardon-linux.tar.gz.sha256` beside the tarball. On Windows compare `(Get-FileHash .\project-hoardon-windows-portable.zip).Hash` with the first field of its checksum file.
