"""Count character-specific confirmed drops in available chat logs."""
from collections import Counter
from datetime import date, timedelta
import json
import re

from hoardon.game.chat import CHAT, LOGIN_NAME, SESSION_MARKER, corpse_pickup, decode_item, decode_line, earned_xp

COUNTED_LOOT = ("Magic Sand", "Antimagic Sand", "Tattered Red Book", "Tattered Blue Book", "Explosive Runestone")

AREA_ENTRY = re.compile(r"\*{8,} Entering Area: (.+)$")
ANTIMAGIC_SAND = "antimagic sand"
SAND_ADDED = re.compile(r"Antimagic Sand(?: x([1-9]\d*))? added to inventory\.", re.I)
MINING_XP = re.compile(r"You earned \d+ XP (?:and reached level \d+ )?in Mining[.!]")


def read_history(path):
    totals = Counter()
    sand_status, sand_json, sand_drops = Counter(), Counter(), Counter()
    mining = set()
    character = None
    area = None
    with path.open("rb") as log:
        for raw in log:
            if not raw.endswith(b"\n"):
                break
            if not any(tag in raw for tag in (
                b"Logged ", b"Entering Area:", b"[JSON:AddItem]", b"Antimagic Sand", b"Mining"
            )):
                continue
            line = decode_line(raw)
            if SESSION_MARKER.match(line):
                login = LOGIN_NAME.search(line)
                character = login[1].casefold() if login else ""
                area = ""
                continue
            if entry := AREA_ENTRY.search(line):
                area = entry[1].strip().casefold()
                continue
            match = CHAT.fullmatch(line)
            if not match:
                continue
            year = "20" + match[1] if len(match[1]) == 2 else match[1]
            stamp = year + match[2]
            channel, body = match[3], match[4]
            if channel == "JSON:AddItem":
                pickup = corpse_pickup(match[4], match[1] + match[2])
                if pickup:
                    item_id, name, quantity = pickup[4]
                    name = name.strip().casefold()
                    totals[character, stamp[:10], item_id, name] += quantity
                    if name == ANTIMAGIC_SAND:
                        sand_drops[character, stamp] += quantity
                elif "Antimagic Sand" in body and (item := decode_item(body)):
                    quantity = item.get("Stack", 1)
                    if (item.get("Name") == "Antimagic Sand" and "FromEntityId" not in item
                            and type(quantity) is int and quantity > 0):
                        sand_json[character, area, stamp] += quantity
            elif channel == "Status":
                if addition := SAND_ADDED.fullmatch(body):
                    sand_status[character, area, stamp] += int(addition[1] or 1)
                elif MINING_XP.fullmatch(body):
                    mining.add((character, area, stamp))
            elif channel == "JSON:EarnedXP" and "Mining" in body:
                if (award := earned_xp(line)) and award[1].get("Skill") == "Mining":
                    mining.add((character, area, stamp))
    gathered = Counter()
    for owner, place, stamp in mining | sand_json.keys():
        key = owner, place, stamp
        units = sand_json[key]
        if key in mining:
            units = max(units, sand_status[key] - sand_drops[owner, stamp])
        if units:
            gathered[owner, place, stamp[:10], key in mining] += units
    return character, area, totals, gathered


class LootHistory:
    def __init__(self, since=None, catalog=None):
        self.since = since
        self.catalog = catalog
        self.cache = {}
        self.export_signature = None
        self.values = {}
        self.unpriced = 0

    def read_values(self, logs, player):
        signature = []
        for folder in sorted({log.parent.parent / "Reports" for log in logs}):
            for path in sorted(folder.glob("*_items_*.json")):
                if path.name.casefold().startswith(player + "_"):
                    stat = path.stat()
                    signature.append((path, stat.st_mtime_ns, stat.st_size))
        if signature == self.export_signature:
            return
        values = {}
        for path, _, _ in signature:
            try:
                report = json.loads(path.read_text(encoding="utf-8-sig"))
                if report["Character"].casefold() != player:
                    continue
                for item in report["Items"]:
                    name, value = item.get("Name"), item.get("Value")
                    if isinstance(name, str) and type(value) is int and value >= 0:
                        item_id = item.get("TypeID", item.get("TypeId"))
                        if type(item_id) is not int:
                            item_id = None
                        values.setdefault((item_id, name.strip().casefold()), set()).add(value)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
        self.export_signature = signature
        self.values = values

    def unit_values(self, item_id, name):
        key = name.strip().casefold()
        observed = self.values.get((item_id, key)) or self.values.get((None, key))
        if observed:
            return min(observed), max(observed), "Report"
        if self.catalog and item_id in self.catalog.values:
            base = self.catalog.values[item_id]
            return base, base, "Base"
        return None

    def loot_row(self, item_id, name, quantity):
        values = self.unit_values(item_id, name)
        item = f"{name} ×{quantity}"
        if values is None:
            return item, "—", False
        low, high, source = values
        amount = f"{low:,}" if low == high else f"{low:,}–{high:,}"
        return item, f"{amount} · {source}", low > 1000

    def totals(self, logs, player):
        player = player.casefold()
        self.read_values(logs, player)
        totals = Counter()
        valuable = 0
        self.unpriced = 0
        gathered_sand = 0
        previous = {}
        for path in sorted(set(logs)):
            stat = path.stat()
            signature = stat.st_ino, stat.st_size, stat.st_mtime_ns
            cached = self.cache.get(path)
            if cached is None or cached[0] != signature:
                cached = self.cache[path] = (signature, *read_history(path))
            _, last_character, last_area, drops, gathered = cached
            try:
                date_text = path.stem.removeprefix("Chat-")
                day = date.fromisoformat("20" + date_text if len(date_text) == 8 else date_text)
            except ValueError:
                day = None
            prior_day, prior_character, prior_area = previous.get(path.parent, (None, None, None))
            if not day or prior_day != day - timedelta(days=1):
                prior_character, prior_area = None, None
            for (owner, drop_day, item_id, name), quantity in drops.items():
                if ((prior_character if owner is None else owner) == player
                        and (not self.since or drop_day >= self.since)):
                    totals[name] += quantity
                    values = self.unit_values(item_id, name)
                    if not values:
                        self.unpriced += quantity
                    elif values[0] > 1000:
                        valuable += quantity
            for (owner, area, gather_day, has_mining_xp), quantity in gathered.items():
                place = prior_area if area is None else area
                if ((prior_character if owner is None else owner) == player
                        and (has_mining_xp or place == "ilmari desert")
                        and (not self.since or gather_day >= self.since)):
                    gathered_sand += quantity
            previous[path.parent] = (
                day,
                prior_character if last_character is None else last_character,
                prior_area if last_area is None else last_area,
            )
        totals[ANTIMAGIC_SAND] += gathered_sand
        return totals, valuable if self.values or self.catalog else None
