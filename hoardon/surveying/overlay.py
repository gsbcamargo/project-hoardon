"""A transparent, click-through GTK window for aligning a survey route."""
import os
import sys
from collections import deque
from datetime import datetime
from math import dist

from hoardon.capture.linux import game_region, game_window, wayland_session

WINDOWS = sys.platform == "win32"


def pickup_samples(history, at):
    """Prefer arrow frames in the logged second, closest to its middle first."""
    frames = [((when - at).total_seconds(), point) for when, point in history]
    current = [(delta, point) for delta, point in frames if 0 <= delta < 1]
    if not current:
        # Allow one missed frame on either side. An older approach or a later
        # departure can cross a different pin in a crowded group.
        current = [(delta, point) for delta, point in frames if -0.25 <= delta <= 1.25]
    current.sort(key=lambda frame: abs(frame[0] - 0.5))
    return tuple(point for _, point in current)


def pass_clicks(window, enabled):
    if WINDOWS:
        from hoardon.capture.windows import pass_clicks as set_transparent
        set_transparent(window, enabled)
    else:
        import cairo
        window.input_shape_combine_region(cairo.Region() if enabled else None)


def find_arrow(pixbuf, center, expected_size=None):
    """Find the cream-colored map arrow near its last known location."""
    width, height = pixbuf.get_width(), pixbuf.get_height()
    stride, channels = pixbuf.get_rowstride(), pixbuf.get_n_channels()
    pixels = pixbuf.get_pixels()
    candidates = set()
    for y in range(height):
        for x in range(width):
            offset = y * stride + x * channels
            r, g, b = pixels[offset:offset + 3]
            if r >= 185 and g >= 175 and b >= 140 and 5 <= r - g <= 30 and 12 <= g - b <= 55:
                candidates.add((x, y))
    matches = []
    while candidates:
        component = [candidates.pop()]
        for x, y in component:
            for neighbor in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if neighbor in candidates:
                    candidates.remove(neighbor)
                    component.append(neighbor)
        size = len(component)
        if size < 14 or size > 135 or (expected_size and not 0.55 <= size / expected_size <= 1.65):
            continue
        xs, ys = zip(*component)
        w, h = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        if not (4 <= w <= 18 and 4 <= h <= 18 and 0.2 <= size / (w * h) <= 0.82):
            continue
        point = sum(xs) / size, sum(ys) / size
        error = dist(center, point)
        if expected_size:
            error += abs(size - expected_size) / 4
        matches.append((error, point, size))
    return min(matches)[1:] if matches else None

def map_projection(start, pin, offset):
    """Fit the map axes from the survey origin and one known pin."""
    x, y = offset[0], -offset[1]
    if not (x or y):
        return None
    dx, dy = pin[0] - start[0], pin[1] - start[1]
    scale = (dx * x + dy * y) / (x * x + y * y)
    if scale <= 0 or dx * dx + dy * dy < 400:
        return None
    # A nearly level pin is too sensitive to click error on its short axis.
    minimum = max(abs(x), abs(y)) * 0.2
    scales = tuple(delta / units if abs(units) >= minimum else scale
                   for delta, units in ((dx, x), (dy, y)))
    if min(scales) <= 0 or max(scales) > 1.5 * min(scales):
        return None
    return scales


def route_markers(pixels, bounds, *, map_overlay, show_start):
    """Keep true pin centers and place crowded numbers in free space nearby."""
    left, top, right, bottom = bounds
    occupied = []
    markers = {}
    directions = ((1, -0.7), (-1, -0.7), (1, 0.7), (-1, 0.7),
                  (0, -1), (0, 1), (1, 0), (-1, 0))
    first = 0 if show_start else 1
    for index in range(first, len(pixels)):
        x, y = pixels[index]
        spacing = min((dist((x, y), pixels[i]) for i in range(first, len(pixels))
                       if i != index), default=100)
        radius = min(8 if map_overlay else 10, max(2, spacing / 2 - 1))
        label = str(index) if index else "S"
        half = 4 * len(label) + 2
        if not map_overlay and radius == 10:
            markers[index] = (radius, label, x, y)
            continue
        for distance in range(16, 101, 7):
            for dx, dy in directions:
                cx, cy = x + dx * distance, y + dy * distance
                if not (left + half <= cx <= right - half and top + 9 <= cy <= bottom - 9):
                    continue
                if any(abs(cx - px) < half + 9 and abs(cy - py) < 16 for px, py in pixels):
                    continue
                if any(abs(cx - lx) < half + w and abs(cy - ly) < 16 for lx, ly, w in occupied):
                    continue
                occupied.append((cx, cy, half))
                markers[index] = (radius, label, cx, cy)
                break
            if index in markers:
                break
        else:
            markers[index] = (radius, label, x + 16, y - 12)
    return markers


