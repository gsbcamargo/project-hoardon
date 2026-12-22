"""Combat skill selectors, character progress and live XP rates."""
import sqlite3

from hoardon.storage import load_selected_skills, save_skill
from .skills import COMBAT_SKILLS, RecentCombatPair, SkillProgress, XP_RATE_MIN_SECONDS, skill_name


class CombatPanel:
    def __init__(self, Gtk, db, player, defaults, status):
        self.db = db
        self.player = player
        self.status = status
        self.defaults = self.automatic_skills = defaults
        self.progress = SkillProgress(player)
        self.combat_pair = RecentCombatPair(player)
        self.selected_skills = load_selected_skills(db, player)
        self.skill_options = None
        self.rebuilding_skills = False
        self.session_rates = {}
        self.elapsed = 0.0

        self.xp = Gtk.Label(label="0 XP · 0 XP/hour", xalign=0)
        self.xp.set_tooltip_text("XP across all skills per hour since you clicked Start tracking")
        self.grid = Gtk.Grid(column_spacing=8, row_spacing=4)
        self.skill_rows = []
        for index in range(2):
            slot = Gtk.Label(label=f"Combat skill {index + 1}", xalign=0)
            selector = Gtk.ComboBoxText()
            slot.set_mnemonic_widget(selector)
            detail = Gtk.Label(xalign=0, selectable=True)
            self.grid.attach(slot, 0, index, 1, 1)
            self.grid.attach(selector, 1, index, 1, 1)
            self.grid.attach(detail, 2, index, 1, 1)
            self.skill_rows.append((selector, detail))
            selector.connect("changed", self.skill_changed, detail, index)

    def render_skill(self, selector, label, slot):
        skill = selector.get_active_id()
        if skill == "auto":
            skill = self.automatic_skills[slot]
        label.set_text(self.progress.describe(skill, self.session_rates.get(skill, 0), self.elapsed)
                       if skill else "Choose your equipped skill")

    def refresh(self, logs, *, refresh_report):
        if refresh_report or self.progress.report is None:
            self.progress.refresh(logs)
        detected_pair = self.combat_pair.get(logs) if None in self.selected_skills else None
        self.automatic_skills = detected_pair or self.defaults
        skills = COMBAT_SKILLS | set(self.automatic_skills) | set(self.selected_skills) | self.progress.skills.keys()
        options = tuple(sorted(skills - {"", None}, key=skill_name))
        state = options, self.automatic_skills
        if state != self.skill_options:
            self.rebuilding_skills = True
            try:
                for index, (selector, _) in enumerate(self.skill_rows):
                    selector.remove_all()
                    detected = self.automatic_skills[index]
                    selector.append("auto", f"Auto · {skill_name(detected)}" if detected else "Auto")
                    for skill in options:
                        selector.append(skill, skill_name(skill))
                    selector.set_active_id(self.selected_skills[index] or "auto")
            finally:
                self.rebuilding_skills = False
            self.skill_options = state
        for slot, (selector, detail) in enumerate(self.skill_rows):
            self.render_skill(selector, detail, slot)

    def skill_changed(self, selector, detail, slot):
        if self.rebuilding_skills:
            return
        selected = selector.get_active_id()
        if selected is None:
            return
        try:
            save_skill(self.db, self.player, slot, selected)
        except sqlite3.Error as error:
            self.status.set_text(f"Could not save combat skill selection: {error}")
        self.selected_skills[slot] = None if selected == "auto" else selected
        self.render_skill(selector, detail, slot)

    def refresh_xp(self, reader, elapsed):
        self.elapsed = elapsed
        self.session_rates = reader.skill_xp
        pace = "Measuring XP/hour"
        if elapsed >= XP_RATE_MIN_SECONDS:
            pace = f"{reader.xp * 3600 / elapsed:,.0f} XP/hour"
        self.xp.set_text(f"{reader.xp:,} XP · {pace}")
