"""Read-only checks against Glogger and Gorgonzola's monitor signals."""
from collections import Counter
from contextlib import closing
from datetime import datetime
import json
import re
import sqlite3
from urllib.request import urlopen

CORPSE = re.compile(r'ProcessTalkScreen\((\d+),\s*"Search Corpse of (.+?)",.*?,\s*0,\s*Corpse\)')
PICKUP = re.compile(r"ProcessAddItem\((\w+)\((\d+)\),\s*-1,\s*True\)")
REMOVED = re.compile(r"ProcessRemoveLoot\((\d+)\)")


def glogger_counts(path, player, server, mob, start, end):
    start_time, end_time = (datetime.fromisoformat(value) for value in (start, end))
    if (start_time.tzinfo or end_time.tzinfo) or start_time >= end_time:
        raise ValueError("Use increasing UTC times with no timezone suffix for --since and --until.")
    edge = (start_time.isoformat(" ", timespec="seconds"), end_time.isoformat(" ", timespec="seconds"))
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        sql_filter = """WHERE k.enemy_name=? COLLATE NOCASE AND k.character_name=? COLLATE NOCASE
                        AND k.server_name=? COLLATE NOCASE
                        AND k.killed_at>=? AND k.killed_at<?"""
        params = (mob, player, server, *edge)
        with db:
            db.execute("BEGIN")
            count = db.execute("SELECT COUNT(*) FROM enemy_kills k " + sql_filter, params).fetchone()[0]
            drops = db.execute("""
                SELECT l.item_name, COUNT(DISTINCT l.kill_id), SUM(l.quantity)
                FROM enemy_kill_loot l JOIN enemy_kills k ON k.id=l.kill_id
            """ + sql_filter + " GROUP BY l.item_name ORDER BY l.item_name", params).fetchall()
        return {"kills": count, "items": {name: {"kills_with_item": kills, "units": units}
                                          for name, kills, units in drops}}


def monitor_counts(path, mob):
    """Compare the legacy monitor signals from one Player.log excerpt."""
    seen, pending, pickups = set(), {}, Counter()
    current = None
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if match := CORPSE.search(line):
                entity, monster = match.groups()
                current = entity if monster.casefold() == mob.casefold() else None
                if current is not None:
                    seen.add(current)
            elif "ProcessTalkScreen(" in line and ", Corpse)" not in line:
                current = None
            elif match := PICKUP.search(line):
                if current is not None:
                    pending[match[2]] = current, match[1]
            elif match := REMOVED.search(line):
                pickup = pending.pop(match[1], None)
                if pickup and pickup[0] == current:
                    pickups[pickup[1]] += 1
    return {"opened_corpses": len(seen), "pickup_events_by_internal_name": dict(pickups)}


def community_counts(mob):
    with urlopen("https://gorgonzola.spellboundtavern.com/api/bestiary-observed", timeout=10) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("Unexpected response from Gorgonzola.")
    return result.get(mob)
