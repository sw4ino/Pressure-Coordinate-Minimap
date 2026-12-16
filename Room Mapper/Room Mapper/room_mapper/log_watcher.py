"""Reads Pressure's "Room Name: ..." messages from Roblox's log file (read-only).

These are the messages shown in the F9 console. Roblox also writes them to disk,
so F9 does not need to be open.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

LOG_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "Roblox" / "logs"
ROOM_RE = re.compile(r"^(\S+Z),.*?\[FLog::\w*Output\] Room Name: (.+?)\s*$", re.MULTILINE)
MAX_READ = 4 * 1024 * 1024
FIND_LOG_EVERY = 10  # polls

RoomEvent = Tuple[str, float]  # room name ("" if the game gave none), time


def find_rooms(text: str) -> List[RoomEvent]:
    events = []
    for stamp, name in ROOM_RE.findall(text):
        try:
            when = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        events.append(("" if name == "nil" else name, when))
    return events


class LogWatcher:
    def __init__(self, log_dir: Path = LOG_DIR) -> None:
        self._dir = log_dir
        self._path: Optional[Path] = None
        self._offset = 0
        self._partial = b""
        self._polls = 0
        self.new_log = False  # Roblox was restarted since the previous poll

    def _newest_log(self) -> Optional[Path]:
        newest, newest_time = None, -1.0
        try:
            for path in self._dir.glob("*_Player_*.log"):
                modified = path.stat().st_mtime
                if "CrashHandler" not in path.name and modified > newest_time:
                    newest, newest_time = path, modified
        except OSError:
            return self._path
        return newest

    def poll(self) -> List[RoomEvent]:
        """Room messages written since the previous poll, oldest first."""
        first = self._polls == 0
        self.new_log = False
        if self._polls % FIND_LOG_EVERY == 0:
            path = self._newest_log()
            if path is not None and path != self._path:
                # Skip what was already there at startup; read later logs in full.
                self.new_log = self._path is not None
                self._path, self._partial = path, b""
                self._offset = path.stat().st_size if first else 0
        self._polls += 1
        if self._path is None:
            return []
        try:
            with self._path.open("rb") as f:
                size = f.seek(0, os.SEEK_END)
                if size < self._offset:
                    self._offset, self._partial = 0, b""
                f.seek(self._offset)
                data = f.read(MAX_READ)
        except OSError:
            return []
        if not data:
            return []
        self._offset += len(data)
        complete, newline, rest = (self._partial + data).rpartition(b"\n")
        self._partial = rest[-65536:]
        return find_rooms(complete.decode("utf-8", errors="replace").replace("\r", "")) if newline else []