def paint_route(cr, pixels, opacity=1.0, *, map_overlay=False, show_start=True):
    markers = route_markers(pixels, cr.clip_extents(), map_overlay=map_overlay, show_start=show_start)
    cr.set_source_rgba(0.47, 0.82, 0.98, opacity)
    cr.set_line_width(2.5)
    for i, ((x, y), (nx, ny)) in enumerate(zip(pixels, pixels[1:])):
        length = dist((x, y), (nx, ny))
        start_gap = markers[i][0] if i in markers else 9
        end_gap = markers[i + 1][0]
        if length > start_gap + end_gap:
            dx, dy = (nx - x) / length, (ny - y) / length
            cr.move_to(x + dx * start_gap, y + dy * start_gap)
            cr.line_to(nx - dx * end_gap, ny - dy * end_gap)
    cr.stroke()
    cr.set_font_size(12)
    for index, (radius, label, cx, cy) in markers.items():
        x, y = pixels[index]
        color = (0.98, 0.81, 0.38)
        if index == 0:
            color = (0.44, 0.86, 0.67)
        elif index == 1:
            color = (0.35, 1, 0.65)
        cr.set_source_rgba(*color, 0.95 if index == 1 else opacity)
        cr.set_line_width(2 if index == 1 else 1.5)
        cr.arc(x, y, radius, 0, 6.28319)
        offset = dist((x, y), (cx, cy))
        if offset:
            cr.stroke()
            cr.set_line_width(1)
            cr.move_to(x + (cx - x) * radius / offset, y + (cy - y) * radius / offset)
            cr.line_to(cx, cy)
            cr.stroke()
        else:
            cr.fill()
        extents = cr.text_extents(label)
        cr.move_to(cx - extents.width / 2 - extents.x_bearing,
                   cy - extents.height / 2 - extents.y_bearing)
        cr.set_source_rgb(0.10, 0.14, 0.17)
        if offset:
            cr.text_path(label)
            cr.set_line_width(2.2)
            cr.stroke_preserve()
            cr.set_source_rgba(*color, 0.95)
            cr.fill()
        else:
            cr.show_text(label)


def overlay_window(Gtk, parent, title, on_hide):
    from gi.repository import Gdk
    if WINDOWS:
        try:
            from hoardon.capture import windows
        except ImportError as error:
            raise RuntimeError("Windows screen capture needs Pillow. Run Setup Windows.cmd.") from error
    elif "Wayland" in type(parent.get_display()).__name__:
        raise RuntimeError("Map overlays need X11. Restart Hoardon with XWayland available or sign in to Xorg.")
    screen = parent.get_screen()
    visual = screen.get_rgba_visual()
    if visual is None or (not WINDOWS and not screen.is_composited()):
        raise RuntimeError("A composited desktop is needed for a transparent overlay.")
    if WINDOWS:
        title = f"{title} ({os.getpid()})"

    window = Gtk.Window(title=title, decorated=False, app_paintable=True,
                        skip_taskbar_hint=True, skip_pager_hint=True)
    window.set_visual(visual)
    window.set_keep_above(True)
    window.set_accept_focus(False)
    window.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
    display = parent.get_display()
    bounds = display.get_monitor_at_window(parent.get_window()).get_geometry()
    window.move(bounds.x, bounds.y)
    window.set_default_size(bounds.width, bounds.height)
    parent_handler = parent.connect("destroy", lambda _: window.destroy())

    def destroyed(_):
        parent.disconnect(parent_handler)
        on_hide()

    window.connect("destroy", destroyed)
    return window


