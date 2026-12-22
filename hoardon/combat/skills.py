"""Combine the character report's XP snapshot with subsequent chat awards."""
from datetime import datetime, timedelta, timezone
import json
from math import ceil
import re

from hoardon.game.chat import SESSION_MARKER, decode_line, earned_xp
from .events import parse_chat, wisdom_notice

LOGIN = re.compile(r"Logged In As (.+?)\. Server (.+?)\. Timezone Offset ([+-])(\d\d):(\d\d):\d\d")
XP_RATE_MIN_SECONDS = 60
COMBAT_SKILLS = set("""
AnimalHandling Archery Bard BattleChemistry Druid FairyMagic FireMagic Hammer
IceMagic Knife Mentalism Necromancy Priest Psychology Shield Staff Sword
Unarmed Vampirism Warden WeatherWitching Werewolf Cow Deer GiantBat
GiantRat Pig Rabbit Spider Fox Butterfly
""".split())


class RecentCombatPair:
    def __init__(self, player):
        self.player = player
        self.cache = {}

    def get(self, logs):
        for path in sorted(logs, key=lambda log: log.name, reverse=True):
            stat = path.stat()
            signature = stat.st_ino, stat.st_size, stat.st_mtime_ns
            if path not in self.cache or self.cache[path][0] != signature:
                self.cache[path] = signature, self.read(path)
            if pair := self.cache[path][1]:
                return pair
        return ()

    def read(self, path):
        pair = ()
        stamp = None
        skills = {}
        kill = False
        owner = None
        with path.open("rb") as log:
            for raw in log:
                if not raw.endswith(b"\n"):
                    break
                if not any(tag in raw for tag in (b"Logged ", b"JSON:EarnedXP", b"(FATALITY!)", b"Combat Wisdom: Killed")):
                    continue
                line = decode_line(raw)
                marker = SESSION_MARKER.match(line)
                timestamp = line[:17] if line[2:3] == "-" else line[:19]
                if marker or timestamp != stamp:
                    if kill and len(skills) == 2:
                        pair = tuple(skills)
                    stamp = timestamp
                    skills.clear()
                    kill = False
                if marker:
                    login = LOGIN.search(line)
                    owner = bool(login and login[1].casefold() == self.player.casefold())
                elif owner is not False:
                    if award := earned_xp(line):
                        skill = award[1].get("Skill")
                        if isinstance(skill, str) and skill in COMBAT_SKILLS:
                            skills[skill] = None
                    if ((event := parse_chat(line, self.player)) and event[0] == "kill"
                            or (owner and wisdom_notice(line))):
                        kill = True
        return tuple(skills) if kill and len(skills) == 2 else pair


def skill_name(skill):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", skill.replace("_", " "))


class SkillProgress:
    def __init__(self, player):
        self.player = player.casefold()
        self.report = None
        self.skills = {}
        self.progress = {}
        self.positions = {}

    def refresh(self, logs):
        reports = {}
        for directory in {path.parent.parent / "Reports" for path in logs}:
            for path in directory.glob("Character_*.json"):
                if path.name.casefold().startswith(f"character_{self.player}_"):
                    stat = path.stat()
                    reports[path] = stat.st_ino, stat.st_mtime_ns, stat.st_size
        if not reports:
            return
        path = max(reports, key=lambda report: (reports[report][1], report))
        signature = path, reports[path]
        if self.report != signature:
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                timestamp = datetime.fromisoformat(data["Timestamp"].strip().replace("Z", "+00:00"))
                skills = {
                    skill: (entry["Level"], entry["XpNeededForNextLevel"], entry["XpTowardNextLevel"])
                    for skill, entry in data["Skills"].items()
                }
                if (timestamp.tzinfo is None or data["Character"].casefold() != self.player
                        or any(type(value) is not int for entry in skills.values() for value in entry)):
                    return
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                return
            self.timestamp = timestamp
            self.server = data.get("ServerName")
            self.skills = skills
            self.progress = skills.copy()
            self.positions.clear()
            self.report = signature

        for log in sorted(log for log in logs if log.parent.parent == path.parent.parent):
            if log.stat().st_mtime >= self.timestamp.timestamp():
                self.read_log(log)

    def read_log(self, path):
        position, matches, tz = self.positions.get(path, (0, True, None))
        with path.open("rb") as stream:
            stream.seek(position)
            while raw := stream.readline():
                if not raw.endswith(b"\n"):
                    break
                position = stream.tell()
                line = decode_line(raw)
                marker = SESSION_MARKER.match(line)
                if marker:
                    matches = False
                    if login := LOGIN.search(line):
                        character, server, sign, hours, minutes = login.groups()
                        matches = character.casefold() == self.player and server == self.server
                        offset = timedelta(hours=int(hours), minutes=int(minutes))
                        tz = timezone(-offset if sign == "-" else offset)
                elif matches and (award := earned_xp(line)):
                    self.apply_award(*award, tz)
        self.positions[path] = position, matches, tz

    def apply_award(self, match, data, tz):
        skill = data.get("Skill")
        if not isinstance(skill, str) or skill not in self.progress:
            return
        year, date = match.groups()[:2]
        try:
            at = datetime.fromisoformat(("20" + year if len(year) == 2 else year) + date)
        except ValueError:
            return
        at = at.replace(tzinfo=tz) if tz else at.astimezone()
        if at <= self.timestamp:
            return
        level, target, earned = self.progress[skill]
        new_level = data.get("NewLevel")
        if type(new_level) is not int or new_level < level:
            return
        if new_level > level:
            self.progress[skill] = new_level, None, 0
        elif target is not None:
            self.progress[skill] = level, target, earned + data["XP"]

    def describe(self, skill, session_xp, elapsed):
        if skill not in self.progress:
            return "Export a character report to show XP remaining"
        level, target, earned = self.progress[skill]
        if target is None or (target > 0 and earned >= target):
            return "Refresh the character report for the next XP target"
        if target <= 0:
            return "No next-level XP target in the character report"
        remaining = target - earned
        estimate = "Waiting for skill XP"
        if session_xp and elapsed < XP_RATE_MIN_SECONDS:
            estimate = "Measuring XP rate"
        elif session_xp:
            minutes = ceil(remaining * elapsed / session_xp / 60)
            hours, minutes = divmod(minutes, 60)
            estimate = f"~{hours:,}h {minutes:02d}m" if hours else f"~{minutes}m"
        return f"{remaining:,} XP to level {level + 1} · {estimate}"
