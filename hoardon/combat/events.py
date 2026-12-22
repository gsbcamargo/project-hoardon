"""Identify direct and indirect kills and correlate corpse pickups."""
import re

from hoardon.game.chat import CHAT, corpse_pickup

FATALITY = re.compile(r"^.+? on (?P<mob>.+?) #(?P<entity>\d+)(?:\s+\(CRIT[^)]*\))?!?\s+Dmg: .+\(FATALITY!\)$")


def parse_chat(line, player):
    match = CHAT.match(line)
    if not match:
        return None
    year, date, channel, body = match.groups()
    at = ("20" + year if len(year) == 2 else year) + date
    if channel == "Combat":
        sender, separator, attack = body.partition(": ")
        kill = FATALITY.fullmatch(attack)
        if separator and sender.casefold() == player.casefold() and kill:
            return "kill", int(kill["entity"]), kill["mob"], at, ()
    if channel == "JSON:AddItem":
        return corpse_pickup(body, at)
    return None


WISDOM_KILL = re.compile(r"You earned \d+ Combat Wisdom: Killed (?:the )?(.+)", re.I)
INDIRECT_HIT = re.compile(r"(.+?) #(\d+): Suffered indirect dmg: .*?-\d+ health.*")


def wisdom_notice(line):
    match = CHAT.fullmatch(line)
    if match and match[3] == "Status" and WISDOM_KILL.fullmatch(match[4]):
        return match
    return None


def wisdom_kill(notice, next_line):
    combat = CHAT.fullmatch(next_line)
    if not combat or combat[3] != "Combat" or combat.groups()[:2] != notice.groups()[:2]:
        return None
    hit = INDIRECT_HIT.fullmatch(combat[4])
    if not hit or hit[1].casefold() != WISDOM_KILL.fullmatch(notice[4])[1].casefold():
        return None
    year = notice[1]
    at = ("20" + year if len(year) == 2 else year) + notice[2]
    return "kill", int(hit[2]), hit[1], at, ()
