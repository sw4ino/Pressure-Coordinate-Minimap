"""The room database: one shareable JSON file per room. See ROOM_FORMAT.md."""

from __future__ import annotations

import json
import math
import os
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

XZ = Tuple[float, float]
MAX_WALKS = 12


def _xz(value) -> XZ:
    x, z = value
    x, z = float(x), float(z)
    if not (math.isfinite(x) and math.isfinite(z)):
        raise ValueError("a position is not a normal number")
    if max(abs(x), abs(z)) > 100000:
        raise ValueError("a position is too far away")
    return (round(x, 2), round(z, 2))


@dataclass
class Door:
    id: str
    a: XZ
    b: XZ
    flip: bool = False  # swaps which side counts as inside the room
    entered: int = 0
    exited: int = 0
    depth: float = 0.0  # studs from the wall to the middle of the doorway, shared with the next room
    opens: Optional[float] = None  # studs from the doorway when coming in this way gets the room logged

    @property
    def middle(self) -> XZ:
        return ((self.a[0] + self.b[0]) / 2, (self.a[1] + self.b[1]) / 2)


@dataclass
class Spot:
    at: XZ
    label: str


@dataclass
class Walk:
    id: str
    lines: List[List[XZ]]


@dataclass
class Room:
    name: str
    notes: str = ""
    walls: List[List[XZ]] = field(default_factory=list)
    obstacles: List[List[XZ]] = field(default_factory=list)
    nodes: Dict[int, XZ] = field(default_factory=dict)
    links: List[Tuple[int, int]] = field(default_factory=list)
    safe_spots: List[Spot] = field(default_factory=list)
    marks: List[Spot] = field(default_factory=list)
    doors: List[Door] = field(default_factory=list)
    walks: List[Walk] = field(default_factory=list)

    LAYOUT = ("notes", "walls", "obstacles", "nodes", "links", "safe_spots", "marks", "doors")

    def door(self, door_id: Optional[str]) -> Optional[Door]:
        return next((d for d in self.doors if d.id == door_id), None)

    def layout(self) -> dict:
        """An independent copy of everything the editor can change."""
        return {key: deepcopy(getattr(self, key)) for key in self.LAYOUT}

    def set_layout(self, layout: dict) -> None:
        for key in self.LAYOUT:
            setattr(self, key, deepcopy(layout[key]))

    def same_map(self, other: "Room") -> bool:
        """True if both have the same drawing. Door use counts don't matter."""
        plain = lambda r: {**r.layout(), "doors": [(d.id, d.a, d.b, d.flip) for d in r.doors]}
        return plain(self) == plain(other)

    def drawn_points(self) -> List[XZ]:
        points = [p for line in self.walls + self.obstacles for p in line]
        points += list(self.nodes.values()) + [s.at for s in self.safe_spots + self.marks]
        return points + [p for d in self.doors for p in (d.a, d.b)]

    def box(self) -> Optional[Tuple[float, float, float, float]]:
        points = self.drawn_points() or [p for w in self.walks for line in w.lines for p in line]
        if not points:
            return None
        xs, zs = [p[0] for p in points], [p[1] for p in points]
        return min(xs), min(zs), max(xs), max(zs)

    def inward(self, door: Door) -> XZ:
        """Unit direction pointing from a door into the room."""
        dx, dz = door.b[0] - door.a[0], door.b[1] - door.a[1]
        length = math.hypot(dx, dz) or 1.0
        nx, nz = -dz / length, dx / length
        left, top, right, bottom = self.box()
        mx, mz = door.middle
        side = nx * ((left + right) / 2 - mx) + nz * ((top + bottom) / 2 - mz)
        if abs(side) < 0.5:  # nothing drawn on either side yet: assume +x, then +z
            side = nx if abs(nx) > 0.01 else nz
        if (side < 0) != door.flip:
            nx, nz = -nx, -nz
        return nx, nz

    def doorway(self, door: Door) -> XZ:
        """The middle of the doorway, where this room meets the next one."""
        nx, nz = self.inward(door)
        x, z = door.middle
        return (x - nx * door.depth, z - nz * door.depth)

    @classmethod
    def from_dict(cls, raw: dict) -> "Room":
        """Check and read a room file. Raises ValueError describing what is wrong."""
        if not isinstance(raw, dict):
            raise ValueError("the file is not a room")
        if raw.get("format") != 1:
            raise ValueError("'format' must be 1")
        name = raw.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("'name' is missing")
        name = name.strip()
        if len(name) > 120 or not name.isprintable():
            raise ValueError("'name' is not a room name")
        part = ""
        try:
            part = "walls"
            walls = [[_xz(p) for p in line] for line in raw.get(part, [])]
            part = "obstacles"
            obstacles = [[_xz(p) for p in line] for line in raw.get(part, [])]
            part = "nodes"
            nodes = {int(n["id"]): _xz(n["at"]) for n in raw.get(part, [])}
            part = "links"
            links = [(int(a), int(b)) for a, b in raw.get(part, [])]
            part = "safe_spots"
            safe = [Spot(_xz(s["at"]), str(s.get("label", "Safe"))) for s in raw.get(part, [])]
            part = "marks"
            marks = [Spot(_xz(s["at"]), str(s["label"])) for s in raw.get(part, [])]
            part = "doors"
            doors = [
                Door(str(d["id"]), _xz(d["a"]), _xz(d["b"]), bool(d.get("flip", False)),
                     int(d.get("entered", 0)), int(d.get("exited", 0)),
                     max(0.0, min(20.0, float(d.get("depth", 0.0)))),
                     None if d.get("opens") is None else max(0.0, min(20.0, float(d["opens"]))))
                for d in raw.get(part, [])
            ]
            part = "walks"
            walks = [Walk(str(w["id"]), [[_xz(p) for p in line] for line in w["lines"]]) for w in raw.get(part, [])]
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
            raise ValueError(f"'{part}' is not written correctly ({type(exc).__name__}: {exc})") from exc
        if any(len(line) < 2 for line in walls):
            raise ValueError("every wall needs at least 2 points")
        if any(len(line) < 3 for line in obstacles):
            raise ValueError("every obstacle needs at least 3 points")
        if any(a not in nodes or b not in nodes for a, b in links):
            raise ValueError("a link uses a node id that does not exist")
        if len({d.id for d in doors}) != len(doors):
            raise ValueError("two doors have the same id")
        if any(d.a == d.b for d in doors):
            raise ValueError("a door has no width")
        return cls(name, str(raw.get("notes", "")), walls, obstacles, nodes, links, safe, marks, doors, walks)

    def to_text(self) -> str:
        """JSON with one item per line, so it is easy to read and edit by hand."""
        spot = lambda s: {"at": s.at, "label": s.label}
        lists = {
            "walls": self.walls,
            "obstacles": self.obstacles,
            "nodes": [{"id": i, "at": at} for i, at in self.nodes.items()],
            "links": self.links,
            "safe_spots": [spot(s) for s in self.safe_spots],
            "marks": [spot(s) for s in self.marks],
            "doors": [
                {"id": d.id, "a": d.a, "b": d.b, "flip": d.flip, "entered": d.entered, "exited": d.exited, "depth": d.depth, "opens": d.opens}
                for d in self.doors
            ],
            "walks": [{"id": w.id, "lines": w.lines} for w in self.walks],
        }
        dump = lambda v: json.dumps(v, ensure_ascii=False)
        rows = ['  "format": 1', f'  "name": {dump(self.name)}', f'  "notes": {dump(self.notes)}']
        for key, items in lists.items():
            body = ",\n".join("    " + dump(i) for i in items)
            rows.append(f'  "{key}": [\n{body}\n  ]' if items else f'  "{key}": []')
        return "{\n" + ",\n".join(rows) + "\n}\n"


