"""Read survey clues, inventory additions and historical batches from chat logs."""
from collections import OrderedDict, deque
from datetime import datetime
from itertools import pairwise
import re

from hoardon.game.chat import CHAT, LOGIN_NAME, SESSION_MARKER, decode_line, last_login
from .motherlode import DISTANCE, REWARD
from .pickups import reopened_at, replay_pickups
from .routing import Survey

DIRECTION = r"(\d+)m (north|south|east|west)"
CLUE = re.compile(rf"The (.+?) is {DIRECTION}(?: and {DIRECTION})?\.", re.I)
AREA = re.compile(r"^(?:\d{2,4}-\d\d-\d\d \d\d:\d\d:\d\d\s+)?\*{8,} Entering Area: (.+)$")
SIGN = {"east": (1, 0), "west": (-1, 0), "north": (0, 1), "south": (0, -1)}
PIN_LIMIT = re.compile(r"You have more than your max of (\d+) survey markers; dropping least-recently-used")
COLLECTED = re.compile(r"(.+?) collected!(?: Also found .+)?", re.I)
SURVEY_ADDED = re.compile(
    r"(.+) \S+ (Mineral|Mining) Survey(?: x([1-9]\d*))? added to inventory\.", re.I
)


def survey_clue(line):
    chat = CHAT.fullmatch(line)
    if not chat or chat[3] != "Status" or not (clue := CLUE.fullmatch(chat[4])):
        return None
    name, amount, direction, other_amount, other_direction = clue.groups()
    x, y = SIGN[direction.lower()]
    point = x * int(amount), y * int(amount)
    if other_direction:
        dx, dy = SIGN[other_direction.lower()]
        if abs(dx) == abs(x):
            return None
        point = point[0] + dx * int(other_amount), point[1] + dy * int(other_amount)
    year = chat[1] if len(chat[1]) == 4 else "20" + chat[1]
    return datetime.fromisoformat(year + chat[2]), name, point


class SurveyAdditions:
    """Count maps added during the current area visit, independently of revealed clues."""

    def __init__(self, player):
        self.player = player.casefold()
        self.source = None
        self.offset = 0
        self.owner_matches = True
        self.reset()

    def reset(self, zone=None):
        self.zone = zone
        self.mineral = self.mining = 0
        self.remaining = 0

    def refresh(self, path):
        stat = path.stat()
        source = path, stat.st_dev, stat.st_ino
        if source != self.source or stat.st_size < self.offset:
            self.source = source
            self.offset = 0
            self.owner_matches = True
            self.reset()
        if self.offset == stat.st_size:
            return
        with path.open("rb") as log:
            log.seek(self.offset)
            while raw := log.readline():
                if not raw.endswith(b"\n"):
                    break
                self.offset = log.tell()
                # The game also emits JSON:AddItem and RecipeUsage for the same map.
                if b"Logged " in raw or b"Entering Area:" in raw:
                    line = decode_line(raw)
                    if SESSION_MARKER.match(line):
                        login = LOGIN_NAME.search(line)
                        self.owner_matches = bool(login and login[1].casefold() == self.player)
                        self.reset()
                    elif area := AREA.fullmatch(line):
                        self.reset(area[1])
                elif self.owner_matches and self.zone and b"[Status]" in raw and b"collected!" in raw:
                    chat = CHAT.fullmatch(decode_line(raw))
                    if chat and chat[3] == "Status" and COLLECTED.fullmatch(chat[4]):
                        self.remaining = max(0, self.remaining - 1)
                elif self.owner_matches and self.zone and b"Survey" in raw and b"[Status]" in raw:
                    chat = CHAT.fullmatch(decode_line(raw))
                    if not chat or chat[3] != "Status" or not (item := SURVEY_ADDED.fullmatch(chat[4])):
                        continue
                    if item[1].casefold() != self.zone.casefold():
                        continue
                    units = int(item[3] or 1)
                    self.remaining += units
                    if item[2].casefold() == "mineral":
                        self.mineral += units
                    else:
                        self.mining += units

    def summary(self):
        if not (self.mineral or self.mining):
            return ""
        return (f"{self.zone} · ~{self.remaining} in bag · {self.mineral + self.mining} added this visit"
                f" · {self.mineral} mineral · {self.mining} mining")


