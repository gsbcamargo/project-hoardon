"""Item catalogs, loot sources and valuation."""
from contextlib import closing
from io import BytesIO
from unittest.mock import patch

from hoardon.combat.sessions import start_reader
from hoardon.resources import catalog
from hoardon.resources.loot import LootHistory
from hoardon.storage import open_db, recent_activity
from tests.support import PlayerFiles


class ResourceTests(PlayerFiles):
    def test_game_data_refresh_and_reuse(self):
        items = b'''{
            "item_3":{"Value":1500}, "Item_4":{"Value":1000},
            "item_5":{"Value":2000, "TSysProfile":"RandomLoot"},
            "item_6":{"Value":true}, "item_7":{"Value":-9}, "Lint_1":{"Value":8}
        }'''
        self.assertIsNone(catalog.load_catalog())
        with patch("hoardon.resources.catalog.urlopen", side_effect=[
            BytesIO(b"492a\r\n"), BytesIO(items), BytesIO(b"492a")
        ]) as get:
            cached = catalog.update_catalog()
            self.assertEqual(cached.values, {3: 1500, 4: 1000})
            self.assertEqual(catalog.load_catalog(), cached)
            self.assertEqual(catalog.update_catalog(), cached)
            self.assertEqual([call.args[0] for call in get.call_args_list], [
                catalog.VERSION_URL, "https://cdn.projectgorgon.com/v492a/data/items.json",
                catalog.VERSION_URL
            ])

    def test_unusable_download_preserves_last_catalog(self):
        path = catalog.cache_file()
        path.parent.mkdir(parents=True)
        path.write_text('{"version":"492","values":{"3":1001}}')
        for responses in ([BytesIO(b"../other")], [OSError("offline")],
                          [BytesIO(b"493"), BytesIO(b"truncated")],
                          [BytesIO(b"493"), BytesIO(b'{"item_3":{"Cost":5}}')]):
            with patch("hoardon.resources.catalog.urlopen", side_effect=responses):
                with self.assertRaises((ValueError, OSError)):
                    catalog.update_catalog()
                self.assertEqual(catalog.load_catalog(), catalog.ItemCatalog("492", {3: 1001}))
        path.write_text('{"version":"492","values":{"3":"broken"}}')
        self.assertIsNone(catalog.load_catalog())

    def test_loot_value_sources_and_threshold(self):
        history = LootHistory()
        with self.log.open("ab") as out:
            out.write((
                "26-01-05 10:00:03\t******** Logged In As Maple. Server Test. Timezone Offset +00:00:00.\n"
                '26-01-05 10:00:04\t[JSON:AddItem] {"FromEntityId":2,"FromName":"Spider",'
                '"Name":"Magic Sand","TypeId":4,"Stack":3}\n'
                '26-01-05 10:00:05\t[JSON:AddItem] {"Name":"Magic Sand","TypeId":3,"Stack":99}\n'
            ).encode())
        self.assertIsNone(history.totals([self.log], "Maple")[1])
        self.assertEqual(history.unpriced, 5)
        history.catalog = catalog.ItemCatalog("492", {3: 1001, 4: 1000})
        totals, valuable = history.totals([self.log], "Maple")
        self.assertEqual((totals["magic sand"], valuable), (5, 2))
        self.assertEqual(history.unpriced, 0)
        self.assertEqual(history.loot_row(3, "Magic Sand", 2), ("Magic Sand ×2", "1,001 · Base", True))
        self.assertFalse(history.loot_row(4, "Magic Sand", 3)[2])
        self.assertIsNone(history.unit_values(5, "Magic Sand"))
        reports = self.root / "Reports"
        reports.mkdir()
        (reports / "Maple_items_example.json").write_text(
            '{"Character":"Maple","Items":[{"Name":"Magic Sand","TypeID":3,"Value":900},'
            '{"Name":"Magic Sand","TypeID":3,"Value":1200}]}')
        self.assertEqual(history.totals([self.log], "Maple")[1], 0)
        self.assertEqual(history.unit_values(3, "Magic Sand"), (900, 1200, "Report"))
        self.assertEqual(history.unit_values(4, "Magic Sand"), (1000, 1000, "Base"))
        with closing(open_db(self.root / "loot.sqlite3")) as db:
            start_reader(db, self.log, "Maple")
            with self.log.open("ab") as out:
                out.write(b'26-01-05 10:01:00\t[JSON:AddItem] {"FromEntityId":3,"FromName":"Spider",'
                          b'"Name":"Magic Sand","TypeId":4,"Stack":2}\n')
            start_reader(db, self.log, "Maple")
            self.assertEqual(recent_activity(db, "Maple")[2][0][3:], (4, "Magic Sand", 2))