def parse_room(data: bytes) -> Room:
    try:
        return Room.from_dict(json.loads(data.decode("utf-8-sig")))
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as exc:
        raise ValueError(f"not valid JSON ({exc})") from exc


def read_room(path: Path) -> Room:
    return parse_room(path.read_bytes())


# Windows doesn't allow these in file names, so lookalikes stand in for them.
LOOKALIKES = str.maketrans('<>:"/\\|?*', "＜＞：＂／＼｜？＊")


def file_name(room_name: str) -> str:
    """The file name a room must have: its exact F9 name."""
    return room_name.translate(LOOKALIKES) + ".json"


class RoomLibrary:
    """All rooms in a folder. Picks up files that are added or edited while running."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.rooms: Dict[str, Room] = {}
        self.paths: Dict[str, Path] = {}
        self.problems: Dict[str, str] = {}  # file name -> what is wrong
        self.version = 0  # goes up whenever a room changes
        self._stamps: Dict[Path, Tuple[int, int]] = {}
        folder.mkdir(parents=True, exist_ok=True)
        self.refresh()

    def names(self) -> List[str]:
        return sorted(self.rooms, key=str.lower)

    def refresh(self) -> bool:
        """Load changed files. Returns True if anything changed."""
        stamps = {}
        for path in sorted(self.folder.glob("*.json")):
            try:
                info = path.stat()
            except OSError:
                continue
            stamps[path] = (info.st_mtime_ns, info.st_size)
        if stamps == self._stamps:
            return False
        changed = {p for p, s in stamps.items() if self._stamps.get(p) != s}
        gone = set(self._stamps) - set(stamps)
        for name, path in list(self.paths.items()):
            if path in changed or path in gone:
                del self.rooms[name], self.paths[name]
        for path in changed | gone:
            self.problems.pop(path.name, None)
        found = []
        for path in sorted(changed):
            try:
                found.append((path, read_room(path)))
            except (ValueError, OSError) as exc:
                self.problems[path.name] = str(exc)
        found.sort(key=lambda f: f[0].name != file_name(f[1].name))  # correctly named files win
        for path, room in found:
            if self.known_name(room.name) in self.rooms:
                self.problems[path.name] = f"{room.name} already has a file. Use Import Rooms to compare them"
                continue
            right = self.folder / file_name(room.name)
            if path.name != right.name:
                try:
                    if right.exists() and not right.samefile(path):
                        raise OSError(f"{right.name} is in the way")
                    os.rename(path, right)
                    stamps[right] = stamps.pop(path)
                    path = right
                except OSError as exc:
                    self.problems[path.name] = f"couldn't be renamed to {right.name} ({exc})"
            self.rooms[room.name], self.paths[room.name] = room, path
        self._stamps = stamps
        self.version += 1
        return True

    def known_name(self, name: str) -> str:
        """The saved spelling of a name. Windows can't keep files that differ only in capitals."""
        if name in self.rooms:
            return name
        return next((n for n in self.rooms if n.lower() == name.lower()), name)

    def get(self, name: str) -> Optional[Room]:
        return self.rooms.get(name)

    def ensure(self, name: str) -> Room:
        """Return a room, adding an empty one if it is new."""
        self.refresh()
        if name not in self.rooms:
            self.save(Room(name))
        return self.rooms[name]

    def update(self, name: str, change: Callable[[Room], None]) -> None:
        """Change a room, starting from what is on disk right now."""
        room = self.ensure(name)
        change(room)
        self.save(room)

    def save(self, room: Room) -> None:
        path = self.paths.get(room.name) or self.folder / file_name(room.name)
        if room.name not in self.paths and path.exists():
            self._set_aside(path)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(room.to_text(), encoding="utf-8")
        os.replace(tmp, path)
        info = path.stat()
        self.rooms[room.name], self.paths[room.name] = room, path
        self._stamps[path] = (info.st_mtime_ns, info.st_size)
        self.version += 1

    def _set_aside(self, path: Path) -> None:
        """Keep a file that can't be used, but free up its name."""
        n = 1
        while (aside := path.with_name(f"{path.stem} (unusable {n}).txt")).exists():
            n += 1
        os.rename(path, aside)
