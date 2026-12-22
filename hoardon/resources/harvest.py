"""Harvest observations and skill-specific yield estimates."""
import csv
import json
from collections import Counter, defaultdict, deque
from datetime import datetime
from heapq import nlargest
from math import sqrt

from hoardon.game.chat import CHAT, LOGIN_NAME, SESSION_MARKER

SKILLS = ("Skinning", "Butchering")


def infer_attempts(path, chat_pattern, player=None):
    """Read harvest XP batches and skull receipts paired with Anatomy XP."""
    source = None
    anatomy = None
    items = Counter()
    active = True
    with path.open(encoding="utf-8-sig", errors="replace") as log:
        for line in log:
            if player and SESSION_MARKER.match(line):
                login = LOGIN_NAME.search(line)
                active = bool(login and login[1].casefold() == player.casefold())
                source = anatomy = None
                items.clear()
            if not active:
                continue
            match = chat_pattern.match(line.rstrip("\r\n"))
            if not match:
                source = None
                anatomy = None
                items.clear()
                continue
            year, date, channel, body = match.groups()
            try:
                at = datetime.fromisoformat(("20" + year if len(year) == 2 else year) + date)
            except ValueError:
                source = None
                anatomy = None
                items.clear()
                continue
            if source and not 0 <= (at - source[0]).total_seconds() <= 3:
                source = None
                items.clear()
            if channel == "Status" and " added to inventory." in body:
                continue
            if channel in ("JSON:AddItem", "JSON:EarnedXP"):
                try:
                    data = json.loads(body)
                except ValueError:
                    data = None
                if isinstance(data, dict):
                    if channel == "JSON:EarnedXP":
                        skill, level = data.get("Skill"), data.get("OldLevel")
                        if isinstance(skill, str) and skill.startswith("Anatomy_") and type(level) is int:
                            anatomy = (at, skill.removeprefix("Anatomy_"), level)
                    if channel == "JSON:AddItem":
                        name, count = data.get("Name"), data.get("Stack", 1)
                        source_free = "FromName" not in data and "FromEntityId" not in data
                        if anatomy and source_free and isinstance(name, str) and type(count) is int and count > 0:
                            anatomy_at, species, anatomy_level = anatomy
                            if (0 <= (at - anatomy_at).total_seconds() <= 2
                                    and name.casefold().endswith(f"{species.casefold()} skull")):
                                yield {
                                    "skill": "Butchering", "action": "Skull extraction",
                                    "mob": species, "level": None, "anatomy_level": anatomy_level,
                                    "entity": None, "at": at.isoformat(" "), "items": {name: count},
                                }
                                anatomy = None
                                source = None
                                items.clear()
                                continue
                        if data.get("FromName") and type(data.get("FromEntityId")) is int:
                            source = (at, data["FromName"], data["FromEntityId"])
                            items.clear()
                            continue
                        if source and source_free:
                            if isinstance(name, str) and name and type(count) is int and count > 0:
                                items[name] += count
                                continue
                    if channel == "JSON:EarnedXP" and source and items:
                        skill, level = data.get("Skill"), data.get("OldLevel")
                        if skill in SKILLS and type(level) is int and level >= 0:
                            yield {
                                "skill": skill, "mob": source[1], "level": level,
                                "entity": source[2], "at": at.isoformat(" "),
                                "items": dict(items),
                            }
            source = None
            items.clear()


def read_sample(path):
    """Read one manually confirmed attempt per row, including empty attempts."""
    seen = set()
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = {"attempt", "skill", "mob", "level", "effective_level",
                   "anatomy_level", "tool", "build", "zone", "items"}
        if not columns.issubset(reader.fieldnames or ()):
            raise ValueError("Harvest CSV needs these columns: " + ", ".join(sorted(columns)))
        for row in reader:
            try:
                attempt = row["attempt"].strip()
                skill = row["skill"].strip().title()
                mob = row["mob"].strip()
                level, effective, anatomy = (int(row[key]) for key in
                                             ("level", "effective_level", "anatomy_level"))
                tool, build, zone = (row[key].strip() for key in ("tool", "build", "zone"))
                items = json.loads(row["items"])
                if (not attempt or attempt in seen or skill not in SKILLS or not mob
                        or min(level, effective, anatomy) < 0 or not all((tool, build, zone))
                        or not isinstance(items, dict)
                        or any(not name.strip() or type(count) is not int or count <= 0
                               for name, count in items.items())):
                    raise ValueError
            except (ValueError, TypeError, AttributeError) as error:
                raise ValueError(f"Invalid harvest attempt at CSV line {reader.line_num}.") from error
            seen.add(attempt)
            yield (skill, mob, level, effective, anatomy, tool, build, zone), items


