# Project Hoardon command line

[Desktop setup and survey controls](README.md) · [MIT License](LICENSE) · [Game and third-party credits](NOTICE)

Run commands from the extracted tracker folder with Python 3.10 or newer. On Windows, replace `python3` with `python` or use `runtime\bin\python.exe` in the portable build.

## Linux display options

Both `./start-hoardon.sh` and `/usr/bin/python3 desktop.py` use the same display selection. On a Wayland desktop with `DISPLAY` set, GTK tries X11 and falls back to Wayland. Hoardon respects an existing `GDK_BACKEND` value.

- `GDK_BACKEND=x11 ./start-hoardon.sh` requires X11 or XWayland. For XWayland capture, install `xdotool` and keep one visible game window titled `Project Gorgon`.
- `GDK_BACKEND=wayland ./start-hoardon.sh` uses native Wayland for logs and the route list. The overlay and bag mapping need X11.

## Docker

Use Docker Compose v2 or newer from a source checkout. The Linux launcher runs the container as your user, sets the local time zone and builds the selected image. The first build needs internet access.

| Command | Use |
| --- | --- |
| `sh docker-hoardon.sh` | GTK desktop with the character chooser |
| `sh docker-hoardon.sh desktop --player "Character Name"` | Open a specific character |
| `sh docker-hoardon.sh cli logs` | List mounted logs without X11 or GTK |
| `sh docker-hoardon.sh ocr calibrate loot-open.png` | Calibrate the optional OpenCV and Tesseract image using X11 |

For the CLI, replace `python3 tracker.py` in the examples below with `sh docker-hoardon.sh cli`. Use the log path printed by `cli logs`.

```bash
sh docker-hoardon.sh cli import --session rahu-01 --log /game/ChatLogs/Chat-26-11-23.log --player "Character Name" --zone Rahu --build "YOUR_BUILD"
sh docker-hoardon.sh cli corpses --session rahu-01
```

| Host | Container | Access |
| --- | --- | --- |
| `$TRACKER_GAME_DIR/ChatLogs` | `/game/ChatLogs` | Read-only |
| `$TRACKER_GAME_DIR/Reports` | `/game/Reports` | Read-only. The launcher supplies an empty directory when missing. |
| `./docker-data` | `/data` | Writable working directory. Override it with `TRACKER_DATA_DIR`. |

Compose builds `project-hoardon-desktop`, `project-hoardon-cli` and `project-hoardon-ocr` by default. Set `COMPOSE_PROJECT_NAME` for an isolated build.

New desktop containers use `docker-data/project-hoardon/`. Existing installations keep using `docker-data/project-gorgon-tracker/` when it holds their database or settings. The CLI defaults to `docker-data/gorgon.sqlite3`.

Put screenshots for OCR in `docker-data/` and use the `ocr` service for calibration, inspection and live capture.

The desktop and OCR services use your local X socket and a temporary copy of the current display cookie. If the launcher reports a missing cookie, run it as the logged-in desktop user and check `DISPLAY` and `XAUTHORITY`.

### Direct Compose CLI

For other hosts running Linux containers, set `TRACKER_GAME_DIR` in your shell or a local `.env` file. Use an absolute host path. Create `docker-data/` first and point `TRACKER_REPORTS_DIR` at an empty directory if you have no reports.

```sh
docker compose run --rm --build cli logs
```

Direct Compose defaults to UID and GID 1000 and UTC. Set `TRACKER_UID`, `TRACKER_GID` and `TZ` to match your system. For the Windows desktop use the native launcher.

## Character defaults

To skip the character chooser, run

```bash
python3 desktop.py --player "Character Name" --since 2026-01-01
```

| Desktop option | Effect |
| --- | --- |
| `--since YYYY-MM-DD` | Include historical loot from that date onward. |
| `--log-dir "path"` | Follow a custom ChatLogs directory across daily rollovers. |
| `--log "file"` | Follow a single log. Omit `--log-dir` with this option. |
| `--db "file"` | Use a specific SQLite database. |

