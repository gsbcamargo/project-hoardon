"""Decode Project Gorgon chat lines and identify logins, item receipts and XP awards."""
import json
import re

CHAT = re.compile(r"^(\d{2}|\d{4})(-\d\d-\d\d \d\d:\d\d:\d\d)\s+\[([^\]]+)\]\s*(.*)$")
SESSION_MARKER = re.compile(
    r"^(?:\d{2,4}-\d\d-\d\d \d\d:\d\d:\d\d\s+)?"
    r"(?:\[\w+\]\s+)?\*{8,} Logged (In As |Out\b)"
)
LOGIN_NAME = re.compile(r"Logged In As (.+?)\. Server ")


def decode_item(body):
    try:
        item = json.loads(body)
    except ValueError:
        return None
    return item if isinstance(item, dict) else None


def corpse_pickup(body, at):
    item = decode_item(body)
    if item is None:
        return None
    try:
        entity, mob = item["FromEntityId"], item["FromName"]
        item_id, name = item["TypeId"], item["Name"]
        quantity = item.get("Stack", 1)
    except KeyError:
        return None
    if (all(type(value) is int and 0 < value < 2**63 for value in (entity, item_id, quantity))
            and all(isinstance(value, str) and value.strip() for value in (mob, name))):
        return "pickup", entity, mob, at, (item_id, name, quantity)
    return None


def decode_line(raw):
    return raw.decode("utf-8", errors="replace").lstrip("\ufeff").rstrip("\r\n")


def last_login(path):
    """Return the latest character, an empty string after logout, or None without a marker."""
    player = None
    with path.open("rb") as log:
        for raw in log:
            if b"Logged " in raw and raw.endswith(b"\n"):
                line = decode_line(raw)
                if SESSION_MARKER.match(line):
                    login = LOGIN_NAME.search(line)
                    player = login[1] if login else ""
    return player


def earned_xp(line):
    match = CHAT.fullmatch(line)
    if not match or match[3] != "JSON:EarnedXP":
        return None
    try:
        data = json.loads(match[4])
        amount = data["XP"]
    except (ValueError, KeyError, TypeError):
        return None
    if type(amount) is int and amount > 0:
        return match, data
