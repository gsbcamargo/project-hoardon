"""Read survey clues, inventory additions and historical batches from chat logs."""
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
import re

from hoardon.game.chat import CHAT, LOGIN_NAME, SESSION_MARKER, decode_line, last_login
from .inventory import SurveyOrder
from .motherlode import DISTANCE, REWARD
from .pickups import reopened_at, replay_pickups
from .routing import Survey

REVEAL_GAP = 8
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


@dataclass
class RevealGroup:
    """Consecutive reveals, with enough context to distinguish a pause from a new run."""

    gap: float | None
    expected: int
    new_maps: bool
    immediate_pickup: str | None = None
    clues: list[tuple[str, tuple[int, int]]] = field(default_factory=list)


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
                elif self.owner_matches and self.zone and b"[Status]" in raw:
                    chat = CHAT.fullmatch(decode_line(raw))
                    if chat and chat[3] == "Status":
                        self.record(chat[4])

    def record(self, message):
        if COLLECTED.fullmatch(message):
            self.remaining = max(0, self.remaining - 1)
        elif self.zone and (item := SURVEY_ADDED.fullmatch(message)):
            if item[1].casefold() != self.zone.casefold():
                return
            units = int(item[3] or 1)
            self.remaining += units
            if item[2].casefold() == "mineral":
                self.mineral += units
            else:
                self.mining += units

    @property
    def has_additions(self):
        return bool(self.mineral or self.mining)

    def summary(self):
        if not self.has_additions:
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
        self.inventory = SurveyOrder()
        self.pin_limit = None
        self.watching = True
        self.previous_visit = False

    def alignment_pins(self, route):
        remaining = set(route)
        pins = list(reversed(self.pin_order))
        if self.pin_limit is not None:
            pins = pins[:self.pin_limit]
        return [stop for stop in pins if stop in remaining and stop.point != (0, 0)]

    def _reveal(self, name, point, *, after_pause=False):
        key = name.casefold(), point
        if key not in self.surveys:
            self.surveys[key] = Survey(len(self.surveys) + 1, name, point)
        survey = self.surveys[key]
        self.inventory.reveal(survey, after_pause=after_pause)
        self.pin_order[survey] = None
        self.pin_order.move_to_end(survey)
        return survey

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
                    previous = self.position_at
                    self.position_at = at
                    paused = previous is not None and (at - previous).total_seconds() > REVEAL_GAP
                    survey = self._reveal(name, point, after_pause=paused)
                    if on_reveal:
                        on_reveal(at, survey)
                elif (chat := CHAT.fullmatch(line)) and chat[3] == "Status":
                    if limit := PIN_LIMIT.fullmatch(chat[4]):
                        self.pin_limit = int(limit[1])
        return True

    def _clear_route(self):
        self.surveys.clear()
        self.inventory = SurveyOrder()
        self.pin_order.clear()
        self.events.clear()

    def _continues_capture(self, group, keys):
        if self.events or group.gap is None:
            return False
        if self.surveys.keys() <= keys.keys():
            return True
        if not group.expected:
            return group.gap <= 60
        total = len(self.surveys.keys() | keys.keys())
        return total <= group.expected and (total > len(self.surveys) or group.gap <= 60)

    def _restore_group(self, group):
        keys = dict.fromkeys((name.casefold(), point) for name, point in group.clues)
        paused = self._continues_capture(group, keys)
        # A lone clue immediately followed by the same pickup can be a
        # recheck from the destination. Don't invent a second copy on reload.
        if paused and not group.expected and len(keys) == 1:
            name, point = next(iter(keys))
            if group.immediate_pickup == name and (name, point) not in self.surveys and any(
                known == name for known, _ in self.surveys
            ):
                return
        # A matching pattern at a new offset indicates movement, even during
        # a short pause. Exact duplicates at the starting spot just refresh pins.
        match = reopened_at(self.surveys, keys)
        if match and (not paused or match[0] != (0, 0)):
            self.observe(*match)
            return
        if self.surveys and not paused:
            # While moving, only adjacent clues may have a common origin.
            observations = [obs for pair in pairwise(keys)
                            if (obs := reopened_at(self.surveys, pair))]
            if observations:
                for observation in observations:
                    self.observe(*observation)
                return
            # Reading a few maps while moving can produce offsets that no
            # longer share an origin. Keep an unfinished route in that case.
            pickups = sum(isinstance(event, str) for event in self.events)
            remaining = len(self.surveys) - pickups
            known_names = {name for name, _ in self.surveys}
            rechecking = pickups and not group.new_maps and len(keys) < remaining
            if len(keys) < 2 and not group.new_maps:
                return
            if rechecking and all(name in known_names for name, _ in keys):
                return
            self._clear_route()
        for index, (name, point) in enumerate(group.clues):
            self._reveal(name, point, after_pause=paused and index == 0)

    def _read_visit(self):
        """Keep visits separate and forget prior visits at every login boundary."""
        visits = {}
        groups = []
        additions = SurveyAdditions(self.player)
        added_at_last_group = 0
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
                    if marker:
                        visits.clear()
                    elif self.zone and (groups or additions.has_additions):
                        visits[self.zone] = groups, self.pin_limit
                    groups = []
                    self.pin_limit = None
                    previous = None
                    self.position_at = None
                    self.zone = area[1] if area else None
                    additions.reset(self.zone)
                    added_at_last_group = 0
                    if marker:
                        login = LOGIN_NAME.search(line)
                        self.owner_matches = bool(login and login[1].casefold() == self.player)
                elif not self.owner_matches:
                    continue
                elif clue := survey_clue(line):
                    at, name, point = clue
                    gap = (at - previous).total_seconds() if previous else None
                    if gap is None or gap > REVEAL_GAP:
                        added = additions.mineral + additions.mining
                        burst = RevealGroup(gap, additions.remaining, added > added_at_last_group)
                        added_at_last_group = added
                        groups.append(burst)
                    previous = at
                    burst.clues.append((name, point))
                elif (chat := CHAT.fullmatch(line)) and chat[3] == "Status":
                    additions.record(chat[4])
                    if collected := COLLECTED.fullmatch(chat[4]):
                        groups.append(collected[1].casefold())
                        year = chat[1] if len(chat[1]) == 4 else "20" + chat[1]
                        self.position_at = datetime.fromisoformat(year + chat[2])
                        if previous is not None and 0 <= (self.position_at - previous).total_seconds() <= REVEAL_GAP:
                            burst.immediate_pickup = collected[1].casefold()
                        previous = None
                    elif limit := PIN_LIMIT.fullmatch(chat[4]):
                        self.pin_limit = int(limit[1])
        # Prior visits are eligible only before any new survey activity.
        self.previous_visit = not groups and not additions.has_additions and self.zone in visits
        if self.previous_visit:
            groups, self.pin_limit = visits[self.zone]
        return groups

    def recover(self):
        groups = self._read_visit()
        self._clear_route()
        self.reopens.clear()
        for group in groups:
            if isinstance(group, str):
                self.events.append(group)
            else:
                self._restore_group(group)
        self.recovered, self.origin = replay_pickups(self.surveys, self.events)
        if self.previous_visit and len(self.recovered) == len(self.surveys):
            self._clear_route()
            self.recovered.clear()
        if not self.events or not isinstance(self.events[-1], str):
            # A later group of reveals can move the origin away from the last pickup.
            self.position_at = None
        return True
