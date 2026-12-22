"""Match visible survey diamonds to the north-up survey coordinate pattern."""
from collections import defaultdict
from itertools import combinations, permutations
from math import dist


def mining_pin_centers(pixbuf, *, dimmed=False):
    """Find the dark diagonal frame and light face of a mining map pin."""
    frame = ((-3, -6), (-2, -6), (-1, -6), (0, -6), (-4, -5), (-3, -5), (0, -5),
             (1, -5), (-6, -4), (-5, -4), (1, -4), (2, -4), (-6, -3), (2, -3),
             (3, -3), (4, -3), (-6, -2), (4, -2), (5, -2), (-6, -1), (5, -1),
             (6, -1), (-6, 0), (6, 0), (-6, 1), (-5, 1), (-5, 2), (-4, 2), (-3, 2),
             (-3, 3), (-2, 3), (6, 3), (-2, 4), (-1, 4), (6, 4), (-1, 5),
             (0, 5), (5, 5), (6, 5), (0, 6), (1, 6), (3, 6), (4, 6))
    face = ((-4, -3), (-1, -3), (0, -3), (1, -3), (-2, -2), (3, -2), (-1, -1),
            (4, -1), (0, 0), (2, 0), (0, 1), (1, 1), (2, 1), (3, 1), (4, 1),
            (1, 2), (2, 2), (3, 2), (4, 2), (2, 3), (3, 3), (2, 4))
    width, height = pixbuf.get_width(), pixbuf.get_height()
    stride, channels = pixbuf.get_rowstride(), pixbuf.get_n_channels()
    pixels = pixbuf.get_pixels()
    dark, light = bytearray(width * height), bytearray(width * height)
    dark_max, light_min = (65, 82) if dimmed else (90, 120)
    for y in range(height):
        for x in range(width):
            pixel = y * stride + x * channels
            r, g, b = pixels[pixel:pixel + 3]
            index = y * width + x
            dark[index] = max(r, g, b) <= dark_max
            light[index] = min(r, g, b) >= light_min and max(r, g, b) - min(r, g, b) <= 95
    frame_offsets = [y * width + x for x, y in frame]
    face_offsets = [y * width + x for x, y in face]
    matches = []
    for y in range(6, height - 6):
        for x in range(6, width - 6):
            index = y * width + x
            if not light[index] or not (dark[index - 6] or dark[index + 6]):
                continue
            border = sum(dark[index + offset] for offset in frame_offsets)
            if border < 30:
                continue
            inside = sum(light[index + offset] for offset in face_offsets)
            if inside >= 14:
                matches.append((border + inside, x, y))
    pins = []
    for _, x, y in sorted(matches, reverse=True):
        if all((x - px) ** 2 + (y - py) ** 2 > 49 for px, py in pins):
            pins.append((x, y))
    return sorted(pins)


def pin_centers(pixbuf, *, dimmed=False):
    pixels = pixbuf.get_pixels()
    width, height = pixbuf.get_width(), pixbuf.get_height()
    stride, channels = pixbuf.get_rowstride(), pixbuf.get_n_channels()
    cyan = set()
    min_green, min_blue, min_contrast = (82, 105, 58) if dimmed else (110, 135, 80)
    for y in range(height):
        for x in range(width):
            offset = y * stride + x * channels
            r, g, b = pixels[offset:offset + 3]
            if r <= 70 and g >= min_green and b >= min_blue and g - r >= min_contrast and b >= g * 0.85:
                cyan.add((x, y))
    pins = []
    while cyan:
        group = [cyan.pop()]
        for x, y in group:
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    neighbor = x + dx, y + dy
                    if neighbor in cyan:
                        cyan.remove(neighbor)
                        group.append(neighbor)
        if not 5 <= len(group) <= 85:
            continue
        xs, ys = zip(*group)
        if 4 <= max(xs) - min(xs) <= 15 and 2 <= max(ys) - min(ys) <= 15:
            # The color cluster sits slightly below the diamond's top.
            pins.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2))
    return sorted(pins)


def fit_small_group(world, pins):
    """Fit a complete group of two to four pins on a north-up map."""
    if len(world) != len(pins) or len(world) < 2:
        return None
    # The farthest pair determines a stable scale, even on a shared axis.
    a, b = max(combinations(range(len(world)), 2), key=lambda pair: dist(world[pair[0]], world[pair[1]]))
    dx, dy = (world[b][i] - world[a][i] for i in (0, 1))
    fits = []
    for order in permutations(pins):
        if dist(order[a], order[b]) < 20:
            continue
        px, py = (order[b][i] - order[a][i] for i in (0, 1))
        scale = (dx * px + dy * py) / (dx * dx + dy * dy)
        if scale <= 0:
            continue
        offsets = [(u - scale * x, v - scale * y) for (x, y), (u, v) in zip(world, order)]
        origin = tuple(sum(axis) / len(world) for axis in zip(*offsets))
        error = max(dist(origin, offset) for offset in offsets)
        if error <= 3:
            fits.append((error, origin, scale))
    if len(fits) != 1:
        return None
    _, origin, scale = fits[0]
    return origin, (scale, scale), len(world)