def map_bag(Gtk, parent, configure):
    import cairo

    prompts = ("Click the center of the first survey in column 1.",
               "Click the center of column 10 on the same row.",
               "Click the center of the last survey in your bag.")
    points = []
    window = overlay_window(Gtk, parent, "Survey inventory", lambda: None)

    def draw(_, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        # Win32 passes clicks through fully transparent pixels during setup.
        cr.set_source_rgba(0, 0, 0, 0.01 if WINDOWS else 0)
        cr.paint()
        cr.set_source_rgba(0.06, 0.10, 0.14, 0.85)
        cr.rectangle(15, 18, 590, 40)
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.set_font_size(15)
        cr.move_to(28, 43)
        cr.show_text(prompts[len(points)] + "  Right-click to cancel.")

    def click(_, event):
        if event.button == 3:
            window.destroy()
        elif event.button == 1:
            points.append((event.x_root, event.y_root))
            if len(points) == len(prompts):
                window.destroy()
                configure(*points)
            else:
                window.queue_draw()
        return True

    window.connect("draw", draw)
    window.connect("button-press-event", click)
    window.show_all()


def create_overlay(Gtk, parent, anchor, second_anchor, recent_surveys, surveys, route_points, route_entries,
                   status, on_hide, *, pickup_message=lambda: "", inventory_summary=None, bag_target=None):
    import cairo
    from gi.repository import Gdk, GdkPixbuf, GLib
    from .alignment import fit_visible_group, mining_pin_centers, pin_centers

    # XWayland's root pixmap may be entirely black even with a visible game.
    game = None
    if wayland_session() and "X11" in type(parent.get_display()).__name__:
        game = game_window(parent.get_display())
    window = overlay_window(Gtk, parent, "Survey route overlay", on_hide)
    screen = parent.get_screen()

    start = None
    first_click = None
    single_pin = None
    scales = None
    top_left = None
    viewport = None
    player_pixel = None
    arrow_size = None
    tracking = False
    missed_frames = 0
    aligned = False
    timer = None
    retry_timer = None
    position_samples = deque(maxlen=80)
    prompt = "At zoom 0.25, click the top-left corner of the map pane."
    def destroyed(_):
        if timer is not None:
            GLib.source_remove(timer)
        if retry_timer is not None:
            GLib.source_remove(retry_timer)

    def capture_map(left, top, width, height):
        if WINDOWS:
            from hoardon.capture.windows import capture_map as capture
            try:
                return capture(window, left, top, width, height)
            except (OSError, RuntimeError) as error:
                status.set_text(str(error))
                return None
        wx, wy = window.get_position()
        region = wx + left, wy + top, width, height
        if game is not None:
            region = game_region(game, *region)
            return Gdk.pixbuf_get_from_window(game, *region) if region else None
        return Gdk.pixbuf_get_from_window(screen.get_root_window(), *region)

    def fit_visible_pins():
        nonlocal single_pin
        left, top, width, height = map(int, viewport)
        pixbuf = capture_map(left, top, width, height)
        if pixbuf is None:
            return None, 0
        if pixbuf.get_width() != width or pixbuf.get_height() != height:
            pixbuf = pixbuf.scale_simple(width, height, GdkPixbuf.InterpType.BILINEAR)
        targets = [survey.point for survey in surveys]
        recent_targets = [survey.point for survey in recent_surveys]
        mining = any(survey.name.casefold().endswith(("slab", "rock", "ore"))
                     for survey in surveys)
        detected = 0
        for dimmed in (False, True):
            pins = pin_centers(pixbuf, dimmed=dimmed)
            if mining:
                pins.extend(mining_pin_centers(pixbuf, dimmed=dimmed))
            detected = max(detected, len(pins))
            if len(targets) == len(pins) == 1 and targets[0] != (0, 0):
                single_pin = (left + pins[0][0], top + pins[0][1])
                return None, 1
            result = fit_visible_group(recent_targets, targets, pins)
            if result:
                (x, y), fitted_scales, count = result
                return ((left + x, top + y), fitted_scales, count), detected
        return None, detected

    def auto_align(attempt=1):
        nonlocal start, scales, prompt, retry_timer, viewport, top_left
        retry_timer = None
        result, detected = fit_visible_pins()
        if result:
            start, scales, count = result
            prompt = f"Matched {count} pins. Click your player arrow for live distance, or right-click for static."
        elif single_pin:
            prompt = "Found the last pin. Click the spot where you opened the surveys."
        elif attempt < 3:
            prompt = f"Scanning the map again · {detected} pins visible"
            retry_timer = GLib.timeout_add(650, auto_align, attempt + 1)
        elif anchor is not None:
            prompt = ("Click the first of the two pins you selected." if second_anchor
                      else "Click the spot where you opened the surveys.")
        else:
            viewport = top_left = None
            prompt = f"Couldn't align {detected} pins. Show the whole map and click its top-left corner to retry."
        window.queue_draw()
        return False

    def locate_arrow(point, radius):
        vx, vy, width, height = viewport
        left, top = max(int(vx), int(point[0]) - radius), max(int(vy), int(point[1]) - radius)
        right = min(int(vx + width), int(point[0]) + radius + 1)
        bottom = min(int(vy + height), int(point[1]) + radius + 1)
        if right <= left or bottom <= top:
            return None
        pixbuf = capture_map(left, top, right - left, bottom - top)
        if pixbuf is None:
            return None
        width, height = right - left, bottom - top
        if (pixbuf.get_width(), pixbuf.get_height()) != (width, height):
            pixbuf = pixbuf.scale_simple(width, height, GdkPixbuf.InterpType.BILINEAR)
        result = find_arrow(pixbuf, (point[0] - left, point[1] - top), arrow_size)
        if result:
            (x, y), size = result
            return (left + x, top + y), size
        return None

    def follow_player():
        nonlocal player_pixel, tracking, missed_frames
        result = locate_arrow(player_pixel, min(56, 16 + missed_frames * 5))
        tracking = result is not None
        if result:
            missed_frames = 0
            player_pixel = result[0]
            position_samples.append((datetime.now(), player_position()))
        else:
            missed_frames += 1
        window.queue_draw()
        return True

    def finish_alignment():
        nonlocal aligned, timer
        try:
            pass_clicks(window, True)
        except (RuntimeError, OSError) as error:
            status.set_text(str(error))
            window.destroy()
            return
        aligned = True
        if player_pixel is not None:
            timer = GLib.timeout_add(250, follow_player)
            status.set_text("Live distance follows the player arrow. Keep the map at the same zoom and position.")
        else:
            status.set_text("Overlay aligned in static mode. Keep the map at the same zoom and position.")

    def player_position(at=None, *, all_samples=False):
        if at is not None:
            eligible = pickup_samples(position_samples, at)
            if all_samples:
                return eligible
            return eligible[0] if eligible else None
        if tracking and player_pixel is not None:
            return ((player_pixel[0] - start[0]) / scales[0],
                    (start[1] - player_pixel[1]) / scales[1])
        return None

    def reacquire():
        nonlocal aligned, tracking, timer, prompt
        if scales is None:
            return False
        if timer is not None:
            GLib.source_remove(timer)
            timer = None
        try:
            pass_clicks(window, False)
        except (RuntimeError, OSError) as error:
            status.set_text(str(error))
            window.destroy()
            return False
        aligned = tracking = False
        position_samples.clear()
        prompt = "Click your player arrow to resume live tracking."
        window.queue_draw()
        return True

    def outlined_text(cr, x, y, label, color=(1, 1, 1)):
        cr.move_to(x, y)
        cr.text_path(label)
        cr.set_source_rgba(0.05, 0.08, 0.11, 0.85)
        cr.set_line_width(2.2)
        cr.stroke_preserve()
        cr.set_source_rgb(*color)
        cr.fill()

    def paint_list(cr, entries, message):
        vx, vy, vw, _ = viewport
        width = min(245, vw - 20)
        x = vx + vw - width - 10
        y = vy + 10
        header = inventory_summary() if inventory_summary else ""
        lines = [message or header or (f"{len(entries)} surveys remaining" if entries else "Route complete")]
        if not message:
            lines.extend(f"{i}. Row {row}, col {column} · {stop.name}" for i, (stop, row, column)
                         in enumerate(entries[:5], 1))
        height = len(lines) * 20 + 10
        if player_pixel is not None and player_pixel[0] > vx + vw / 2:
            x = vx + 10
            y += 35
        y = hud_y(y, height)
        cr.set_source_rgba(0.06, 0.10, 0.14, 0.40)
        cr.rectangle(x, y, width, height)
        cr.fill()
        cr.set_font_size(12)
        for index, label in enumerate(lines):
            while label and cr.text_extents(label).x_advance > width - 20:
                label = label[:-1]
            color = (1, 0.82, 0.40) if message or index == 1 else (1, 1, 1)
            outlined_text(cr, x + 10, y + 18 + index * 20, label, color)

    def hud_y(top, height):
        _, vy, _, vh = viewport
        if player_pixel is not None and player_pixel[1] < vy + vh / 2:
            return vy + vh - height - (top - vy)
        return top

    def draw(_, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0.01 if WINDOWS and not aligned else 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        if not aligned:
            cr.set_font_size(15)
            outlined_text(cr, 30, 46, prompt)
            if viewport:
                cr.set_source_rgba(0.47, 0.82, 0.98, 0.9)
                cr.set_line_width(1.5)
                cr.rectangle(*viewport)
                cr.stroke()
            if first_click and scales is None:
                cr.set_source_rgb(0.44, 0.86, 0.67)
                cr.arc(*first_click, 7, 0, 6.28319)
                cr.fill()
        else:
            message = pickup_message()
            if bag_target and not message:
                target = bag_target()
                if target:
                    x, y, size = target
                    wx, wy = window.get_position()
                    cr.rectangle(x - wx - size / 2, y - wy - size / 2, size, size)
                    cr.set_source_rgba(0, 0, 0, 0.85)
                    cr.set_line_width(5)
                    cr.stroke_preserve()
                    cr.set_source_rgba(0.35, 1, 0.65, 0.98)
                    cr.set_line_width(3)
                    cr.stroke()
            cr.rectangle(*viewport)
            cr.clip()
            if message:
                paint_list(cr, (), message)
                return False
            points = [(start[0] + x * scales[0], start[1] - y * scales[1])
                      for x, y in route_points()]
            if player_pixel is not None and len(points) > 1:
                if tracking:
                    points[0] = player_pixel
                paint_route(cr, points, opacity=0.62, map_overlay=True, show_start=False)
                next_x, next_y = points[1]
                dx, dy = (next_x - player_pixel[0]) / scales[0], (next_y - player_pixel[1]) / scales[1]
                label = f"Next stop · ~{dist((0, 0), (dx, dy)):,.0f} m" if tracking else "Player arrow out of view"
                cr.set_font_size(14)
                x, y = viewport[0] + 10, hud_y(viewport[1] + 10, 27)
                cr.set_source_rgba(0.06, 0.10, 0.14, 0.38)
                cr.rectangle(x, y, cr.text_extents(label).x_advance + 20, 27)
                cr.fill()
                outlined_text(cr, x + 10, y + 18, label)
            else:
                paint_route(cr, points, opacity=0.62, map_overlay=True)
            paint_list(cr, route_entries(), "")
        return False

    def align(_, event):
        nonlocal start, first_click, scales, top_left, viewport, prompt, player_pixel, arrow_size, tracking
        if event.button == 3 and not aligned:
            if scales is None:
                window.destroy()
            else:
                finish_alignment()
                window.queue_draw()
            return True
        if event.button != 1 or aligned or retry_timer is not None:
            return False
        point = event.x, event.y
        if top_left is None:
            top_left = point
            prompt = "Click the bottom-right corner of the map pane, before the sidebar."
        elif viewport is None:
            width, height = point[0] - top_left[0], point[1] - top_left[1]
            if min(width, height) < 100:
                prompt = "Pick a bottom-right corner at least 100 pixels from both top-left edges."
            else:
                viewport = (*top_left, width, height)
                auto_align()
        elif not (viewport[0] <= point[0] <= viewport[0] + viewport[2]
                  and viewport[1] <= point[1] <= viewport[1] + viewport[3]):
            return True
        elif scales is None and single_pin:
            scales = map_projection(point, single_pin, surveys[0].point)
            if scales is None:
                prompt = "Click the survey opening spot farther from the pin, or right-click to cancel."
            else:
                start = point
                prompt = "Click your player arrow for live distance, or right-click for a static route."
        elif scales is None and first_click is None:
            first_click = point
            prompt = "Click the second selected pin." if second_anchor else "Click the selected pin."
        elif scales is None:
            reference = anchor.point if second_anchor else (0, 0)
            target = (second_anchor or anchor).point
            offset = target[0] - reference[0], target[1] - reference[1]
            scales = map_projection(first_click, point, offset)
            if scales is None:
                prompt = "Pick the matching pin. Right-click to cancel and select a farther pin."
            else:
                start = (first_click[0] - reference[0] * scales[0],
                         first_click[1] + reference[1] * scales[1])
                prompt = "Click your player arrow for live distance, or right-click for a static route."
        else:
            result = locate_arrow(point, 12)
            if result:
                player_pixel, arrow_size = result
                tracking = True
                position_samples.append((datetime.now(), player_position()))
                finish_alignment()
            else:
                prompt = "Player arrow not found. Click its cream-colored center, or right-click to skip."
        window.queue_draw()
        return True

    window.connect("draw", draw)
    window.connect("button-press-event", align)
    window.connect("destroy", destroyed)
    window.show_all()
    return window, player_position, reacquire