class SurveyBatch:
    def __init__(self, path, player, capture_new=False):
        self.path = path
        stat = path.stat()
        self.identity = stat.st_dev, stat.st_ino
        self.offset = stat.st_size if capture_new else 0
        self.zone = None
        self.player = player.casefold()
        self.owner_matches = True
        self.surveys = {}
        if capture_new:
            active = last_login(path)
            if active is not None and active.casefold() != self.player:
                raise ValueError(f"Log in as {player} before starting a survey capture.")
        self.recovered = set()
        self.events = []
        self.reopens = deque(maxlen=6)
        self.origin = (0, 0)
        self.position_at = None
        self.pin_order = OrderedDict()
        self.pin_limit = None
        self.watching = True

    def alignment_pins(self, route):
        remaining = set(route)
        pins = list(reversed(self.pin_order))
        if self.pin_limit is not None:
            pins = pins[:self.pin_limit]
        return [stop for stop in pins if stop in remaining and stop.point != (0, 0)]

    def observe(self, position, visible):
        self.events.append((position, {stop.number for stop in visible}))
        for stop in visible:
            self.pin_order[stop] = None
            self.pin_order.move_to_end(stop)

    def revisit(self, at, name, offset, completed):
        if self.reopens and (at - self.reopens[-1][0]).total_seconds() > 8:
            self.reopens.clear()
        self.reopens.append((at, (name.casefold(), offset)))
        group = dict.fromkeys(key for _, key in self.reopens)
        match = reopened_at(self.surveys, group)
        if match is None:
            return None
        position, visible = match
        self.observe(position, visible)
        if completed.isdisjoint(visible):
            return position
        corrected, _ = replay_pickups(self.surveys, self.events)
        if len(corrected) != len(completed) or not corrected.isdisjoint(visible):
            return None
        # Only revisit disputed names. Keep other live location matches intact.
        names = {stop.name.casefold() for stop in visible if stop in completed}
        before = {stop for stop in completed if stop.name.casefold() in names}
        after = {stop for stop in corrected if stop.name.casefold() in names}
        if len(before) != len(after):
            return None
        completed.difference_update(before)
        completed.update(after)
        return position

    def read(self, *, recover_latest=False, on_collection=None, on_distance=None, on_reward=None,
             on_clue=None, on_reveal=None):
        if recover_latest:
            return self.recover()
        with self.path.open("rb") as log:
            stat = self.path.stat()
            if (stat.st_dev, stat.st_ino) != self.identity or stat.st_size < self.offset:
                raise ValueError("Chat log changed. Start a new survey capture.")
            log.seek(self.offset)
            while raw := log.readline():
                if not raw.endswith(b"\n"):
                    break
                self.offset = log.tell()
                if not any(tag in raw for tag in (b"[Status]", b"Entering Area:", b"Logged ")):
                    continue
                line = decode_line(raw)
                marker = SESSION_MARKER.match(line)
                area = AREA.fullmatch(line)
                if marker or area:
                    return False
                elif on_collection is not None:
                    if self.owner_matches and (chat := CHAT.fullmatch(line)) and chat[3] == "Status":
                        year = chat[1] if len(chat[1]) == 4 else "20" + chat[1]
                        at = datetime.fromisoformat(year + chat[2])
                        if collected := COLLECTED.fullmatch(chat[4]):
                            on_collection(at, collected[1])
                        elif on_distance and (reading := DISTANCE.fullmatch(chat[4])):
                            on_distance(at, int(reading[1]))
                        elif on_reward and (reward := REWARD.fullmatch(chat[4])) and int(reward[1]) >= 20:
                            on_reward(at)
                        elif on_clue and (clue := survey_clue(line)):
                            on_clue(*clue)
                elif self.owner_matches and (clue := survey_clue(line)):
                    at, name, point = clue
                    self.position_at = at
                    key = name.casefold(), point
                    if key not in self.surveys:
                        self.surveys[key] = Survey(len(self.surveys) + 1, name, point)
                    survey = self.surveys[key]
                    if on_reveal:
                        on_reveal(at, survey)
                    self.pin_order[survey] = None
                    self.pin_order.move_to_end(survey)
                elif (chat := CHAT.fullmatch(line)) and chat[3] == "Status":
                    if limit := PIN_LIMIT.fullmatch(chat[4]):
                        self.pin_limit = int(limit[1])
        return True

    def recover(self):
        groups = []
        previous = None
        self.position_at = None
        with self.path.open("rb") as log:
            for raw in log:
                if not raw.endswith(b"\n"):
                    break
                self.offset = log.tell()
                if not any(tag in raw for tag in (b"[Status]", b"Entering Area:", b"Logged ")):
                    continue
                line = decode_line(raw)
                marker, area = SESSION_MARKER.match(line), AREA.fullmatch(line)
                if marker or area:
                    groups.clear()
                    self.pin_limit = None
                    previous = None
                    self.position_at = None
                    self.zone = area[1] if area else None
                    if marker:
                        login = LOGIN_NAME.search(line)
                        self.owner_matches = bool(login and login[1].casefold() == self.player)
                elif self.owner_matches and (clue := survey_clue(line)):
                    at, name, point = clue
                    if previous is None or (at - previous).total_seconds() > 8:
                        burst = {}
                        groups.append(burst)
                    previous = at
                    key = name.casefold(), point
                    burst.setdefault(key, Survey(len(burst) + 1, name, point))
                elif (chat := CHAT.fullmatch(line)) and chat[3] == "Status":
                    if collected := COLLECTED.fullmatch(chat[4]):
                        groups.append(collected[1].casefold())
                        year = chat[1] if len(chat[1]) == 4 else "20" + chat[1]
                        self.position_at = datetime.fromisoformat(year + chat[2])
                        previous = None
                    elif limit := PIN_LIMIT.fullmatch(chat[4]):
                        self.pin_limit = int(limit[1])
        self.events.clear()
        self.reopens.clear()
        self.surveys = {}
        self.pin_order.clear()
        for group in groups:
            if isinstance(group, str):
                self.events.append(group)
                continue
            reopened = reopened_at(self.surveys, group)
            observations = [reopened] if reopened else []
            if not observations and self.surveys and len(group) > 2:
                # A moving player can reveal maps from several positions in
                # one burst. Keep the batch when adjacent clues still match.
                observations = [match for pair in pairwise(group)
                                if (match := reopened_at(self.surveys, pair))]
            if observations:
                for position, visible in observations:
                    self.observe(position, visible)
            elif not self.surveys or len(group) >= 2:
                self.surveys = group
                self.pin_order = OrderedDict.fromkeys(group.values())
                self.events.clear()
        self.recovered, self.origin = replay_pickups(self.surveys, self.events)
        if not self.events or not isinstance(self.events[-1], str):
            # A later group of reveals can move the origin away from the last pickup.
            self.position_at = None
        return True