def fit_pins(targets, pins, tolerance=8):
    world = sorted({(x, -y) for x, y in targets})
    if len(world) < 5:
        return fit_small_group(world, pins)
    if len(pins) < 5:
        return None
    grid = defaultdict(list)
    for index, (x, y) in enumerate(pins):
        grid[int(x // tolerance), int(y // tolerance)].append((index, x, y))
    screen_pairs = list(permutations(pins, 2))
    ranked_pairs = sorted(combinations(world, 2),
                          key=lambda pair: abs((pair[0][0] - pair[1][0]) * (pair[0][1] - pair[1][1])),
                          reverse=True)
    # A crop may hide the farthest pins, so also try pairs from across the list.
    world_pairs = ranked_pairs[:70] + ranked_pairs[70::max(1, (len(ranked_pairs) - 70) // 100)][:100]
    best = None

    def predict(transform, point):
        tx, ty, sx, sy = transform
        return tx + sx * point[0], ty + sy * point[1]

    def match(transform):
        found = {}
        for point in world:
            x, y = predict(transform, point)
            col, row = int(x // tolerance), int(y // tolerance)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for index, px, py in grid.get((col + dx, row + dy), ()):
                        error = (px - x) ** 2 + (py - y) ** 2
                        if error < tolerance ** 2 and (index not in found or error < found[index][0]):
                            found[index] = error, point
        used = set()
        distinct = {}
        for index, (error, point) in sorted(found.items(), key=lambda item: item[1][0]):
            if point not in used:
                used.add(point)
                distinct[index] = error, point
        return distinct

    tried = set()
    for (ax, ay), (bx, by) in world_pairs:
        if ax == bx or ay == by:
            continue
        for (px, py), (qx, qy) in screen_pairs:
            sx, sy = (qx - px) / (bx - ax), (qy - py) / (by - ay)
            if min(sx, sy) <= 0 or max(sx, sy) > 1.22 * min(sx, sy):
                continue
            transform = px - sx * ax, py - sy * ay, sx, sy
            tx, ty, _, _ = transform
            key = round(tx / 3), round(ty / 3), round(sx, 3), round(sy, 3)
            if key in tried:
                continue
            tried.add(key)
            matches = match(transform)
            score = len(matches), -sum(error for error, _ in matches.values())
            if best is None or score > best[0]:
                best = score, transform, matches
    if best is None or best[0][0] < max(5, (min(len(world), len(pins)) + 1) // 2):
        return None

    _, transform, matches = best
    fitted = []
    for axis in (0, 1):
        coordinates = [(point[axis], pins[index][axis]) for index, (_, point) in matches.items()]
        mean_world = sum(a for a, _ in coordinates) / len(coordinates)
        mean_screen = sum(b for _, b in coordinates) / len(coordinates)
        variance = sum((a - mean_world) ** 2 for a, _ in coordinates)
        slope = (sum((a - mean_world) * (b - mean_screen) for a, b in coordinates) / variance
                 if variance else transform[axis + 2])
        fitted.append((mean_screen - slope * mean_world, slope))
    (tx, sx), (ty, sy) = fitted
    if min(sx, sy) <= 0 or max(sx, sy) > 1.22 * min(sx, sy):
        return None
    refined = tx, ty, sx, sy
    count = len(match(refined))
    if count < best[0][0]:
        tx, ty, sx, sy = transform
        count = best[0][0]
    return (tx, ty), (sx, sy), count


def fit_visible_group(recent, targets, pins):
    """Match newest-first clues first, including captures with no logged pin limit."""
    if len(pins) < 2:
        return None
    if len(recent) > 2 * len(pins) and len(pins) >= 5:
        # Hidden and overlapping markers can make the visible count too low.
        window = recent[:len(pins) + max(5, len(pins) // 2)]
        result = fit_pins(window, pins)
        if result and result[2] >= max(5, len(pins) * 0.75):
            return result
    result = fit_pins(recent, pins)
    if result or len(recent) == len(targets):
        return result
    return fit_pins(targets, pins)