def wilson(hits, total):
    fraction = hits / total
    z = 1.96
    denominator = 1 + z**2 / total
    center = (fraction + z**2 / (2 * total)) / denominator
    margin = z * sqrt(fraction * (1 - fraction) / total + z**2 / (4 * total**2)) / denominator
    return [round(100 * max(0, center - margin), 2), round(100 * min(1, center + margin), 2)]


def summarize_sample(path, target_items):
    groups = defaultdict(list)
    for group, items in read_sample(path):
        groups[group].append(items)
    fields = ("skill", "mob", "level", "effective_level", "anatomy_level", "tool", "build", "zone")
    for group, attempts in sorted(groups.items()):
        names = sorted(set(target_items).union(*(items.keys() for items in attempts)))
        total = len(attempts)
        rates = {}
        for name in names:
            quantities = Counter(items.get(name, 0) for items in attempts)
            hits = total - quantities[0]
            rates[name] = {
                "hits": hits,
                "units": sum(quantity * count for quantity, count in quantities.items()),
                "attempts_by_quantity": dict(sorted(quantities.items())),
                "percent": round(100 * hits / total, 2),
                "wilson_95_percent": wilson(hits, total),
            }
        yield {**dict(zip(fields, group)), "attempts": total,
               "empty_attempts": sum(not items for items in attempts), "items": rates}


def harvest_row(entry):
    target = entry["mob"]
    if entry["entity"] is not None:
        target += f' #{entry["entity"]}'
    if entry.get("action") == "Skull extraction":
        detail = f'Skull extraction · Anatomy {entry["anatomy_level"]}'
    else:
        detail = f'Level {entry["level"]}'
    items = ", ".join(f"{item} ×{qty}" for item, qty in entry["items"].items())
    return entry["at"], target, detail, items


def recent_harvest(logs, cache, player=None, limit=30):
    for path in set(cache).difference(logs):
        del cache[path]
    for path in logs:
        stat = path.stat()
        signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
        if path in cache and cache[path][0] == signature:
            continue
        recent = {skill: deque(maxlen=limit) for skill in SKILLS}
        for entry in infer_attempts(path, CHAT, player):
            recent[entry["skill"]].append(entry)
        cache[path] = signature, recent
    return {
        skill: [
            harvest_row(entry)
            for entry in nlargest(
                limit,
                (entry for _, groups in cache.values() for entry in reversed(groups[skill])),
                key=lambda entry: entry["at"],
            )
        ] for skill in SKILLS
    }


def report(args, chat_pattern=CHAT):
    output = {}
    if args.log is not None:
        attempts = list(infer_attempts(args.log, chat_pattern))
        totals = defaultdict(list)
        for attempt in attempts:
            group = (attempt["skill"], attempt.get("action", attempt["skill"]),
                     attempt["mob"], attempt["level"], attempt.get("anatomy_level"))
            totals[group].append(attempt["items"])
        results = []
        for (skill, action, mob, level, anatomy), observations in sorted(totals.items()):
            units = Counter()
            for items in observations:
                units.update(items)
            results.append({"skill": skill, "action": action, "mob": mob, "logged_level": level,
                            "anatomy_level": anatomy, "matched_batches": len(observations),
                            "units": dict(units)})
        output["inferred_log_observations"] = {"totals": results, "batches": attempts}
    if args.sample is not None:
        output["confirmed_sample"] = list(summarize_sample(args.sample, args.item))
    print(json.dumps(output, indent=2, ensure_ascii=False))
