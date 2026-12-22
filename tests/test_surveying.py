"""Survey routing, inventory and collection replay."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from hoardon.surveying.batch import SurveyBatch
from hoardon.surveying.inventory import SurveyBag, route_entries
from hoardon.surveying.motherlode import solve_motherlodes
from hoardon.surveying.pickups import PickupClue, pickup_match
from hoardon.surveying.routing import Survey, route_from
from hoardon.surveying.run import SurveyRun


class SurveyPickupTests(unittest.TestCase):
    def setUp(self):
        self.at = datetime(2026, 1, 1, 10)
        self.first = Survey(1, "Azurite", (120, 0))
        self.second = Survey(3, "Amethyst", (220, 80))
        self.next = Survey(4, "Azurite", (125, -175))
        self.remote = Survey(2, "Amethyst", (940, -760))
        self.stops = [self.first, self.remote, self.second, self.next]

    def test_log_to_route_with_out_of_order_bag_clicks(self):
        with TemporaryDirectory() as temp:
            log = Path(temp) / "Chat-26-01-01.log"
            log.touch()
            batch = SurveyBatch(log, "Maple", capture_new=True)
            run = SurveyRun(batch)
            bag = SurveyBag((10, 10), (370, 10), (90, 10))
            run.map_bag(bag, capturing=True)
            for i in range(3):
                bag.click(self.at + timedelta(seconds=i), 10 + 40 * i, 10)
            log.write_bytes(
                b"26-01-01 10:00:00\t[Status] The Azurite is 10m east.\n"
                b"26-01-01 10:00:01\t[Status] The Azurite is 20m east.\n"
                b"26-01-01 10:00:02\t[Status] The Rubywall Crystal is 90m east.\n"
            )
            batch.read(on_reveal=bag.reveal)
            run.plan()
            self.assertEqual([s.number for s in run.route], [1, 2, 3])
            bag.click(self.at + timedelta(seconds=4), 50, 10)
            with log.open("ab") as out:
                out.write(b"26-01-01 10:00:04\t[Status] Azurite collected!\n")
            batch.read(on_collection=run.collected)
            self.assertEqual(run.resolve(), [])
            self.assertEqual(run.origin, (20, 0))
            self.assertEqual([(s.number, col) for s, _, col in run.entries()], [(1, 1), (3, 2)])
            run.defer(run.route[:1])
            self.assertEqual([(s.number, col) for s, _, col in run.entries()], [(3, 2), (1, 1)])
            run.confirm(run.route[0])
            self.assertEqual(run.entries(), [(run.route[0], 1, 1)])

    def test_pending_pickup_waits_for_arrow_then_times_out(self):
        with TemporaryDirectory() as temp:
            log = Path(temp) / "Chat-26-01-01.log"
            log.touch()
            batch = SurveyBatch(log, "Maple")
            batch.surveys = {(s.name.casefold(), s.point): s for s in self.stops}
            run = SurveyRun(batch)
            def no_frames(at, *, all_samples):
                return ()
            with patch("hoardon.surveying.run.monotonic", side_effect=[0, 1, 3]):
                run.collected(self.at, "Amethyst")
                self.assertEqual(run.resolve(no_frames), [])
                self.assertFalse(run.completed)
                self.assertEqual(run.resolve(no_frames), [self.second])
            self.assertFalse(run.pending)
            self.assertEqual(run.completed, {self.second})

    def test_second_before_first_then_return_for_skipped_stop(self):
        route = route_from((0, 0), self.stops, nearest_first=True)
        self.assertEqual(route[:2], [self.first, self.second])
        at = self.at + timedelta(seconds=10)
        for signals in ({"clicked": self.remote}, {"samples": [self.remote.point]}, {}):
            taken, _ = pickup_match("Amethyst", route, (0, 0), self.at, at, **signals)
            self.assertEqual(taken, self.second)
        remaining = route_from(taken.point, set(route) - {taken}, nearest_first=True)
        self.assertEqual(remaining[0], self.first)
        self.assertEqual(route_entries(remaining)[0], (self.first, 1, 1))

        # The later duplicate looks reachable at pickup time, but its clue
        # would have been opened too far away six seconds after the last stop.
        clue = PickupClue(at + timedelta(seconds=6), (-50, -25), None, None)
        taken, _ = pickup_match("Azurite", remaining, self.second.point, at,
                                at + timedelta(seconds=9), clue=clue, samples=[self.next.point])
        self.assertEqual(taken, self.first)
        remaining = route_from(taken.point, set(remaining) - {taken}, nearest_first=True)
        self.assertEqual(route_entries(remaining), [(self.next, 1, 2), (self.remote, 1, 1)])

    def test_same_name_close_pins_and_genuine_detours(self):
        first = Survey(1, "Basic Metal Slab", (100, 0))
        second = Survey(2, first.name, (115, 0))
        at = self.at + timedelta(seconds=5)
        for signals in ({"clicked": second}, {"clue": PickupClue(at, (5, 0), second, None)},
                        {"samples": [(114, 0), (112, 0), (101, 0)]}):
            taken, _ = pickup_match(first.name, [first, second], (0, 0), self.at, at, **signals)
            self.assertEqual(taken, second)
        taken, _ = pickup_match("Amethyst", self.stops, (0, 0), self.at, at,
                                clicked=self.remote, samples=[self.remote.point])
        self.assertEqual(taken, self.remote)
        taken, _ = pickup_match("Amethyst", self.stops, (0, 0), self.at,
                                self.at + timedelta(minutes=1), samples=[self.remote.point])
        self.assertEqual(taken, self.remote)

    def test_arrow_frames_ignore_approach_and_departure(self):
        from hoardon.surveying.overlay import pickup_samples
        frames = [(self.at + timedelta(seconds=t), (x, 0))
                  for t, x in [(-1.2, 30), (-0.6, 45), (-0.1, 52), (0.4, 63), (1.2, 89)]]
        self.assertEqual(pickup_samples(frames, self.at), ((63, 0),))
        self.assertEqual(pickup_samples(frames[:2], self.at), ())

    def test_reopened_pair_refreshes_position_even_without_inventory_conflict(self):
        with TemporaryDirectory() as temp:
            log = Path(temp) / "Chat-26-01-01.log"
            log.touch()
            batch = SurveyBatch(log, "Maple")
            batch.surveys = {(s.name.casefold(), s.point): s for s in self.stops}
            completed = {self.second}
            self.assertIsNone(batch.revisit(self.at, "Azurite", (20, 0), completed))
            position = batch.revisit(self.at, "Amethyst", (840, -760), completed)
            self.assertEqual(position, (100, 0))
            self.assertEqual(completed, {self.second})


class SurveyReplayTests(unittest.TestCase):
    def test_skipped_mining_stop_across_inventory_rows(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "Chat-26-01-05.log"
            clues = ["The Basic Metal Slab is 10m east.", "The Good Metal Slab is 20m east."]
            clues.extend(f"The Basic Metal Slab is {n}m east." for n in range(100, 200, 10))
            clues.extend([clues[0], "You have more than your max of 5 survey markers; "
                                     "dropping least-recently-used"])
            path.write_text("".join(f"26-01-05 10:00:{i:02d}\t[Status] {clue}\n"
                                    for i, clue in enumerate(clues)), encoding="utf-8")
            batch = SurveyBatch(path, "Clover")
            batch.read()
            run = SurveyRun(batch)
            self.assertEqual(len(run.route), 12)
            self.assertEqual(len(batch.alignment_pins(run.route)), 5)
            self.assertEqual([s.number for s in run.route[:2]], [1, 2])
            with path.open("a", encoding="utf-8") as out:
                out.write("26-01-05 10:00:20\t[Status] Good Metal Slab collected!\n")
            batch.read(on_collection=run.collected)
            run.resolve()
            self.assertEqual([s.number for s in run.completed], [2])
            self.assertEqual(run.route[0].number, 1)
            slots = {s.number: (r, c) for s, r, c in run.entries()}
            self.assertEqual((slots[11], slots[12]), ((1, 10), (2, 1)))

    def test_motherlode_scans_keep_map_order(self):
        first = ((0, 0), [100, 100])
        second = ((120, 0), [100, 20])
        self.assertEqual(solve_motherlodes([first, second, ((0, 160), [100, 189])]),
                         [(60, 80), (100, 0)])
        with self.assertRaises(ValueError):
            solve_motherlodes([first, second, ((240, 0), [195, 140])])
        with self.assertRaises(ValueError):
            solve_motherlodes([first, second, ((0, 160), [100])])
