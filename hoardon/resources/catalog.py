"""Optional Project Gorgon item values from the official third-party data feed."""
from dataclasses import dataclass
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from hoardon.game.paths import data_directory

VERSION_URL = "https://client.projectgorgon.com/fileversion.txt"
ITEMS_URL = "https://cdn.projectgorgon.com/v{version}/data/items.json"
VERSION = re.compile(r"[a-zA-Z0-9]{1,64}")
ITEM_KEY = re.compile(r"item_([1-9][0-9]*)", re.I)
MAX_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True)
class ItemCatalog:
    version: str
    values: dict[int, int]


def item_values(items):
    if not isinstance(items, dict):
        raise ValueError("Expected an item dictionary")
    values = {}
    for key, item in items.items():
        match = ITEM_KEY.fullmatch(key)
        if not match or not isinstance(item, dict) or item.get("TSysProfile"):
            # Randomly generated equipment needs a character inventory report.
            continue
        value = item.get("Value")
        if type(value) is int and value >= 0:
            values[int(match[1])] = value
    if not values:
        raise ValueError("No supported item values in this game data version")
    return values


def cache_file():
    return data_directory() / "item-values.json"


def load_catalog():
    try:
        data = json.loads(cache_file().read_bytes())
        version, values = data["version"], data["values"]
        if (isinstance(version, str) and VERSION.fullmatch(version)
                and isinstance(values, dict) and values
                and all(re.fullmatch(r"[1-9][0-9]*", key) and type(v) is int and v >= 0
                        for key, v in values.items())):
            return ItemCatalog(version, {int(k): v for k, v in values.items()})
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        pass
    return None


def download(url, limit):
    with urlopen(url, timeout=20) as response:
        content = response.read(limit + 1)
    if len(content) > limit:
        raise ValueError("Game data exceeded the download limit")
    return content


def update_catalog():
    version = download(VERSION_URL, 128).decode("ascii").strip()
    if not VERSION.fullmatch(version):
        raise ValueError("Unexpected game data version")
    cached = load_catalog()
    if cached and cached.version == version:
        return cached
    payload = download(ITEMS_URL.format(version=version), MAX_BYTES)
    values = item_values(json.loads(payload))
    path = cache_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(temp.name)
    try:
        with temp:
            json.dump({"version": version, "values": values}, temp)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return ItemCatalog(version, values)
