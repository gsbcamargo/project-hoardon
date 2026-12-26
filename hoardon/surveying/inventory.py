"""Translate survey identities and inventory clicks into ten-column bag positions."""
from collections import deque

INVENTORY_COLUMNS = 10


class SurveyOrder:
    """Keep the last complete bag pass separate from first-seen survey IDs."""

    def __init__(self):
        self.order = {}
        self.rescan = {}
        self.possible_first = None
        self.previous = None

    def reveal(self, stop, *, after_pause=False):
        if stop == self.previous and not after_pause:
            return
        self.previous = stop
        # A pause before an unseen clue can mark a missed first slot. Only
        # accept it if the old first clue follows and the whole bag is read.
        if self.order and stop == next(iter(self.order)):
            self.rescan = {}
            if self.possible_first is not None and not after_pause:
                self.rescan[self.possible_first] = None
            self.rescan[stop] = None
        self.possible_first = stop if after_pause and stop not in self.order else None
        self.order[stop] = None
        if self.rescan:
            self.rescan[stop] = None
            # Spot checks must not shift slots. Wait until the pass includes
            # every known survey, including any missed on the first pass.
            if len(self.rescan) == len(self.order):
                self.order = self.rescan
                self.rescan = {}

    def slots(self, remaining):
        active = set(remaining)
        ordered = (stop for stop in self.order if stop in active)
        slots = {stop: slot for slot, stop in enumerate(ordered, 1)}
        return slots if len(slots) == len(active) else None


def route_entries(route, slots=None):
    if slots is None:
        slots = {stop: slot for slot, stop in enumerate(sorted(route, key=lambda s: s.number), 1)}
    entries = []
    for stop in route:
        slot = slots[stop]
        row, column = divmod(slot - 1, INVENTORY_COLUMNS)
        entries.append((stop, row + 1, column + 1))
    return entries


class SurveyBag:
    """Pair survey reveals with clicks inside a calibrated ten-column bag."""

    def __init__(self, first, tenth, last):
        self.x, self.y = first
        self.pitch = (tenth[0] - self.x) / (INVENTORY_COLUMNS - 1)
        if self.pitch < 12 or abs(tenth[1] - self.y) > self.pitch / 2:
            raise ValueError("Click the centers of columns 1 and 10 on the first survey row.")
        self.total = self.slot(*last)
        if not self.total:
            raise ValueError("Click the last survey in the same inventory grid.")
        self.clicks = deque(maxlen=100)
        self.opened = {}

    def slot(self, x, y):
        col = round((x - self.x) / self.pitch)
        row = round((y - self.y) / self.pitch)
        if 0 <= col < INVENTORY_COLUMNS and row >= 0:
            return row * INVENTORY_COLUMNS + col + 1
        return None

    def target(self, stop, completed):
        slot = self.remaining(completed).get(stop)
        if slot is None:
            return None
        row, col = divmod(slot - 1, INVENTORY_COLUMNS)
        return self.x + col * self.pitch, self.y + row * self.pitch, 0.9 * self.pitch

    def click(self, when, x, y):
        slot = self.slot(x, y)
        if slot and slot <= self.total:
            self.clicks.append((when, slot))

    def clicked_slot(self, at):
        # The log rounds timestamps down to the second. Consume clicks in order.
        while self.clicks:
            when, slot = self.clicks[0]
            delta = (when - at).total_seconds()
            if delta >= 1:
                break
            self.clicks.popleft()
            if delta < -0.6:
                continue
            return slot
        return None

    def reveal(self, at, stop):
        slot = self.clicked_slot(at)
        if slot and stop not in self.opened and slot not in self.opened.values():
            self.opened[stop] = slot

    def remaining(self, completed):
        removed = {self.opened[stop] for stop in completed if stop in self.opened}
        return {stop: slot - sum(other < slot for other in removed)
                for stop, slot in self.opened.items() if stop not in completed}

    def pickup(self, slot, name, completed):
        if slot is None:
            return None
        return next((stop for stop, number in self.remaining(completed).items()
                     if number == slot and stop.name.casefold() == name.casefold()), None)
