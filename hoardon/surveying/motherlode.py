"""Estimate motherlode positions from three batches of distance readings."""
from math import dist, hypot
import re

DISTANCE = re.compile(r"The treasure is (\d+) meters? from here\.", re.I)
REWARD = re.compile(r".+(?:Metal Slab|Crystal) x(\d+) added to inventory\.", re.I)


def solve_motherlodes(rounds):
    first, second, third = rounds
    (x, y), first_ranges = first
    (bx, by), second_ranges = second
    (cx, cy), third_ranges = third
    bx, by, cx, cy = bx - x, by - y, cx - x, cy - y
    determinant = bx * cy - by * cx
    if min(hypot(bx, by), hypot(cx, cy)) < 100 or abs(determinant) < 0.18 * hypot(bx, by) * hypot(cx, cy):
        raise ValueError("Move farther from the first two positions and off the line between them.")
    if not first_ranges or len(first_ranges) != len(second_ranges) or len(first_ranges) != len(third_ranges):
        raise ValueError("Scan the same maps once each, in the same order.")
    points = []
    for r1, r2, r3 in zip(first_ranges, second_ranges, third_ranges):
        u = (r1 * r1 - r2 * r2 + bx * bx + by * by) / 2
        v = (r1 * r1 - r3 * r3 + cx * cx + cy * cy) / 2
        point = x + (u * cy - by * v) / determinant, y + (bx * v - u * cx) / determinant
        if any(abs(dist(point, origin) - radius) > 70
               for origin, radius in ((first[0], r1), (second[0], r2), (third[0], r3))):
            raise ValueError("Readings disagree. Keep the map fixed and scan the maps in the same order.")
        points.append(tuple(round(value) for value in point))
    return points
