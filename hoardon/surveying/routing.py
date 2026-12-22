"""Order survey stops by distance and handle deferred destinations."""
from dataclasses import dataclass
from functools import lru_cache
from math import dist


@dataclass(frozen=True)
class Survey:
    number: int
    name: str
    point: tuple


def route_from(origin, surveys, *, nearest_first=False):
    stops = sorted(surveys, key=lambda stop: stop.number)
    if len(stops) < 2:
        return stops
    points = [stop.point for stop in stops] + [origin]
    start = len(stops)
    distances = [[dist(a, b) for b in points] for a in points]
    by_distance = sorted(range(start), key=lambda index: (distances[start][index], index))
    locked = by_distance[:1] if nearest_first else []

    if start <= 9:
        @lru_cache(maxsize=None)
        def shortest(previous, available):
            if not available:
                return 0, ()
            options = []
            for index in available:
                tail_cost, tail = shortest(index, tuple(i for i in available if i != index))
                options.append((distances[previous][index] + tail_cost, (index, *tail)))
            return min(options)

        remaining = tuple(i for i in range(start) if i not in locked)
        _, tail = shortest(locked[-1] if locked else start, remaining)
        return [stops[i] for i in (*locked, *tail)]

    def greedy(prefix):
        order = list(prefix)
        remaining = set(range(start)).difference(prefix)
        while remaining:
            previous = order[-1] if order else start
            index = min(remaining, key=lambda i: (distances[previous][i], i))
            remaining.remove(index)
            order.append(index)
        return order

    def improve(order):
        # Improve both interior edges and the free end of the open route.
        while True:
            best = None
            saving = 0.000001
            for i in range(len(locked), start - 1):
                previous = order[i - 1] if i else start
                first = order[i]
                for j in range(i + 1, start):
                    last = order[j]
                    improvement = distances[previous][first] - distances[previous][last]
                    if j + 1 < start:
                        following = order[j + 1]
                        improvement += distances[last][following] - distances[first][following]
                    if improvement > saving:
                        best, saving = (i, j), improvement
            if best is None:
                return order
            i, j = best
            order[i:j + 1] = reversed(order[i:j + 1])

    prefix_end = locked[-1] if locked else start
    seeds = sorted((i for i in range(start) if i not in locked),
                   key=lambda i: (distances[prefix_end][i], i))[:5]
    routes = [improve(greedy([*locked, seed])) for seed in seeds]
    order = min(routes, key=lambda path: sum(distances[a][b] for a, b in zip([start, *path], path)))
    return [stops[i] for i in order]


def route_with_deferred(origin, surveys, deferred, *, nearest_first=False):
    active, postponed = [], []
    for survey in surveys:
        (postponed if survey in deferred else active).append(survey)
    if not active:
        return route_from(origin, postponed, nearest_first=nearest_first)
    order = route_from(origin, active, nearest_first=nearest_first)
    return order + route_from(order[-1].point, postponed)
