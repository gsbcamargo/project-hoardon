# Project Hoardon

Track combat XP, kills and drops, or plan a survey run from your chat logs. The tracker runs alongside Project Gorgon on Windows and Linux.

[Install](#install) · [Docker](#docker) · [First run](#first-run) · [Surveying](#surveying) · [Combat and loot](#combat-and-loot) · [Troubleshooting](#troubleshooting) · [Command line](CLI.md) · [Changelog](changelog.md)

## Install

### Windows 10 or 11, 64-bit

Extract the entire ZIP before running anything.

| Download | First launch |
| --- | --- |
| Windows portable | Double-click **Start Project Hoardon.cmd**. Keep the `runtime` folder beside it. |
| Windows setup | Close any MSYS2 terminals. Run **Setup Windows.cmd** once, then **Start Project Hoardon.cmd**. |

Setup uses WinGet to install MSYS2 if needed, then updates MSYS2 and installs the Project Hoardon dependencies. For a custom install path, see [manual setup](CLI.md#manual-windows-setup).

### Debian or Ubuntu

From the folder containing the downloaded package, run

```bash
sudo apt install ./project-hoardon-linux.deb
```

Open **Project Hoardon** from the applications menu.

### Linux tarball or source checkout

Use Python 3.10 or newer. Install the packages for your distribution.

| Distribution | Command |
| --- | --- |
| Debian / Ubuntu | `sudo apt install python3 python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-3.0` |
| Fedora | `sudo dnf install python3-gobject python3-cairo gtk3` |
| Arch | `sudo pacman -S python python-gobject python-cairo gtk3` |

Run `./start-hoardon.sh` in the extracted folder. If your ZIP tool dropped the executable flag, use `sh start-hoardon.sh`.

### Linux survey overlay

On a Wayland desktop with XWayland available, launch Hoardon normally. GTK tries X11 first. Keep one Project Gorgon window visible on XWayland and install `xdotool` for map capture (`sudo apt install xdotool` on Ubuntu). Hoardon uses it only to locate the window. If you already have Hoardon open in native Wayland mode, restart the tracker once.

Native Wayland supports log tracking and the route list. For the overlay and bag mapping, use XWayland or a composited X11 session. If your compositor blocks capture or positioning, use an Xorg session. See [Linux display options](CLI.md#linux-display-options).

### Docker

Use the source ZIP or a checkout. On Linux, install Docker Engine, the Compose plugin and `xauth`. Log in to Project Gorgon with chat logging enabled, then run this from the project folder.

```bash
sh docker-hoardon.sh
```

The launcher builds the GTK image and opens the tracker on your local X11 display. Use a composited X11 session for survey overlays. XWayland may show the tracker window with limited capture support.

The launcher uses Python 3 on the host to find the newest native or Proton log. To skip detection, set the folder containing `ChatLogs` and `Reports`.

```bash
TRACKER_GAME_DIR="/path/to/Project Gorgon" sh docker-hoardon.sh
```

Game folders are read-only. The container starts with its own history under `docker-data/` and keeps it between runs. Only run trusted images with desktop access because an X11 client can see other windows.

For a terminal without a display, run `sh docker-hoardon.sh cli logs`. See the [container commands](CLI.md#docker) for imports, storage and optional OCR.

## First run

1. In Project Gorgon's VIP settings, enable **Save Chat Logs**, **Non-Combat Logging** and outgoing **Combat Logging**. Use English game messages.
2. Log in to the character you want to track.
3. Launch the tracker. Check the character name and the path to the latest log. If the path is missing or wrong, choose the game's **ChatLogs** folder.
4. Click **Open Project Hoardon**.

For a combat session, click **Start tracking** before the first pull. For surveys, go straight to **Surveying**.

## Surveying

### Start a mineral or mining run

1. Put your surveys together in inventory, starting in column 1. The tracker counts ten slots per row.
2. Stand still in the survey zone and click **Start capture**. Enter the number of surveys in **Batch size**, or leave it at zero for an estimate.
3. To track skipped slots, click **Map bag** before opening any surveys. Select the center of the first survey, column 10 on its row, then the last survey. Keep the bag in place.
4. Open each survey in game without moving. If you skipped **Map bag**, open them in inventory order.
5. Check the count. With a mapped bag, hover over it to see any unopened slots. Click **Finish capture** before you move.

The tracker keeps the clues even after the game removes older pins. Reopening the same survey from the starting spot won't add a duplicate. If you skipped a slot without mapping the bag, stay in place and open the whole block again in order before finishing capture. If you missed the very first slot, wait ten seconds before starting that second pass at slot 1. Without a pause the log looks the same as a partial recheck. The complete pass corrects the row and column for each survey.

If you restart Hoardon, click **Load latest batch** in the survey area. If you left the area, return during the same login and load the batch before opening, adding or collecting surveys. Stand still and reopen two different surveys to update your position. Check the remaining count, then use **Map bag** again if you want slot highlighting. Recovery uses the current log and can join groups of clues separated by a pause. After a long break, the log may lack enough information to tell two runs apart.

### Follow the route

| Label | Meaning |
| --- | --- |
| **Stop 1** | Next destination |
| **Row 2, col 3** | Third slot in the second row of the remaining survey block |
| **opened #27** | The 27th clue you revealed, even if the survey has moved |

Collecting stop 2 first leaves stop 1 in your bag. Hoardon reads the game’s `collected!` message, so automatic tracking works at the Surveying XP cap. After each pickup, the tracker updates the slots and routes to the nearest available stop.

| During the run | What to do |
| --- | --- |
| A cliff or river blocks the route | Select the affected stops and click **Defer stop** to leave them for later. The tracker measures straight-line distance. |
| A pickup is missing from the log | Select the collected survey in the tracker and click **Mark stop reached** once. Normal pickups advance automatically. |
| The wrong survey disappeared | Stand still and reopen two different remaining surveys. Their relative positions can help correct a mistaken match. |
| The count starts with `~` | The tracker estimated the batch from surveys added and collected during this visit. Enter the original batch size for an exact starting count. |

The game logs the mineral name without its bag slot. When several pins share a name, the tracker uses bag clicks, nearby clues, travel time and player position. A recovered route can contain guesses.

### Show the route over the game

Use windowed or borderless mode. Keep the game and tracker on the same monitor.

1. Open the in-game map and set zoom to **0.25**.
2. Click **Show map overlay**.
3. Click the top-left and bottom-right corners of the map pane. Leave out the filter sidebar.
4. Once the pins match, click the cream-colored player arrow for live distance. Right-click at this step for a static route.

The overlay shows the next five stops. With a mapped bag, a green outline marks the next survey. Keep the map at the same zoom and position.

### Locate motherlodes

Start with an aligned mineral or mining route in the same zone and turn on live arrow tracking.

1. Click **Scan motherlodes**. Stand still and open each motherlode map once in inventory order.
2. Click **Finish position scan**.
3. Repeat at two more positions, at least 100 m apart. Form a wide triangle and use the same maps in the same order each time.

After the third scan, follow the estimated stops. Use **Mark stop reached** if the game omits the pickup.

## Combat and loot

| Display | What it counts |
| --- | --- |
| XP/hour | XP across all skills since **Start tracking**. Allow one minute for the first rate. |
| Combat skills | **Auto** uses the last detected pair. Choose either skill manually to save it for this character. |
| XP remaining and time to level | Export a character report from **VIP → Special Reports**. Each estimate uses that skill's own XP rate. Export again after a level-up. |
| Kills | Confirmed killing blows in the tracker database, including indirect kills matched to Combat Wisdom messages. Looted corpses with an unknown killer appear separately. |
| Loot | Corpse pickups. Purchases and storage withdrawals stay out of the drop totals. |
| Skinning and Butchering | Estimated yields from nearby receipts and XP messages. Skull extractions appear under Butchering. |

The activity tabs show the latest 30 entries each. Restarting tracking resets session XP and preserves kill history.

The item counters scan the selected character's available logs for Magic Sand, Antimagic Sand, Tattered Red and Blue Books, and Explosive Runestones. Antimagic Sand also counts gathering with Mining XP or a pickup without a source in Ilmari Desert.

### Yellow loot rows

Click **Update game data** to download base prices. Export an inventory report in game for character-specific values, especially on randomly generated equipment.

- **Report** takes priority. If the reports disagree, the tracker shows a range.
- **Base** comes from the cached game catalog.
- **—** means unpriced. These units stay out of the high-value total.

Yellow means the lowest known price exceeds **1,000 councils per unit**. A stack of ten 150-council items doesn't qualify.

## Troubleshooting

| Problem | Try this |
| --- | --- |
| No chat logs | Check that a new `Chat-*.log` appears when you log in. Choose the folder containing that file. |
| Tracking stopped after switching characters | Log in, reopen the tracker for the new character and click **Start tracking**. |
| No XP target | Check for a recent `Character_*.json` in the game's **Reports** folder beside **ChatLogs**. |
| Pins won't align | Show the full map at zoom 0.25. Select one or two identifiable recent pins in the route list before showing the overlay, then follow the prompts. |
| Arrow disappeared | Click **Find player arrow** and click your arrow again. If you moved or zoomed the map, hide the overlay and align it again. |
| Price update failed | Hover over the update status for details. The last successful download still works offline. |

### File locations

| System | Usual ChatLogs path |
| --- | --- |
| Windows | `%USERPROFILE%\AppData\LocalLow\Elder Game\Project Gorgon\ChatLogs` |
| Linux native | `~/.config/unity3d/Elder Game/Project Gorgon/ChatLogs` |
| Steam Proton | Under your Steam library in `steamapps/compatdata/342940/pfx/drive_c/users/steamuser/AppData/LocalLow/Elder Game/Project Gorgon/ChatLogs` |

New installs store the database, optional `profiles.json` and item cache under `%LOCALAPPDATA%\project-hoardon` on Windows or `$XDG_DATA_HOME/project-hoardon` on Linux (usually `~/.local/share/project-hoardon`).

Upgrading from Project Gorgon Tracker? Hoardon reuses your `project-gorgon-tracker` data folder in place. A live database beside the app still takes priority. If both data folders have a database, Hoardon uses the one in `project-hoardon`.

**Update game data** checks the [current version](https://client.projectgorgon.com/fileversion.txt) and fetches item data from Project Gorgon's CDN. Your character name, logs and reports stay local.

## Contributing

Keep `hoardon/` beside the launchers. The [source layout](CLI.md#source-layout) lists the modules for combat, resources, surveying and game logs.

Run `python3 -m harness` after every code change. The source ZIP includes the engineering rules in `AGENTS.MD` and the pre-push checklist in `harness/README.md`. Complete both the Python code review and the OWASP security review before every push.

[Command-line guide](CLI.md) · [Character defaults](CLI.md#character-defaults) · [Building the downloads](CLI.md#building-the-downloads)

## License and game credits

You can use, change and share Hoardon's original code and documentation under the [MIT License](LICENSE). Keep the copyright and permission notice with copies or substantial portions of the software. Hoardon comes as is, without warranty.

Project Hoardon is an unofficial community tool. Some portions copyright 2026 Elder Game, LLC.

Elder Game and its licensors retain their rights to Project: Gorgon. The [third-party data guide](https://client.projectgorgon.com/) allows local caching, and Hoardon saves only the catalog version, item IDs and prices. See [NOTICE](NOTICE) for the scope of the license and third-party credits.

Hoardon reads logs and reports, draws its own window and leaves movement and collection to you. The [October survey update](https://wiki.projectgorgon.com/wiki/Game_updates/2026-10-21) describes add-ons that use logs and a separate window.

**Map bag** checks the mouse position and buttons to match clicks to slots. Map alignment and arrow tracking read screen pixels, while optional loot recognition saves cropped images and text locally. Check [Elder Game’s terms](https://projectgorgon.com/terms.html) before using these features. For a log-only survey run, skip **Map bag** and the overlay, open surveys in order and follow the route list.
