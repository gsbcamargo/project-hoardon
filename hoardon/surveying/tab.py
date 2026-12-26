"""GTK survey controls, map and inventory display."""
from datetime import datetime
from math import dist

from .batch import SurveyAdditions, SurveyBatch
from .inventory import INVENTORY_COLUMNS, SurveyBag
from .motherlode import solve_motherlodes
from .run import SurveyRun


def capture_count_text(captured, expected):
    if not expected:
        return f"{captured} unique surveys captured"
    missing = expected - captured
    if missing > 0:
        return f"Only {captured} of {expected} surveys captured · {missing} missing"
    if missing < 0:
        return f"{captured} surveys captured · {-missing} more than entered"
    return f"All {expected} surveys captured"


def direction_between(origin, point):
    x, y = point[0] - origin[0], point[1] - origin[1]
    parts = []
    if x:
        parts.append(f"{abs(x):,.0f} m {'E' if x > 0 else 'W'}")
    if y:
        parts.append(f"{abs(y):,.0f} m {'N' if y > 0 else 'S'}")
    return " · ".join(parts) or "At this point"


def survey_tab(Gtk, logs_for_window, player):
    from .overlay import create_overlay, map_bag, paint_route

    panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
    controls = Gtk.Box(spacing=6)
    panel.pack_start(controls, False, False, 0)
    capture_button = Gtk.Button(label="Start capture")
    latest_button = Gtk.Button(label="Load latest batch")
    reached_button = Gtk.Button(label="Mark stop reached", sensitive=False)
    defer_button = Gtk.Button(label="Defer stop", sensitive=False)
    defer_button.set_tooltip_text("Move selected surveys to the end without removing them from inventory.")
    overlay_button = Gtk.Button(label="Show map overlay", sensitive=False)
    overlay_button.set_tooltip_text("Automatically match the visible pins. Map the bag to highlight the next survey.")
    for widget in (capture_button, latest_button, reached_button, defer_button, overlay_button):
        controls.pack_start(widget, False, False, 0)
    counts = Gtk.Box(spacing=6)
    panel.pack_start(counts, False, False, 0)
    counts.pack_start(Gtk.Label(label="Batch size"), False, False, 0)
    expected = Gtk.SpinButton.new_with_range(0, 9999, 1)
    expected.set_tooltip_text("Original count before pickups. Leave at 0 to estimate from the log.")
    counts.pack_start(expected, False, False, 0)
    bag_button = Gtk.Button(label="Map bag", sensitive=False)
    bag_button.set_tooltip_text("Map survey rows before opening them, or map remaining surveys after loading a batch.")
    counts.pack_start(bag_button, False, False, 0)
    count_label = Gtk.Label(xalign=0)
    count_label.set_line_wrap(True)
    counts.pack_start(count_label, True, True, 0)
    mother_button = Gtk.Button(label="Scan motherlodes", sensitive=False)
    counts.pack_start(mother_button, False, False, 0)
    arrow_button = Gtk.Button(label="Find player arrow", sensitive=False)
    counts.pack_start(arrow_button, False, False, 0)
    additions = SurveyAdditions(player)
    visit_label = Gtk.Label(xalign=0, no_show_all=True)
    panel.pack_start(visit_label, False, False, 0)
    status = Gtk.Label(label="Stand still while opening surveys to capture a shared starting point.", xalign=0)
    status.set_line_wrap(True)
    panel.pack_start(status, False, False, 0)

    body = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, wide_handle=True)
    panel.pack_start(body, True, True, 0)
    canvas = Gtk.DrawingArea()
    canvas.set_size_request(300, 235)
    body.pack1(canvas, True, False)
    model = Gtk.ListStore(int, str, str)
    table = Gtk.TreeView(model=model)
    table.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
    for index, heading in enumerate(("Stop", "Survey · inventory order", "From previous stop")):
        table.append_column(Gtk.TreeViewColumn(heading, Gtk.CellRendererText(), text=index))
    scroll = Gtk.ScrolledWindow()
    scroll.set_size_request(290, -1)
    scroll.add(table)
    body.pack2(scroll, True, False)

    run = SurveyRun()
    capturing = False
    # Keep the previous ordering until the corresponding GTK rows are replaced.
    route = run.route
    overlay = None
    live_position = None
    reacquire = None
    mother_rounds = []
    scan = None
    close_reading = None
    bag_timer = None
    estimated_size = 0

    def stop_bag_tracking(*_):
        nonlocal bag_timer
        if bag_timer is not None:
            from gi.repository import GLib
            GLib.source_remove(bag_timer)
            bag_timer = None

    def configure_bag(first, tenth, last):
        nonlocal bag_timer
        from gi.repository import Gdk, GLib
        try:
            grid = SurveyBag(first, tenth, last)
            run.map_bag(grid, capturing)
        except ValueError as error:
            status.set_text(str(error))
            return
        stop_bag_tracking()
        expected.set_value(grid.total + len(run.completed))
        root = panel.get_screen().get_root_window()
        pointer = panel.get_display().get_default_seat().get_pointer()
        buttons = Gdk.ModifierType.BUTTON1_MASK | Gdk.ModifierType.BUTTON3_MASK
        pressed = True

        def sample():
            nonlocal pressed
            _, x, y, state = root.get_device_position(pointer)
            down = bool(state & buttons)
            if down and not pressed:
                grid.click(datetime.now(), x, y)
            pressed = down
            return True

        bag_timer = GLib.timeout_add(16, sample)
        status.set_text("Keep the survey grid in place. The tracker uses bag clicks to match pickups.")
        show_capture_count()

    def map_inventory(_):
        try:
            map_bag(Gtk, panel.get_toplevel(), configure_bag)
        except RuntimeError as error:
            status.set_text(str(error))

    def inventory_summary():
        if run.batch is None or run.mother_stops is not None:
            return ""
        captured = len(run.batch.surveys)
        total = expected.get_value_as_int() or estimated_size
        missing = max(0, total - captured)
        prefix = "" if expected.get_value_as_int() else "~"
        remaining = len(route) + missing
        if total < captured:
            return f"{len(route)} mapped · check batch size" if total else f"{len(route)} mapped · bag total unknown"
        if not total:
            return "Waiting for survey reveals"
        return f"{prefix}{remaining} in bag · {missing} unopened"

    def show_capture_count(*_):
        captured = len(run.mother_stops) if run.mother_stops is not None else len(run.batch.surveys) if run.batch else 0
        total = expected.get_value_as_int() or (estimated_size if run.mother_stops is None else 0)
        can_map = not captured if capturing else bool(route)
        bag_button.set_sensitive(bool(run.batch and run.batch.watching and run.mother_stops is None and can_map))
        if run.batch is None and not total:
            count_label.set_text("")
            return
        message = inventory_summary() or capture_count_text(captured, total)
        if capturing and total:
            message = f"{captured} opened · {message}"
        details = []
        if run.bag and run.mother_stops is None:
            mapped = run.slots()
            if mapped is None:
                message += " · slot tracking incomplete"
            else:
                unopened = sorted(set(range(1, total - len(run.completed) + 1)) - set(mapped.values()))
                for number in unopened:
                    row, col = divmod(number - 1, INVENTORY_COLUMNS)
                    details.append(f"R{row + 1} C{col + 1}")
                if details:
                    message += " · " + ", ".join(details[:3]) + ("…" if len(details) > 3 else "")
        count_label.set_tooltip_text(", ".join(details) or None)
        count_label.set_text(message)
        if overlay is not None:
            overlay.queue_draw()

    def overlay_inventory():
        message = inventory_summary()
        locations = count_label.get_tooltip_text() if message else None
        if locations:
            return f"{message} · {locations.split(',')[0]}"
        return message

    def route_points():
        return [run.origin, *(stop.point for stop in route)]

    def pickup_message():
        if run.pending:
            return "Checking survey pickup…"
        return ""

    def bag_target():
        if route and run.slots():
            return run.bag.target(route[0], run.completed)
        return None

    def overlay_hidden():
        nonlocal overlay, live_position, reacquire
        overlay = None
        live_position = None
        reacquire = None
        arrow_button.set_sensitive(False)
        mother_button.set_sensitive(scan is not None)
        overlay_button.set_label("Show map overlay")
        overlay_button.set_sensitive(not capturing and any(stop.point != (0, 0) for stop in route))

    def toggle_overlay(_):
        nonlocal overlay, live_position, reacquire
        if overlay is not None:
            overlay.destroy()
            return
        selected_model, rows = table.get_selection().get_selected_rows()
        selected = [route[selected_model[row][0] - 1] for row in rows]
        alignment_surveys = list(run.batch.surveys.values()) if run.mother_stops is not None else route
        pins = run.batch.alignment_pins(alignment_surveys)
        if len(selected) > 2 or any(stop not in pins for stop in selected):
            selected = []
        anchor = selected[0] if selected else None
        second = selected[1] if len(selected) == 2 else None
        if second is not None and anchor.point == second.point:
            second = None
        try:
            overlay, live_position, reacquire = create_overlay(
                Gtk, panel.get_toplevel(), anchor, second, pins, alignment_surveys,
                route_points, run.entries, status, overlay_hidden,
                pickup_message=pickup_message, inventory_summary=overlay_inventory, bag_target=bag_target
            )
        except RuntimeError as error:
            status.set_text(str(error))
            return
        overlay_button.set_label("Hide map overlay")
        arrow_button.set_sensitive(True)
        mother_button.set_sensitive(run.mother_stops is None)

    def render_route():
        nonlocal route
        selection = table.get_selection()
        _, rows = selection.get_selected_rows()
        selected = {route[model[row][0] - 1] for row in rows}
        route = run.route
        if not route and not capturing:
            stop_bag_tracking()
        visible = set(run.batch.alignment_pins(route))
        model.clear()
        previous = run.origin
        total = 0
        for index, (survey, row, column) in enumerate(run.entries(), 1):
            label = f"Row {row}, col {column} · {survey.name} (opened #{survey.number})"
            if survey in run.deferred:
                label += " · deferred"
            if survey in visible:
                label += " · recent pin"
            row = model.append((index, label, direction_between(previous, survey.point)))
            if survey in selected:
                selection.select_iter(row)
            total += dist(previous, survey.point)
            previous = survey.point
        origin_label = " · ".join(part for part in (run.batch.zone, f"{len(route)} remaining",
                                                      f"~{total:,.0f} m straight-line") if part)
        status.set_text(origin_label)
        show_capture_count()
        reached_button.set_sensitive(bool(route) and not capturing)
        defer_button.set_sensitive(any(stop not in run.deferred for stop in route) and not capturing)
        overlay_button.set_sensitive(overlay is not None or
                                     (not capturing and any(stop.point != (0, 0) for stop in route)))
        if overlay is not None:
            overlay.queue_draw()
        canvas.queue_draw()

    def draw(widget, cr):
        width, height = widget.get_allocated_width(), widget.get_allocated_height()
        cr.set_source_rgb(0.10, 0.14, 0.17)
        cr.paint()
        points = route_points()
        xs, ys = zip(*points)
        scale = min(max(1, width - 62) / max(1, max(xs) - min(xs)),
                    max(1, height - 70) / max(1, max(ys) - min(ys)))
        mid_x, mid_y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        pixels = [(width / 2 + (x - mid_x) * scale, height / 2 - (y - mid_y) * scale) for x, y in points]
        paint_route(cr, pixels)
        cr.set_source_rgb(0.47, 0.76, 0.88)
        cr.set_font_size(12)
        cr.move_to(10, 19)
        cr.show_text("↑ N")
        return False

    def remember_clue(at, name, offset):
        corrected = run.remember_clue(at, name, offset, live_position(at) if live_position else None)
        if route is not run.route:
            render_route()
        if corrected:
            status.set_text(f"Inventory corrected from reopened surveys · {len(route)} remaining")

    def collected(at, name):
        run.collected(at, name)
        resolve_collections()

    def resolve_collections():
        if not run.pending:
            return
        estimated = run.resolve(live_position)
        if route is not run.route:
            render_route()
        if estimated:
            labels = ", ".join(f"{stop.name} (opened #{stop.number})" for stop in estimated)
            status.set_text(f"Estimated pickup match: {labels} · {len(route)} remaining")
        if overlay is not None:
            overlay.queue_draw()

    def distance_reading(at, distance):
        nonlocal close_reading
        if scan is not None:
            scan[1].append(distance)
            status.set_text(f"Position {len(mother_rounds) + 1} · {len(scan[1])} readings. Stay still while scanning.")
        elif run.mother_stops is not None:
            close_reading = at if distance <= 100 else None

    def mother_reward(at):
        nonlocal close_reading
        if run.mother_stops is None or close_reading is None or not 0 <= (at - close_reading).total_seconds() <= 45:
            return
        position = live_position(at) if live_position else None
        if position is None or not route:
            return
        stop = min(route, key=lambda entry: dist(entry.point, position))
        if dist(stop.point, position) <= 105:
            close_reading = None
            run.complete(stop, position)
            render_route()

    def scan_motherlodes(_):
        nonlocal scan, close_reading
        if run.batch is None or not run.batch.watching:
            return
        tick()
        if not run.batch.watching:
            return
        if scan is None:
            position = live_position() if live_position else None
            if position is None:
                if reacquire and reacquire():
                    status.set_text("Click your player arrow, then click Scan motherlodes again.")
                else:
                    status.set_text("Align the game map and enable live player tracking before scanning.")
                return
            if mother_rounds and any(dist(position, point) < 100 for point, _ in mother_rounds):
                status.set_text("Move at least 100 m from each previous scan position.")
                return
            scan = position, []
            mother_button.set_label("Finish position scan")
            status.set_text(f"Position {len(mother_rounds) + 1}: stay still and open each motherlode map once, in inventory order.")
            return
        position, readings = scan
        scan = None
        mother_button.set_label("Scan next position")
        current = live_position() if live_position else None
        if current is not None and dist(position, current) > 35:
            status.set_text("You moved during the scan. Repeat this position while standing still.")
            return
        if not readings or (mother_rounds and len(readings) != len(mother_rounds[0][1])):
            status.set_text("Scan the same maps once each, in the same order, then finish the scan.")
            return
        mother_rounds.append((position, readings))
        if len(mother_rounds) < 3:
            status.set_text("Move to another position and scan the same maps in the same order. Make a wide triangle.")
            return
        try:
            points = solve_motherlodes(mother_rounds)
        except ValueError as error:
            mother_rounds.pop()
            status.set_text(str(error))
            return
        run.start_motherlodes(points, position)
        stop_bag_tracking()
        close_reading = None
        mother_button.set_label("Motherlode route ready")
        mother_button.set_sensitive(False)
        render_route()

    def capture_state():
        # A fresh pass can change the rows without changing the survey count.
        mapped = len(run.bag.opened) if run.bag else 0
        return tuple(run.batch.inventory.order), mapped, estimated_size

    def tick(logs=None):
        nonlocal capturing, estimated_size
        if logs is not None:
            try:
                if logs:
                    additions.refresh(logs[0])
                summary = additions.summary() if logs else ""
            except OSError:
                summary = ""
            visit_label.set_text(summary)
            visit_label.set_visible(bool(summary) and (run.batch is None or not run.batch.watching))
        if run.batch is None or not run.batch.watching:
            return
        try:
            if not capturing:
                run.batch.watching = run.batch.read(
                    on_collection=collected, on_distance=distance_reading,
                    on_reward=mother_reward, on_clue=remember_clue
                )
                resolve_collections()
                if not run.batch.watching:
                    stop_bag_tracking()
                    bag_button.set_sensitive(False)
                    status.set_text("Survey log changed area or character. Start a fresh capture to resume.")
                    if overlay is not None:
                        overlay.destroy()
                return
            before = capture_state()
            same_area = run.batch.read(on_reveal=run.bag.reveal if run.bag else None)
            if same_area:
                estimated_size = additions.remaining
            if same_area and before == capture_state():
                return
            if not same_area:
                run.batch.watching = False
                capturing = False
                stop_bag_tracking()
                capture_button.set_label("Start capture")
                latest_button.set_sensitive(True)
            run.plan()
            render_route()
        except (OSError, ValueError) as error:
            run.batch.watching = False
            capturing = False
            stop_bag_tracking()
            bag_button.set_sensitive(False)
            capture_button.set_label("Start capture")
            latest_button.set_sensitive(True)
            reached_button.set_sensitive(bool(route))
            status.set_text(str(error))

    def load(capture_new):
        nonlocal run, capturing, scan, close_reading, estimated_size
        try:
            logs = logs_for_window()
            if not logs:
                raise ValueError("No Project Gorgon chat log found.")
            candidate = SurveyBatch(logs[0], player, capture_new)
            additions.refresh(logs[0])
            if not capture_new:
                candidate.read(recover_latest=True)
                if not candidate.surveys:
                    raise ValueError("No recent survey batch found in the latest area.")
        except (OSError, ValueError) as error:
            status.set_text(str(error))
            return
        stop_bag_tracking()
        if run.bag:
            expected.set_value(0)
        estimated_size = additions.remaining + len(candidate.recovered) if additions.has_additions else 0
        if candidate.previous_visit:
            estimated_size = len(candidate.surveys)
        visit_label.set_visible(False)
        run = SurveyRun(candidate)
        capturing = capture_new
        scan = close_reading = None
        mother_rounds.clear()
        mother_button.set_label("Scan motherlodes")
        mother_button.set_sensitive(False)
        if overlay is not None:
            overlay.destroy()
        render_route()
        if candidate.previous_visit:
            status.set_text(f"{candidate.zone} · {len(route)} left from the previous visit. "
                            "Stand still and reopen two remaining surveys to update your position.")
        elif run.completed:
            status.set_text(f"Recovered {len(route)} remaining · {len(run.completed)} pickups inferred from log")
        capture_button.set_label("Finish capture" if capturing else "Start capture")
        latest_button.set_sensitive(not capturing)
        if capturing:
            status.set_text("Stay in one spot and open your surveys. Finish capture before moving.")

    def capture(_):
        nonlocal capturing
        if not capturing:
            load(True)
            return
        tick()
        capturing = False
        if run.bag:
            run.bag.clicks.clear()
        if not route:
            stop_bag_tracking()
        capture_button.set_label("Start capture")
        latest_button.set_sensitive(True)
        run.plan()
        render_route()

    def reached(_):
        if not route:
            return
        selected_model, rows = table.get_selection().get_selected_rows()
        stop = route[selected_model[rows[0]][0] - 1] if len(rows) == 1 else None
        previous = route[0]
        tick()
        if stop is None and (rows or run.pending):
            status.set_text("Select one survey row to confirm which stop you reached.")
            return
        if stop is None:
            stop = previous
        if stop in route:
            run.confirm(stop)
            render_route()

    def defer(_):
        if not route:
            return
        selected_model, rows = table.get_selection().get_selected_rows()
        stops = [route[selected_model[row][0] - 1] for row in rows] if rows else route[:1]
        tick()
        run.defer(stops, live_position() if live_position else None)
        render_route()

    capture_button.connect("clicked", capture)
    bag_button.connect("clicked", map_inventory)
    panel.connect("destroy", stop_bag_tracking)
    latest_button.connect("clicked", lambda _: load(False))
    reached_button.connect("clicked", reached)
    defer_button.connect("clicked", defer)
    overlay_button.connect("clicked", toggle_overlay)
    expected.connect("value-changed", show_capture_count)
    arrow_button.connect("clicked", lambda _: reacquire() if reacquire else None)
    mother_button.connect("clicked", scan_motherlodes)
    canvas.connect("draw", draw)
    return panel, tick
