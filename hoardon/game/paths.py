"""Locate game logs and writable tracker storage on Windows and Linux."""
from datetime import date
import json
from pathlib import Path
import os
import re
import sys

from hoardon import APP_ID

GAME = Path("Elder Game/Project Gorgon/ChatLogs")
PROTON = Path("steamapps/compatdata/342940/pfx/drive_c/users/steamuser/AppData/LocalLow")
LIBRARY_PATH = re.compile(r'^\s*"path"\s+"((?:[^"\\]|\\.)*)"\s*$', re.MULTILINE)


def data_directory():
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local"
    else:
        base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    current = Path(base) / APP_ID
    legacy = Path(base) / "project-gorgon-tracker"
    # Reuse an existing installation in place, including SQLite's journal files.
    # A newly created cache directory must not hide an older player database.
    for filename in ("live.sqlite3", "profiles.json", "item-values.json"):
        for folder in (current, legacy):
            if (folder / filename).is_file():
                return folder
    return current


def game_directories():
    home = Path.home()
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        directories = {home / "AppData/LocalLow" / GAME}
        if local:
            directories.add(Path(local).parent / "LocalLow" / GAME)
        return directories
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    roots = {
        (home / location).resolve()
        for location in (
            ".steam/root",
            ".steam/steam",
            ".steam/debian-installation",
            ".local/share/Steam",
            ".var/app/com.valvesoftware.Steam/.local/share/Steam",
            "snap/steam/common/.local/share/Steam",
        )
    }
    libraries = set(roots)
    for root in roots:
        for relative in ("steamapps/libraryfolders.vdf", "config/libraryfolders.vdf"):
            manifest = root / relative
            if manifest.is_file():
                try:
                    contents = manifest.read_text(encoding="utf-8-sig", errors="replace")
                except OSError:
                    continue
                for path in LIBRARY_PATH.findall(contents):
                    library = Path(path.replace(r"\\", "\\").replace(r'\"', '"'))
                    if library.is_absolute():
                        libraries.add(library)
    directories = {config / "unity3d" / GAME, home / ".config/unity3d" / GAME}
    directories.update(library / PROTON / GAME for library in libraries)
    return directories


def find_chat_logs(directory=None):
    directories = {Path(directory).expanduser()} if directory else game_directories()
    logs = {}
    for folder in directories:
        try:
            for log in folder.glob("Chat-*.log"):
                if log.is_file():
                    logs[log.resolve()] = log.stat().st_mtime_ns
        except OSError:
            if directory:
                raise
    return sorted(logs, key=lambda log: (logs[log], log), reverse=True)


def character_defaults(player):
    path = data_directory() / "profiles.json"
    if not path.is_file():
        return None, ("", "")
    profiles = json.loads(path.read_text(encoding="utf-8-sig"))
    profile = profiles.get(player.casefold(), {}) if isinstance(profiles, dict) else None
    if not isinstance(profile, dict):
        raise ValueError(f"Invalid character settings in {path}")
    skills = profile.get("skills", ["", ""])
    if not isinstance(skills, list) or len(skills) != 2 or not all(isinstance(s, str) for s in skills):
        raise ValueError(f"Expected two skill names in {path}")
    since = profile.get("loot_since")
    return date.fromisoformat(str(since)) if since else None, tuple(skills)