For persistent defaults, save `profiles.json` in the [desktop data directory](README.md#file-locations). Use lowercase character names and internal skill names. Auto uses the skill pair below if it can't find one in the logs.

```json
{
  "example character": {
    "loot_since": "2026-01-01",
    "skills": ["Archery", "Mentalism"]
  }
}
```

## Record a run

```bash
python3 tracker.py logs
python3 tracker.py watch --session rahu-01 --log "Chat-26-11-23.log" --player "Character Name" --zone Rahu --build "YOUR_BUILD"
```

Replace the example log with a path from `logs`. Start the watcher after logging in and before the first kill. Press Ctrl+C to stop.

- `watch` starts at the end of a new log and resumes a saved session at its last complete line.
- `import` accepts the same four run details and a log path. Use a single-character, single-zone excerpt from one login. Reading stops at a session boundary.
- Start a new session when the character, zone, game build or log changes. To resume, keep the same session name and file.

The CLI uses `gorgon.sqlite3` in the current directory. To choose another file, put `--db` before the command, as in `python3 tracker.py --db run.sqlite3 corpses --session rahu-01`.

## Review drops and export CSV

```bash
python3 tracker.py corpses --session rahu-01
python3 tracker.py review --session rahu-01 --entity 12345
python3 tracker.py review --session rahu-01 --entity 12346 --add "123:2:Example Item"
python3 tracker.py report --session rahu-01 --output rahu.csv
```

Replace the entity numbers with IDs from `corpses`. Wait for all pickup receipts, then review each fully inspected corpse, including empty ones. Leave incomplete samples pending.

| Review option | Use |
| --- | --- |
| `--add "TYPE_ID:QUANTITY:ITEM_NAME"` | Set the total quantity for one item on this corpse. Repeat for additional items. |
| `--capture 1` | Attach a saved loot-panel image from this session. |
| `--reopen` | Withdraw the review and its corrections. Use alone with the session and entity. |

If 3 of 20 reviewed kills dropped Magic Sand, the drop rate is **15%**, even if one dropped a stack of five.

Only reviewed corpses with a confirmed kill count toward the rate. The CSV lists total units separately, with blank item and percentage fields on summary rows.

## Skinning and butchering

```bash
python3 tracker.py harvest --log "Chat-26-11-23.log"
```

The harvest report infers attempts from nearby pickups, receipts and XP messages. Missing receipts or XP can leave gaps.

| Field | Source |
| --- | --- |
| Skill level | Last XP event before the action |
| Skull species and Anatomy level | Skull receipt paired with Anatomy XP |

For measured drop rates, record every attempt in a CSV. Give each attempt a unique ID, leave ordinary corpse loot out of `items` and use `{}` for empty attempts.

```csv
attempt,skill,mob,level,effective_level,anatomy_level,tool,build,zone,items
run1-001,Skinning,Doe Deer,60,62,20,Basic Skinning Knife,example,Serbule,"{""Shoddy Animal Skin"":3}"
run1-002,Skinning,Doe Deer,60,62,20,Basic Skinning Knife,example,Serbule,{}
```

```bash
python3 tracker.py harvest --sample attempts.csv --item "Shoddy Animal Skin"
```

Each group shows the hit rate, a 95% Wilson interval and the distribution of quantities. Repeat `--item` to include items with zero hits. Keep the mob, tool, Anatomy, zone and build constant when comparing effective skill levels.

Game mechanics references include [Skinning](https://wiki.projectgorgon.com/wiki/Skinning#Extra_Skins) and [Butchering](https://wiki.projectgorgon.com/wiki/Butchering#Probability_of_Organ).

## Optional loot-panel OCR

Install OpenCV and Tesseract only if you want the watcher to read loot-panel screenshots. Ordinary log commands use the Python standard library.

### Windows

Install Tesseract with English language data and add it to PATH. Use a standard Windows Python installation for the following command.

```powershell
python -m pip install -r requirements.txt
```

The watcher looks for the Project Gorgon window. To select a specific window, supply its numeric handle with `--window-id`.

### Linux X11

```bash
sudo apt install ffmpeg tesseract-ocr tesseract-ocr-eng x11-utils python3-venv
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Run `xwininfo` and click the game window. Save the window ID for this launch.

### Calibrate and capture

1. Save a screenshot of the full game window with the corpse loot panel open as `loot-open.png`.
2. Run `python tracker.py calibrate loot-open.png`. Select the whole panel, then a stable frame detail near each of the top-left and bottom-right corners. Press Enter after each selection.
3. Keep `calibration.json` beside its two anchor PNGs. Check the crop with `python tracker.py inspect loot-open.png --calibration calibration.json`.
4. Append `--calibration calibration.json` to the watch command. On X11, also add `--window-id 0xYOURWINDOWID`. Keep the panel visible. Recalibrate after changing UI scale.
5. Run `python tracker.py captures --session rahu-01` to find capture IDs. Images live in `loot-captures/` beside the database.

Check the capture for missing items and icon-only drops before attaching it to a review. The watcher can merge identical panels or catch a pickup halfway through.

## Compare with other trackers

```bash
python3 tracker.py compare --session rahu-01 --mob "Onkara War Trooper" --glogger-db "glogger.db" --server Dreva --since "2026-11-23 01:00:00" --until "2026-11-23 01:15:00"
```

- **Glogger** uses UTC timestamps and excludes the end time. The tracker opens the Glogger database read-only.
- **Gorgon Monitor** uses `--monitor-log "Player.log"`. Supply an excerpt covering the same run. Some game versions omit the older debug markers.
- **Gorgonzola** uses `--community` to fetch the public Bestiary data. Keep the results separate because the same corpse can appear in several sources.

See [Glogger's VIP logging notes](https://github.com/Glogger-Team/glogger/blob/v1.17.4/docs/features/vip-json-logging.md), [Gorgon Monitor](https://gorgonzola.spellboundtavern.com/monitor.html) and the [Gorgonzola API](https://gorgonzola.spellboundtavern.com/api.html).

## Manual Windows setup

Install [MSYS2](https://www.msys2.org/). Run `pacman -Syu` in a UCRT64 terminal. Restart the terminal and repeat the update if prompted.

```bash
pacman -S --needed mingw-w64-ucrt-x86_64-gtk3 mingw-w64-ucrt-x86_64-python mingw-w64-ucrt-x86_64-python-gobject mingw-w64-ucrt-x86_64-python-cairo mingw-w64-ucrt-x86_64-python-pillow
```

**Start Project Hoardon.cmd** checks for the bundled runtime first, then `C:\msys64`. Set `MSYS2_ROOT` if you installed MSYS2 elsewhere.

## Building the downloads

From a source checkout, run the offline suite or build verified downloads with Python 3.10 or newer.

```bash
python3 -m harness
python3 -m harness --release
```

Add `--gui` on a desktop with GTK installed. For the Debian installer, run `python3 -m harness --release --deb` on a system with `dpkg-deb`.

Share the selected archives and their matching `.sha256` files from `dist/`. Keep the working folder private if it contains logs, databases, exports or screenshots.

The manual **Community builds** workflow runs desktop tests on Linux and Windows and builds the portable Windows ZIP with a clean UCRT64 runtime. The source ZIP includes `AGENTS.MD` and `harness/README.md` with the release checklist.

### Source layout

Keep the `hoardon/` folder beside `desktop.py` and `tracker.py` when copying the app. Run the launchers from the project root.

| Path | Responsibility |
| --- | --- |
| `hoardon/desktop.py`, `hoardon/cli.py` | GTK window and command dispatch |
| `hoardon/game/` | Log discovery, profiles and chat decoding |
| `hoardon/combat/` | Kills, session tracking, skill selection and XP rates |
| `hoardon/resources/` | Loot, gathering, item prices, comparisons and counters |
| `hoardon/surveying/` | Clues, routes, pickups, inventory, motherlodes and map overlays |
| `hoardon/capture/` | Optional OCR, Windows capture and XWayland game-window lookup |
| `hoardon/storage.py` | SQLite events, log positions, reviews and reports |
| `tests/` | Domain tests and synthetic logs in the source ZIP |
| `harness/` | Test runner, packaging and release verification in the source ZIP |
