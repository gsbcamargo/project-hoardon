"""SQLite schema, checkpointed combat writes and activity queries."""
import sqlite3

SCHEMA = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS sessions (
    name TEXT PRIMARY KEY, player TEXT NOT NULL, zone TEXT NOT NULL, build TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS combat_skill_selection (
    player TEXT NOT NULL, slot INTEGER NOT NULL, skill TEXT NOT NULL,
    PRIMARY KEY (player, slot)
);
CREATE TABLE IF NOT EXISTS offsets (
    session TEXT, source TEXT, position INTEGER NOT NULL,
    PRIMARY KEY (session, source)
);
CREATE TABLE IF NOT EXISTS corpses (
    session TEXT, entity INTEGER, mob TEXT NOT NULL, killed_at TEXT,
    reviewed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (session, entity)
);
CREATE TABLE IF NOT EXISTS kill_positions (
    session TEXT NOT NULL, entity INTEGER NOT NULL, position INTEGER NOT NULL,
    PRIMARY KEY (session, entity)
);
CREATE TABLE IF NOT EXISTS pickups (
    session TEXT, source TEXT, position INTEGER, entity INTEGER NOT NULL,
    at TEXT NOT NULL, item_id INTEGER NOT NULL, item TEXT NOT NULL, quantity INTEGER NOT NULL,
    PRIMARY KEY (session, source, position)
);
CREATE INDEX IF NOT EXISTS pickups_by_entity ON pickups(session, entity);
CREATE TABLE IF NOT EXISTS reviewed_items (
    session TEXT, entity INTEGER, item_id INTEGER, item TEXT NOT NULL, quantity INTEGER NOT NULL,
    PRIMARY KEY (session, entity, item_id)
);
CREATE TABLE IF NOT EXISTS review_captures (
    session TEXT, entity INTEGER, capture_id INTEGER NOT NULL UNIQUE,
    PRIMARY KEY (session, entity)
);
CREATE TABLE IF NOT EXISTS captures (
    id INTEGER PRIMARY KEY, session TEXT NOT NULL, captured_at TEXT NOT NULL,
    image TEXT NOT NULL, ocr TEXT NOT NULL
);
"""


def open_db(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def register(db, session, player, zone, build):
    config = (session, player, zone, build)
    with db:
        db.execute("INSERT OR IGNORE INTO sessions VALUES (?, ?, ?, ?)", config)
        saved = db.execute("SELECT * FROM sessions WHERE name = ?", (session,)).fetchone()
        if tuple(saved) != config:
            raise ValueError("This session already has different player, zone or build settings.")


def previous_session(db, player, source, size):
    session = db.execute("""
        SELECT s.name FROM sessions s JOIN offsets o ON s.name=o.session
        WHERE s.player=? COLLATE NOCASE AND o.source=? AND o.position<=?
        ORDER BY o.position DESC, s.rowid DESC LIMIT 1
    """, (player, source, size)).fetchone()
    return session[0] if session else None


def saved_position(db, session, source):
    row = db.execute("SELECT position FROM offsets WHERE session=? AND source=?",
                     (session, source)).fetchone()
    return row["position"] if row else None


def recovery_bounds(db, session, source):
    return db.execute("""
        SELECT o.position, MIN(c.killed_at) AS first_kill
        FROM offsets o JOIN corpses c ON c.session=o.session
        WHERE o.session=? AND o.source=? GROUP BY o.position
    """, (session, source)).fetchone()


def save_events(db, session, source, events, *, offset=None):
    """Commit a batch and its byte offset together. A replay keeps the existing offset."""
    with db:
        for position, event in events:
            _record(db, session, source, position, event)
        if offset is not None:
            db.execute("""INSERT INTO offsets VALUES (?, ?, ?)
                          ON CONFLICT(session, source) DO UPDATE SET position =
                          MAX(position, excluded.position)""", (session, source, offset))


def _record(db, session, source, position, event):
    kind, entity, mob, at, item = event
    old = db.execute("SELECT mob FROM corpses WHERE session=? AND entity=?",
                     (session, entity)).fetchone()
    if old and old["mob"].casefold() != mob.casefold():
        raise ValueError(f"Entity #{entity} changed names. Check the session boundary.")
    db.execute("""INSERT INTO corpses(session, entity, mob, killed_at) VALUES (?, ?, ?, ?)
                  ON CONFLICT(session, entity) DO UPDATE SET
                  killed_at=COALESCE(corpses.killed_at, excluded.killed_at)""",
               (session, entity, mob, at if kind == "kill" else None))
    if kind == "kill":
        db.execute("""INSERT OR IGNORE INTO kill_positions VALUES (?, ?, ?)""",
                   (session, entity, position))
    if kind == "pickup":
        db.execute("INSERT OR IGNORE INTO pickups VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (session, source, position, entity, at, *item))


def load_selected_skills(db, player):
    skills = [None, None]
    for slot, skill in db.execute("SELECT slot, skill FROM combat_skill_selection WHERE player=?",
                                  (player.casefold(),)):
        if slot in (0, 1):
            skills[slot] = None if skill in ("", "auto") else skill
    return skills


def save_skill(db, player, slot, skill):
    with db:
        db.execute("""INSERT INTO combat_skill_selection VALUES (?, ?, ?)
                      ON CONFLICT(player, slot) DO UPDATE SET skill=excluded.skill""",
                   (player.casefold(), slot, skill))


def recent_activity(db, player, limit=30):
    count = db.execute("""
        SELECT COUNT(*) FROM (
            SELECT DISTINCT c.killed_at, c.entity, c.mob
            FROM corpses c JOIN sessions s ON s.name=c.session
            WHERE s.player=? COLLATE NOCASE AND c.killed_at IS NOT NULL
        )
    """, (player,)).fetchone()[0]
    kills = db.execute("""
        WITH activity AS (
            SELECT c.killed_at AS at, c.mob, c.entity, 'Confirmed kill' AS evidence,
                   COALESCE(MAX(k.position), MAX(c.rowid)) AS log_order
            FROM corpses c JOIN sessions s ON s.name=c.session
            LEFT JOIN kill_positions k USING(session, entity)
            WHERE s.player=? COLLATE NOCASE AND c.killed_at IS NOT NULL
            GROUP BY c.killed_at, c.mob, c.entity
            UNION ALL
            SELECT MIN(p.at) AS at, c.mob, c.entity, 'Looted corpse · killer unknown' AS evidence,
                   MIN(p.position) AS log_order
            FROM corpses c JOIN sessions s ON s.name=c.session
            JOIN pickups p USING(session, entity)
            WHERE s.player=? COLLATE NOCASE AND c.killed_at IS NULL
            GROUP BY c.session, c.entity, c.mob
        )
        SELECT at, mob, entity, evidence FROM activity
        ORDER BY at DESC, log_order DESC, entity DESC, mob, evidence LIMIT ?
    """, (player, player, limit)).fetchall()
    loot = db.execute("""
        SELECT p.at, c.mob, p.entity, p.item_id, p.item, p.quantity
        FROM pickups p JOIN corpses c USING(session, entity)
        JOIN sessions s ON s.name=p.session
        WHERE s.player=? COLLATE NOCASE
        GROUP BY p.source, p.position
        ORDER BY p.at DESC, p.position DESC, p.source DESC LIMIT ?
    """, (player, limit)).fetchall()
    return count, [tuple(row) for row in kills], [tuple(row) for row in loot]


def session_summary(db, session):
    return db.execute("""
        SELECT mob, COUNT(killed_at) AS kills, SUM(reviewed) AS verified
        FROM corpses WHERE session=? GROUP BY mob ORDER BY kills DESC, mob
    """, (session,))


def corpses(db, session):
    return db.execute("""
        SELECT c.entity, c.mob, c.killed_at, c.reviewed, GROUP_CONCAT(p.item || ' x' || p.quantity) AS items
        FROM corpses c LEFT JOIN pickups p ON c.session=p.session AND c.entity=p.entity
        WHERE c.session=? GROUP BY c.entity ORDER BY c.killed_at DESC, c.entity DESC
    """, (session,))


def captures(db, session):
    return db.execute("""
        SELECT c.id, c.captured_at, c.image, c.ocr, r.entity
        FROM captures c LEFT JOIN review_captures r ON r.capture_id=c.id
        WHERE c.session=? ORDER BY c.id
    """, (session,))


def save_capture(db, session, at, path, text):
    with db:
        db.execute("INSERT INTO captures(session,captured_at,image,ocr) VALUES (?,?,?,?)",
                   (session, at, str(path), text))


def drop_report(db, session):
    return db.execute("""
        WITH per_corpse AS (
            SELECT p.session, p.entity, p.item_id, MIN(p.item) AS item, SUM(p.quantity) AS quantity
            FROM pickups p WHERE NOT EXISTS (
                SELECT 1 FROM reviewed_items r
                WHERE r.session=p.session AND r.entity=p.entity AND r.item_id=p.item_id
            ) GROUP BY p.session, p.entity, p.item_id
            UNION ALL
            SELECT session, entity, item_id, item, quantity FROM reviewed_items
        ), totals AS (
            SELECT session, mob, COUNT(killed_at) AS kills, SUM(reviewed AND killed_at IS NOT NULL) AS sample_size
            FROM corpses WHERE session=? GROUP BY session, mob
        ), drops AS (
            SELECT k.session, k.mob, l.item_id, MIN(l.item) AS item,
                   COUNT(*) AS hits, SUM(l.quantity) AS units
            FROM corpses k JOIN per_corpse l ON l.session=k.session AND l.entity=k.entity
            WHERE k.session=? AND k.reviewed=1 AND k.killed_at IS NOT NULL GROUP BY k.session, k.mob, l.item_id
        )
        SELECT t.session, s.zone, s.build, t.mob, d.item_id, d.item, t.kills,
               t.sample_size, COALESCE(d.hits, 0), COALESCE(d.units, 0),
               ROUND(100.0*d.hits/NULLIF(t.sample_size,0), 4)
        FROM totals t JOIN sessions s ON s.name=t.session
        LEFT JOIN drops d ON d.session=t.session AND d.mob=t.mob
        ORDER BY t.mob, d.hits DESC, d.item
    """, (session, session))


def mob_counts(db, session, mob):
    local = db.execute("""
        SELECT COUNT(killed_at), COALESCE(SUM(reviewed),0)
        FROM corpses WHERE session=? AND mob=?
    """, (session, mob)).fetchone()
    pickups = db.execute("""
        SELECT MIN(p.item), COUNT(DISTINCT p.entity), SUM(p.quantity)
        FROM pickups p JOIN corpses c ON c.session=p.session AND c.entity=p.entity
        WHERE p.session=? AND c.mob=? AND c.killed_at IS NOT NULL GROUP BY p.item_id
    """, (session, mob))
    return {
        "confirmed_kills": local[0],
        "reviewed_corpses": local[1],
        "items": {name: {"kills_with_item": hits, "units": units}
                  for name, hits, units in pickups},
    }


def session_player(db, session):
    row = db.execute("SELECT player FROM sessions WHERE name=?", (session,)).fetchone()
    return row[0] if row else None


def review_corpse(db, session, entity, items, capture=None, reopen=False):
    row = db.execute("SELECT mob FROM corpses WHERE session=? AND entity=?",
                     (session, entity)).fetchone()
    if row is None:
        raise ValueError(f"Unknown corpse #{entity}. Wait for the combat log or loot receipt.")
    with db:
        if reopen and (items or capture):
            raise ValueError("Use --reopen by itself to withdraw a review.")
        if reopen:
            db.execute("DELETE FROM reviewed_items WHERE session=? AND entity=?",
                       (session, entity))
            db.execute("DELETE FROM review_captures WHERE session=? AND entity=?",
                       (session, entity))
        if capture:
            match = db.execute("SELECT id FROM captures WHERE id=? AND session=?",
                               (capture, session)).fetchone()
            if not match:
                raise ValueError("Capture does not belong to this session.")
            db.execute("""INSERT INTO review_captures VALUES (?, ?, ?)
                          ON CONFLICT(session,entity) DO UPDATE SET capture_id=excluded.capture_id""",
                       (session, entity, capture))
        db.executemany("""INSERT INTO reviewed_items VALUES (?, ?, ?, ?, ?)
                           ON CONFLICT(session, entity, item_id) DO UPDATE SET
                           item=excluded.item, quantity=excluded.quantity""",
                       [(session, entity, *item) for item in items])
        db.execute("UPDATE corpses SET reviewed=? WHERE session=? AND entity=?",
                   (int(not reopen), session, entity))
    return row["mob"]
