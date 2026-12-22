# Project Hoardon

Run commands from the directory containing `desktop.py`. The app targets Python 3.10+ on Linux and Windows.

| Task | Command |
| --- | --- |
| Run the offline checks | `python3 -m harness` |
| Repeat a failing scenario | `python3 -m unittest -v tests.test_surveying.SurveyReplayTests.test_skipped_mining_stop_across_inventory_rows` |
| Test GTK on a desktop | `python3 -m harness --gui` |
| Build and verify downloads | `python3 -m harness --release` |
| Check the Linux container images | `xvfb-run -a sh harness/docker-smoke.sh` |

Use `python` in the Windows UCRT64 shell. On Debian and Ubuntu use `/usr/bin/python3` for GTK.

## Request a Python review

Open Codex in the project root and ask for the [project reviewer](.codex/agents/pythonic_reviewer.toml) by name.

> Use the pythonic_reviewer agent to review my changes against main. Trace each finding to a failing input and suggest a regression test.

For a source ZIP, name the files to review in place of a Git branch. The agent reports findings and leaves the implementation to the author.

The review questions draw on Luciano Ramalho's [Fluent Python, second edition](https://www.oreilly.com/library/view/fluent-python-2nd/9781492056348/). See the [companion examples](https://github.com/fluentpython/example-code-2e) for Python protocols, mutable state and iterator behavior.

## Find the change

Keep launchers at the project root. Put app code in `hoardon/` and its tests in `tests/`.

| Concern | Where to edit |
| --- | --- |
| Chat format, login markers, item receipts, host paths and profiles | `hoardon/game/chat.py`, `hoardon/game/paths.py` |
| Kills, log rollover, XP estimates and skill selectors | `hoardon/combat/` contains `events.py`, `sessions.py`, `skills.py` and `panel.py` |
| Drops, gathering, prices, external comparisons and counters | `hoardon/resources/` contains `loot.py`, `harvest.py`, `catalog.py`, `comparisons.py` and `panel.py` |
| Survey log parsing and active run state | `hoardon/surveying/batch.py`, `hoardon/surveying/run.py` |
| Survey routes, bag slots, pickup matching and motherlode scans | `routing.py`, `inventory.py`, `pickups.py` and `motherlode.py` in `hoardon/surveying/` |
| Map matching, drawing and GTK survey controls | `alignment.py`, `overlay.py` and `tab.py` in `hoardon/surveying/` |
| Optional loot OCR and native Windows capture | `hoardon/capture/ocr.py`, `hoardon/capture/windows.py` |
| Shared SQLite schema, offsets, reviews and reports | `hoardon/storage.py` |
| Desktop window, timer and command dispatch | `hoardon/desktop.py`, `hoardon/cli.py` |

Keep parsing and routing usable without a display. Load GTK, Cairo and OCR dependencies only where needed. Keep shared logic out of the entry points.

## Preserve these behaviors

- Commit events and the corresponding byte offset in one transaction. Leave incomplete live lines for the next poll. Stop at login changes and keep character settings separate.
- Keep confirmed kills, pickup-only corpses and reviewed samples distinct. Count a stack as one drop occurrence. Yellow loot rows require a known minimum unit value above 1,000.
- Track survey identity separately from route order and bag position. A pickup can arrive out of order. Repeated names, reopened clues and the game's pin limit must preserve the remaining inventory. Rows contain ten slots.
- Treat game logs and reports as read-only. Use temporary databases and invented characters in tests. Keep personal logs, exports, profiles, HAR files, screenshots and downloaded game catalogs out of commits and builds.

## Finish a change

1. Reproduce a bug with a small synthetic case in the matching `tests/test_*.py` module. Mock network calls and pass a temporary log folder explicitly.
2. Run the focused test and `python3 -m harness`. For display changes exercise the relevant native platform and report any skipped checks.
3. Update `README.md` for player workflows and `CLI.md` for commands. Add runtime files to `FILES` and developer-only files to `SOURCE_FILES` in `harness/packages.py`. List each runtime Python module in `.dockerignore` so Docker can copy it.
4. For packaging changes, follow the [release checks](harness/README.md). Build locally. Leave publication to the maintainer unless explicitly requested.
