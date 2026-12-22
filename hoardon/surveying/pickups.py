"""Match collections and re-opened clues to stops, including during recovery."""
from dataclasses import dataclass
from datetime import datetime
from heapq import nsmallest
from math import dist
from statistics import median

from .routing import Survey


def match_collection(name, route, position, *, samples=()):
    name = name.casefold()
    matching = [stop for stop in route if stop.name.casefold() == name]
    positions = (position, *samples) if position is not None else tuple(samples)
    if not positions:
        return matching[0] if len(matching) == 1 else None
    center = tuple(map(median, zip(*positions)))
    nearby = sorted((dist(stop.point, center), stop.number, stop) for stop in matching)
    if nearby and nearby[0][0] <= 125 and (len(nearby) == 1 or nearby[1][0] - nearby[0][0] >= 25):
        return nearby[0][2]
    return None


def estimate_collection(name, route, samples, fallback):
    matching = [stop for stop in route if stop.name.casefold() == name.casefold()]
    if not matching:
        return None
    # One passing frame over a neighboring pin shouldn't outweigh the pickup.
    position = tuple(map(median, zip(*samples))) if samples else fallback
    if samples and all(dist(stop.point, position) > 125 for stop in matching):
        position = fallback
    return min(matching, key=lambda stop: dist(stop.point, position))


@dataclass(frozen=True)
class PickupClue:
    at: datetime
    offset: tuple
    opened: Survey | None
    position: tuple | None


def pickup_match(name, route, origin, previous_at, at, *, clicked=None, samples=(), clue=None,
                 allow_estimate=True):
    """Match a collection to a remaining survey, independent of the planned order."""
    candidates = [stop for stop in route if stop.name.casefold() == name.casefold()]
    if len(candidates) <= 1:
        return (candidates[0] if candidates else None), False
    if clue and not (0 <= (at - clue.at).total_seconds() <= 8 and dist(clue.offset, (0, 0)) <= 125):
        clue = None

    # A nearby re-open also tells us where the player would have been at
    # that earlier time. Use both legs to reject a jump to a distant namesake.
    # This is a travel estimate with slack for rounded log seconds, not a
    # speed limit. Keep all choices when none fit or two sensors agree.
    def reachable(point, when):
        if previous_at is None or when < previous_at:
            return True
        return dist(origin, point) <= 35 + 32 * (when - previous_at).total_seconds()

    nearby = [stop for stop in candidates if reachable(stop.point, at)] or candidates
    if clue:
        nearby = [stop for stop in nearby if reachable(
            (stop.point[0] - clue.offset[0], stop.point[1] - clue.offset[1]), clue.at
        )] or nearby
    center = tuple(map(median, zip(*samples))) if samples else None
    arrow = match_collection(name, candidates, center) if center is not None else None
    if clicked is not None and clicked == arrow:
        return clicked, False

    # A click on a survey just outside collection range emits a clue instead
    # of a pickup. Retain that survey's identity through the subsequent pickup.
    bag_stop = clicked or (clue.opened if clue else None)
    if clue and clue.position is not None:
        target = tuple(a + b for a, b in zip(clue.position, clue.offset))
        if center is None or dist(target, center) <= 35:
            indicated = match_collection(name, nearby, target)
            if indicated and dist(indicated.point, target) <= 35:
                return indicated, False
    if bag_stop in nearby:
        if (center is None or dist(bag_stop.point, center) <= 125 or arrow not in nearby
                or dist(arrow.point, center) > 35):
            return bag_stop, False
    if arrow in nearby:
        return arrow, False
    if not allow_estimate and not samples and len(nearby) > 1:
        return None, False
    return estimate_collection(name, nearby, samples, origin), True


def reopened_at(original, reveals):
    """Find the largest unambiguous set of reopens from one player location."""
    if len(reveals) < 2 or not original:
        return None
    # Differences between rounded offsets can vary by two meters. A player
    # can also start moving before the last clue in a burst.
    shifts = {}
    for name, (x, y) in reveals:
        for stop in original.values():
            if stop.name.casefold() != name:
                continue
            dx, dy = stop.point[0] - x, stop.point[1] - y
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    shifts.setdefault((dx + i, dy + j), []).append((stop, (name, x, y), (dx, dy)))
    best = max(map(len, shifts.values()), default=0)
    if best < max(2, (len(reveals) + 1) // 2):
        return None
    matches = {}
    for group in shifts.values():
        if len(group) != best:
            continue
        visible, offsets, displacements = zip(*group)
        if len(set(visible)) == best and len(set(offsets)) == best:
            matches[visible] = tuple(map(median, zip(*displacements)))
    if len(matches) == 1:
        visible, shift = matches.popitem()
        return shift, visible
    return None


def replay_pickups(surveys, events):
    # The log records the mineral name but no inventory slot. Keep alternatives
    # until later pickups or repeated reveals distinguish same-name locations.
    by_number = {stop.number: stop for stop in surveys.values()}
    # Reserve every later sighting *before* pruning possible paths. Otherwise
    # all 32 surviving paths can already have consumed a survey still in hand.
    last_seen = {}
    for index, event in enumerate(events):
        if not isinstance(event, str):
            for number in event[1]:
                last_seen[number] = index
    paths = [(0, (), (0, 0))]
    for index, event in enumerate(events):
        if isinstance(event, str):
            candidates = [s for s in surveys.values() if s.name.casefold() == event
                          and last_seen.get(s.number, -1) < index]
            paths = nsmallest(32, (
                (cost + dist(position, stop.point), taken + (stop.number,), stop.point)
                for cost, taken, position in paths for stop in candidates if stop.number not in taken
            )) or paths
        else:
            position, _ = event
            paths = [(cost, taken, position) for cost, taken, _ in paths]
    _, taken, position = paths[0]
    return {by_number[number] for number in taken}, position
