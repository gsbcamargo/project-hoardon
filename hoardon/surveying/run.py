"""State of one survey route. All decisions here work without a desktop or overlay."""
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from time import monotonic

from .inventory import route_entries
from .pickups import PickupClue, pickup_match
from .routing import Survey, route_with_deferred


@dataclass(frozen=True)
class PendingPickup:
    at: datetime
    name: str
    clue: PickupClue | None
    deadline: float
    slot: int | None


class SurveyRun:
    def __init__(self, batch=None):
        self.batch = batch
        self.origin = batch.origin if batch else (0, 0)
        self.completed = set(batch.recovered) if batch else set()
        self.deferred = set()
        self.bag = None
        self.mother_stops = None
        self.pending = deque()
        self.recent_clues = {}
        self.route = []
        if batch:
            self.plan(nearest_first=bool(self.completed))

    def plan(self, *, nearest_first=False):
        stops = self.mother_stops if self.mother_stops is not None else self.batch.surveys.values()
        remaining = (stop for stop in stops if stop not in self.completed)
        self.route = route_with_deferred(self.origin, remaining, self.deferred, nearest_first=nearest_first)

    def slots(self):
        """Only measured bag slots are safe for click matching and highlighting."""
        if self.bag and self.mother_stops is None and all(s in self.bag.opened for s in self.route):
            return self.bag.remaining(self.completed)
        return None

    def inventory_slots(self):
        if self.mother_stops is not None or not self.batch:
            return None
        return self.slots() or self.batch.inventory.slots(self.route)

    def entries(self):
        return route_entries(self.route, self.inventory_slots())

    def map_bag(self, grid, capturing):
        if not capturing:
            if grid.total != len(self.route):
                raise ValueError(f"Mapped {grid.total} slots for {len(self.route)} remaining surveys. Check the last slot.")
            slots = self.inventory_slots()
            ordered = sorted(self.route, key=lambda stop: slots[stop] if slots else stop.number)
            grid.opened = {stop: slot for slot, stop in enumerate(ordered, 1)}
        self.bag = grid

    def start_motherlodes(self, points, position):
        self.mother_stops = [Survey(i, "Motherlode", point) for i, point in enumerate(points, 1)]
        self.origin = position
        self.completed.clear()
        self.deferred.clear()
        self.pending.clear()
        self.recent_clues.clear()
        self.batch.position_at = None
        self.plan(nearest_first=True)

    def defer(self, stops, position=None):
        self.deferred.update(stop for stop in stops if stop in self.route)
        if position is not None:
            self.origin = position
            self.batch.position_at = None
        self.plan(nearest_first=True)

    def complete(self, stop, position=None, *, at=None):
        if stop not in self.route:
            return
        if self.mother_stops is None:
            self.batch.reopens.clear()
            self.batch.events.append((stop.point, {stop.number}))
            self.batch.events.append(stop.name.casefold())
        self.completed.add(stop)
        self.batch.pin_order.pop(stop, None)
        self.origin = stop.point if position is None else position
        self.batch.position_at = at
        self.plan(nearest_first=True)

    def confirm(self, stop):
        if stop not in self.route:
            return
        for pickup in self.pending:
            if pickup.name.casefold() == stop.name.casefold():
                self.pending.remove(pickup)
                break
        self.complete(stop)

    def remember_clue(self, at, name, offset, position=None):
        """Return True if reopening maps corrected an earlier pickup."""
        if self.mother_stops is not None:
            return False
        slot = self.bag.clicked_slot(at) if self.bag else None
        opened = self.bag.pickup(slot, name, self.completed) if slot and self.slots() else None
        self.recent_clues[name.casefold()] = PickupClue(at, offset, opened, position)
        before = self.completed.copy()
        corrected_at = self.batch.revisit(at, name, offset, self.completed)
        if corrected_at is not None:
            self.origin = corrected_at
            self.batch.position_at = at
            self.plan(nearest_first=True)
        return before != self.completed

    def collected(self, at, name):
        if self.mother_stops is not None and "motherlode" in name.casefold():
            name = "Motherlode"
        if any(stop.name.casefold() == name.casefold() for stop in self.route):
            slot = self.bag.clicked_slot(at) if self.bag and self.mother_stops is None else None
            clue = self.recent_clues.pop(name.casefold(), None)
            self.pending.append(PendingPickup(at, name, clue, monotonic() + 2, slot))

    def resolve(self, live_position=None):
        """Resolve in receipt order so each bag slot reflects all earlier removals."""
        estimated = []
        while self.pending:
            pickup = self.pending[0]
            clicked = None
            if pickup.slot and self.slots():
                clicked = self.bag.pickup(pickup.slot, pickup.name, self.completed)
            samples = live_position(pickup.at, all_samples=True) if live_position else ()
            allow_estimate = live_position is None or monotonic() >= pickup.deadline
            stop, inferred = pickup_match(
                pickup.name, self.route, self.origin, self.batch.position_at, pickup.at,
                clicked=clicked, samples=samples, clue=pickup.clue, allow_estimate=allow_estimate
            )
            if stop is None and not allow_estimate:
                break
            self.pending.popleft()
            if stop is not None:
                if inferred:
                    estimated.append(stop)
                self.complete(stop, at=pickup.at)
        return estimated
