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
from tests.support import PlayerFiles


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


class BatchRecoveryTests(PlayerFiles):
    def recover(self, messages):
        with self.log.open("a", encoding="utf-8") as stream:
            for seconds, text in messages:
                at = datetime(2026, 1, 5, 10) + timedelta(seconds=seconds)
                prefix = "" if text.startswith("********") else "[Status] "
                stream.write(f"{at:%y-%m-%d %H:%M:%S}\t{prefix}{text}\n")
        batch = SurveyBatch(self.log, "Clover")
        batch.read(recover_latest=True)
        return batch

    def test_paused_batch_preserves_opening_order_and_recent_pins(self):
        messages = [(3, "******** Entering Area: Eltibule")]
        numbers = [*range(1, 34), 33, *range(34, 51)]
        for index, number in enumerate(numbers):
            at = 4 + index + 10 * (index >= 17) + 11 * (index >= 33)
            messages.append((at, f"The Basic Metal Slab is {number * number}m west and {number}m north."))
        messages.append((80, "You have more than your max of 37 survey markers; dropping least-recently-used"))
        batch = self.recover(messages)
        self.assertEqual([(s.number, s.point) for s in batch.surveys.values()],
                         [(n, (-n * n, n)) for n in range(1, 51)])
        self.assertEqual([s.number for s in batch.alignment_pins(batch.surveys.values())],
                         list(range(50, 13, -1)))
        self.assertEqual(batch.zone, "Eltibule")
        self.assertFalse(batch.recovered)
        self.assertEqual(batch.offset, self.log.stat().st_size)

    def test_complete_rescan_repairs_skipped_slot_in_live_and_recovered_bags(self):
        live = SurveyBatch(self.log, "Clover", capture_new=True)
        first = [*range(1, 14), *range(15, 37), 36, *range(37, 51)]
        numbers = [*first, *range(41, 51), *range(1, 51), 1, 38, 38]
        recovered = self.recover([
            (3 + i, f"The Expert-Quality Metal Slab is {n * n}m east and {n}m north.")
            for i, n in enumerate(numbers)
        ])
        live.read()
        for batch in (live, recovered):
            with self.subTest(live=batch is live):
                run = SurveyRun(batch)
                self.assertIsNone(run.slots())
                locations = {s.point[1]: (r, c) for s, r, c in run.entries()}
                self.assertEqual(locations, {i: ((i - 1) // 10 + 1, (i - 1) % 10 + 1)
                                             for i in range(1, 51)})
                grid = SurveyBag((10, 10), (370, 10), (370, 170))
                run.map_bag(grid, capturing=False)
                by_slot = {slot: stop for stop, slot in grid.opened.items()}
                self.assertEqual(by_slot[14].number, 50)
                self.assertEqual(by_slot[39].point[1], 39)
                run.complete(by_slot[39])
                run.complete(by_slot[2])
                self.assertEqual(run.slots()[by_slot[32]], 31)
                self.assertEqual(grid.target(by_slot[32], run.completed)[:2], (10, 130))

    def test_rescan_after_pause_can_restore_missed_first_slot(self):
        live = SurveyBatch(self.log, "Clover", capture_new=True)
        recovered = self.recover([
            (at, f"The Azurite is {10 * n * n}m east.")
            for at, n in zip([3, 4, 5, 16, 17, 18, 19], [2, 3, 4, 1, 2, 3, 4])
        ])
        live.read()
        for batch in (live, recovered):
            self.assertEqual([stop.point[0] for stop in batch.inventory.order], [10, 40, 90, 160])

    def test_double_clicks_preserve_a_rescan_starting_with_a_missed_slot(self):
        for repeat in (1, 2):
            with self.subTest(repeat=repeat):
                self.recover([(3, "******** Entering Area: Eltibule")])
                live = SurveyBatch(self.log, "Clover", capture_new=True)
                recovered = self.recover([
                    (at, f"The Azurite is {10 * n * n}m east.")
                    for at, n in zip([4, 5, 6, 16, 17, 18, 19, 20], [2, 3, 4, 1, repeat, 2, 3, 4])
                ])
                live.read()
                for batch in (live, recovered):
                    self.assertEqual([stop.point[0] for stop in batch.inventory.order], [10, 40, 90, 160])

    def test_partial_recheck_keeps_the_first_slot(self):
        batch = self.recover([
            (i, f"The Azurite is {n * n}m east.")
            for i, n in enumerate([2, 3, 4, 1, 2, 3, 4], 3)
        ])
        self.assertEqual([stop.point[0] for stop in batch.inventory.order], [4, 9, 16, 1])

    def test_recheck_before_pickup_without_additions_does_not_create_a_stop(self):
        batch = self.recover([
            (4, "The Azurite is 30m east."), (5, "The Amethyst is 70m west."),
            (20, "The Azurite is 2m east."), (22, "Azurite collected!"),
        ])
        self.assertEqual([s.name for s in SurveyRun(batch).route], ["Amethyst"])

    def test_later_pickup_keeps_a_paused_last_reveal(self):
        batch = self.recover([
            (4, "The Azurite is 30m east."), (5, "The Amethyst is 70m west."),
            (20, "The Azurite is 290m east."), (75, "Azurite collected!"),
        ])
        self.assertEqual(len(batch.surveys), 3)
        self.assertEqual(len(SurveyRun(batch).route), 2)

    def test_one_new_map_after_finishing_a_batch(self):
        batch = self.recover([
            (3, "******** Entering Area: Eltibule"),
            (4, "The Azurite is 30m east."), (5, "Azurite collected!"),
            (10, "Eltibule Basic Mineral Survey added to inventory."),
            (11, "The Amethyst is 70m west."),
        ])
        self.assertEqual([s.name for s in SurveyRun(batch).route], ["Amethyst"])

    def test_capped_pickups_ignore_bonus_items_and_moving_rechecks(self):
        name = "Expert-Quality Metal Slab"
        batch = self.recover([
            (3 + i, f"The {name} is {x}m east.") for i, x in enumerate((20, 60, 190, 700, 1400))
        ])
        run = SurveyRun(batch)
        with self.log.open("a", encoding="utf-8") as stream:
            stream.write(
                f"26-01-05 10:00:10\t[Status] {name} collected!\n"
                f"26-01-05 10:00:10\t[Status] {name} x3 added to inventory.\n"
                '26-01-05 10:00:10\t[JSON:AddItem] {"Name":"Expert-Quality Metal Slab","Stack":3}\n'
                '26-01-05 10:00:10\t[JSON:EarnedXP] {"Skill":"Mining","Amount":50}\n'
                f"26-01-05 10:00:30\t[Status] The {name} is 500m east and 333m north.\n"
                f"26-01-05 10:00:33\t[Status] The {name} is 251m east and 310m north.\n"
                f"26-01-05 10:00:40\t[Status] {name} collected! Also found Masterwork Metal Slab (speed bonus!)\n"
            )
        batch.read(on_collection=run.collected, on_clue=run.remember_clue)
        run.resolve()
        for result in (run, SurveyRun(self.recover([]))):
            self.assertEqual({s.number for s in result.completed}, {1, 2})
            self.assertEqual([(s.number, row, col) for s, row, col in result.entries()],
                             [(3, 1, 1), (4, 1, 2), (5, 1, 3)])

    def test_new_maps_can_start_a_smaller_batch_with_the_same_name(self):
        batch = self.recover([
            (3, "******** Entering Area: Eltibule"),
            (4, "The Azurite is 20m east."), (5, "The Azurite is 60m east."),
            (6, "The Azurite is 190m east."), (7, "The Azurite is 700m east."),
            (10, "Azurite collected!"),
            (15, "Eltibule Basic Mineral Survey x2 added to inventory."),
            (20, "The Azurite is 500m east."), (21, "The Azurite is 70m north."),
        ])
        self.assertEqual([s.point for s in batch.surveys.values()], [(500, 0), (0, 70)])
        self.assertFalse(batch.recovered)

    def test_long_pause_with_inventory_evidence_and_out_of_order_pickup(self):
        batch = self.recover([
            (3, "******** Entering Area: Eltibule"),
            (4, "Eltibule Basic Mineral Survey x3 added to inventory."),
            (5, "The Azurite is 11m east."),
            (6, "The Amethyst is 37m west."),
            (123, "The Rubywall Crystal is 43m south."),
            (124, "The Azurite is 11m east."),
            (134, "Amethyst collected!"),
        ])
        run = SurveyRun(batch)
        self.assertEqual([stop.number for stop in run.completed], [2])
        self.assertEqual([(s.number, col) for s, _, col in run.entries()], [(1, 1), (3, 2)])
        self.assertEqual([s.number for s in batch.alignment_pins(run.route)], [1, 3])

    def test_single_reopen_after_full_batch_does_not_grow_the_route(self):
        batch = self.recover([
            (3, "******** Entering Area: Eltibule"),
            (4, "Eltibule Basic Mineral Survey x2 added to inventory."),
            (5, "The Azurite is 30m east."), (6, "The Amethyst is 70m west."),
            (20, "The Azurite is 2m east."),
        ])
        self.assertEqual([s.point for s in batch.surveys.values()], [(30, 0), (-70, 0)])

    def test_shifted_reopens_do_not_add_stops(self):
        batch = self.recover([
            (3, "The Azurite is 90m east."), (4, "The Amethyst is 100m north."),
            (15, "The Azurite is 70m east."), (16, "The Amethyst is 20m west and 100m north."),
        ])
        self.assertEqual(len(batch.surveys), 2)
        self.assertEqual(batch.origin, (20, 0))

    def test_new_run_after_pickup_or_long_gap(self):
        for boundary in ([(6, "Azurite collected!")], []):
            with self.subTest(boundary=boundary):
                start = 18 if boundary else 150
                batch = self.recover([
                    (3, "******** Entering Area: Eltibule"),
                    (4, "The Azurite is 21m east."), (5, "The Amethyst is 90m north."),
                    *boundary, (start, "The Rubywall Crystal is 120m north."),
                    (start + 1, "The Rubywall Crystal is 140m west."),
                ])
                self.assertEqual([s.point for s in batch.surveys.values()], [(0, 120), (-140, 0)])
                self.assertFalse(batch.recovered)

    def test_return_to_area_loads_only_that_areas_unfinished_batch(self):
        batch = self.recover([
            (3, "******** Entering Area: Eltibule"),
            (4, "The Azurite is 50m east."), (15, "The Amethyst is 70m east."),
            (17, "******** Entering Area: Serbule"), (18, "The Rubywall Crystal is 90m east."),
            (19, "******** Entering Area: Eltibule"),
        ])
        self.assertTrue(batch.previous_visit)
        self.assertEqual([s.name for s in batch.surveys.values()], ["Azurite", "Amethyst"])
        self.assertIsNone(batch.position_at)
        current = self.recover([(21, "The Rubywall Crystal is 20m west.")])
        self.assertFalse(current.previous_visit)
        self.assertEqual([s.name for s in current.surveys.values()], ["Rubywall Crystal"])
        finished = self.recover([(22, "Rubywall Crystal collected!"),
                                 (23, "******** Entering Area: Serbule"),
                                 (24, "******** Entering Area: Eltibule")])
        self.assertFalse(finished.surveys)

    def test_return_after_new_login_never_restores_old_batch(self):
        batch = self.recover([
            (3, "******** Entering Area: Eltibule"), (4, "The Azurite is 50m west."),
            (5, "******** Entering Area: Serbule"), (6, "******** Logged Out"),
            (7, "******** Logged In As Clover. Server Test."),
            (8, "******** Entering Area: Eltibule"),
        ])
        self.assertFalse(batch.surveys)

    def test_area_and_login_boundaries(self):
        batch = self.recover([
            (3, "The Amethyst is 100m east."), (5, "******** Entering Area: Eltibule"),
            (6, "The Azurite is 50m east."),
        ])
        self.assertEqual([s.name for s in batch.surveys.values()], ["Azurite"])
        other = self.recover([(10, "******** Logged In As Maple. Server Test."),
                              (11, "The Amethyst is 90m east.")])
        self.assertFalse(other.surveys)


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
