"""Follow complete log lines across polls, restarts and daily log rollover."""
from collections import Counter
from datetime import datetime
import os

from hoardon import storage
from hoardon.game.chat import SESSION_MARKER, decode_line, earned_xp, last_login
from .events import parse_chat, wisdom_kill, wisdom_notice


class LogReader:
    def __init__(self, path, session, player, include_existing, *, xp_start_position=None):
        self.path = path.resolve()
        self.session = session
        self.player = player
        self.include_existing = include_existing
        self.identity = None
        self.xp_start_position = xp_start_position
        self.xp = 0
        self.skill_xp = Counter()

    def read(self, db):
        with self.path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            source = f"{self.path}:{stat.st_dev}:{stat.st_ino}"
            if self.identity is not None and self.identity != source:
                raise ValueError("Chat log was replaced. Resume explicitly with the correct log and session.")
            self.identity = source
            saved = storage.saved_position(db, self.session, source)
            if saved is not None:
                position = saved
            elif self.include_existing:
                position = 0
            else:
                position = stat.st_size if self.xp_start_position is None else self.xp_start_position
                if position:
                    stream.seek(position - 1)
                    if stream.read(1) != b"\n":
                        # Leave a partially written old line for the next poll.
                        stream.seek(max(0, position - 65536))
                        start = stream.tell()
                        position = start + stream.read(position - start).rfind(b"\n") + 1
            if position > stat.st_size:
                raise ValueError("Chat log was truncated. Open a new capture session.")
            stream.seek(position)
            events, boundary = [], False
            xp = 0
            skill_xp = Counter()
            while stream.tell() - position < 2_000_000:
                start = stream.tell()
                raw = stream.readline()
                if not raw or (not self.include_existing and not raw.endswith(b"\n")):
                    stream.seek(start)
                    break
                line = decode_line(raw)
                marker = SESSION_MARKER.match(line)
                during_tracking = self.xp_start_position is not None and start >= self.xp_start_position
                if marker and (marker[1] == "Out" or saved is not None or events or during_tracking):
                    boundary = True
                    stream.seek(start)
                    break
                if during_tracking:
                    if award := earned_xp(line):
                        data = award[1]
                        xp += data["XP"]
                        if isinstance(data.get("Skill"), str):
                            skill_xp[data["Skill"]] += data["XP"]
                if notice := wisdom_notice(line):
                    after_notice = stream.tell()
                    following = stream.readline()
                    if not self.include_existing and not following.endswith(b"\n"):
                        stream.seek(start)
                        break
                    stream.seek(after_notice)
                    if event := wisdom_kill(notice, decode_line(following)):
                        events.append((start, event))
                elif event := parse_chat(line, self.player):
                    events.append((start, event))
            storage.save_events(db, self.session, source, events, offset=stream.tell())
            self.xp += xp
            self.skill_xp.update(skill_xp)
            return len(events), boundary, stream.tell() > position

    def recover_wisdom_kills(self, db):
        """Restore status-confirmed kills within the saved capture window."""
        with self.path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            source = f"{self.path}:{stat.st_dev}:{stat.st_ino}"
            bounds = storage.recovery_bounds(db, self.session, source)
            if not bounds or not bounds["first_kill"] or bounds["position"] > stat.st_size:
                return
            pending = None
            recovered = []
            while stream.tell() < bounds["position"]:
                position = stream.tell()
                raw = stream.readline()
                if not raw or stream.tell() > bounds["position"]:
                    break
                line = decode_line(raw)
                if pending:
                    previous_position, notice = pending
                    event = wisdom_kill(notice, line)
                    if event and event[3] >= bounds["first_kill"]:
                        recovered.append((previous_position, event))
                notice = wisdom_notice(line)
                pending = (position, notice) if notice else None
            storage.save_events(db, self.session, source, recovered)


def start_reader(db, path, player):
    path = path.resolve()
    active = last_login(path)
    if active is not None and active.casefold() != player.casefold():
        raise ValueError(f"Log in as {player} before starting tracking.")
    stat = path.stat()
    source = f"{path}:{stat.st_dev}:{stat.st_ino}"
    session = storage.previous_session(db, player, source, stat.st_size)
    if session:
        reader = LogReader(path, session, player, False, xp_start_position=stat.st_size)
        reader.recover_wisdom_kills(db)
        _, boundary, _ = reader.read(db)
        if not boundary:
            return reader
    name = "desktop-" + datetime.now().isoformat(timespec="microseconds")
    storage.register(db, name, player, zone="unspecified", build="unspecified")
    reader = LogReader(path, name, player, False, xp_start_position=stat.st_size)
    reader.read(db)
    return reader


def poll_reader(db, reader, rollover_logs):
    _, boundary, advanced = reader.read(db)
    if boundary or advanced:
        return reader, boundary
    next_log = min(
        (path for path in rollover_logs
         if path.parent == reader.path.parent and path.name > reader.path.name),
        default=None,
    )
    if next_log is None:
        return reader, False
    next_reader = LogReader(next_log, reader.session, reader.player, False, xp_start_position=0)
    next_reader.xp = reader.xp
    next_reader.skill_xp.update(reader.skill_xp)
    _, boundary, _ = next_reader.read(db)
    return next_reader, boundary
