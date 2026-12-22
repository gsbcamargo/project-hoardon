"""Resource counters, recent harvest and item value updates."""
from datetime import date
from http.client import HTTPException
from threading import Thread

from .catalog import load_catalog, update_catalog
from .harvest import recent_harvest
from .loot import COUNTED_LOOT, LootHistory


class ResourcePanel:
    def __init__(self, Gtk, GLib, player, cutoff):
        self.idle_add = GLib.idle_add
        self.player = player
        self.harvest_cache = {}
        self.loot_history = LootHistory(cutoff.isoformat() if cutoff else None, load_catalog())
        self.loot_totals = Gtk.Label(xalign=0)
        self.loot_totals.set_line_wrap(True)
        self.loot_totals.set_tooltip_text("Drops and Antimagic Sand gathered with Mining XP or picked up in Ilmari Desert")
        self.valuable = Gtk.Label(xalign=0)
        self.valuable.set_tooltip_text("Counts units whose lowest known value exceeds 1,000. "
                                       "Report values take priority over game data. Unknown values are excluded.")

        self.footer = Gtk.Box(spacing=8)
        self.update = Gtk.Button(label="Update game data")
        self.update.set_tooltip_text("Check Project Gorgon’s version and download item values. "
                                     "No character data is sent.")
        self.footer.pack_start(self.update, False, False, 0)
        self.data_status = Gtk.Label(xalign=0)
        self.footer.pack_start(self.data_status, False, False, 0)
        credits = Gtk.Label(label=f"Some portions copyright {date.today().year} Elder Game, LLC.")
        self.footer.pack_end(credits, False, False, 0)

        self.show_catalog(self.loot_history.catalog)
        self.update.connect("clicked", self.on_update)

    def show_catalog(self, catalog, error=None):
        if catalog:
            self.loot_history.catalog = catalog
        active = self.loot_history.catalog
        source = f"Items v{active.version}" if active else "Local reports only"
        self.data_status.set_text(f"Update failed · {source}" if error else source)
        self.data_status.set_tooltip_text(error or (f"{len(active.values):,} cached item values" if active else None))
        self.update.set_sensitive(True)
        return False

    def fetch_catalog(self):
        try:
            catalog = update_catalog()
        except (OSError, HTTPException, ValueError, RecursionError) as error:
            self.idle_add(self.show_catalog, None, str(error))
        else:
            self.idle_add(self.show_catalog, catalog)

    def on_update(self, button):
        button.set_sensitive(False)
        self.data_status.set_text("Checking game data…")
        self.data_status.set_tooltip_text(None)
        Thread(target=self.fetch_catalog, daemon=True).start()

    def refresh(self, logs, loot, limit):
        rows = recent_harvest(logs, self.harvest_cache, self.player, limit)
        counts, high_value = self.loot_history.totals(logs, self.player)
        rows["Loot"] = [
            (at, f"{mob} #{entity}", *self.loot_history.loot_row(item_id, item, qty))
            for at, mob, entity, item_id, item, qty in loot
        ]
        self.loot_totals.set_text(" · ".join(f"{name} {counts[name.casefold()]:,}" for name in COUNTED_LOOT))
        summary = "Update game data or export inventory"
        if high_value is not None:
            summary = f"{high_value:,}"
            if self.loot_history.unpriced:
                summary += f" · {self.loot_history.unpriced:,} unpriced"
        self.valuable.set_text("Drops worth over 1,000 councils · " + summary)
        return rows
