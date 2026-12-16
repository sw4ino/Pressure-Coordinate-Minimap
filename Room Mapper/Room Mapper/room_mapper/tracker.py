"""Follows a run: which room you are in, where it sits, and which doors you used.

Room files use room-local positions. A Placement turns those into game positions
for one visit, because the same room appears in different places and rotations.
"""

from __future__ import annotations

import math
import uuid
from bisect import bisect_left
from dataclasses import dataclass, field, replace
from typing import List, Optional, Tuple

import numpy as np

from room_mapper.fit import OPEN_DISTANCE, Fitter, crossed, thinned
from room_mapper.library import MAX_WALKS, XZ, Door, Room, RoomLibrary, Spot, Walk
from room_mapper.shapes import distance_to_segment

# x, z, starts_new_line
Point = Tuple[float, float, bool]

HEADING_DISTANCE = 6.0  # studs walked before the direction of entry is trusted
DOOR_OPENS = 16.0  # studs from a doorway within which its door may have opened
ENTRANCE_REACH = 20.0  # studs, for rooms that are already lined up
APPROACH = 45.0  # studs walked after a room is logged in which you go through its door
APPROACH_BEFORE = 2.5  # seconds before
DOORWAY_NEAR = 6.0  # studs between two doorways that are really the same one
NEAR = 12.0  # studs from a known room that still count as being at it
TELEPORT = 150.0  # studs in one step
BREAK = 25.0  # studs in one step that aren't drawn as a line
FIRST_ROOM = "Start"  # what Pressure calls the first room of a run
MIN_SPACING = 0.75
MIN_WALK_POINTS = 5
QUARTER = math.pi / 2


def snap(angle: float) -> float:
    return round(angle / QUARTER) * QUARTER


@dataclass(frozen=True)
class Placement:
    angle: float
    x: float
    z: float

    def to_world(self, p: XZ) -> XZ:
        c, s = math.cos(self.angle), math.sin(self.angle)
        return self.x + p[0] * c - p[1] * s, self.z + p[0] * s + p[1] * c

    def to_local(self, p: XZ) -> XZ:
        c, s = math.cos(self.angle), math.sin(self.angle)
        dx, dz = p[0] - self.x, p[1] - self.z
        return dx * c + dz * s, -dx * s + dz * c

    @classmethod
    def matching(cls, local: XZ, local_angle: float, world: XZ, world_angle: float) -> "Placement":
        angle = snap(world_angle - local_angle)
        x, z = cls(angle, 0.0, 0.0).to_world(local)
        return cls(angle, world[0] - x, world[1] - z)


def crosses(a: XZ, b: XZ, c: XZ, d: XZ) -> bool:
    side = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


@dataclass(eq=False)
class Visit:
    """One room of the current run, including every time you went back into it."""

    number: int
    name: str
    entry: XZ
    started: float
    points: List[Point] = field(default_factory=list)
    times: List[float] = field(default_factory=list)
    marks: List[Tuple[str, XZ]] = field(default_factory=list)
    came_from: Optional[Visit] = field(default=None, repr=False)  # the room you first entered it from
    came_door: Optional[str] = None  # and that room's door
    door_sure: bool = False  # you were seen going through it, not just near it
    left_at: List[XZ] = field(default_factory=list)  # where you were each time another room was logged
    quarter_turns: int = 0  # manual correction
    chosen_entrance: Optional[str] = None  # manual correction
    entrance: Optional[str] = None
    exit: Optional[str] = None
    placement: Optional[Placement] = None
    pinned: bool = False  # keep the placement: the room was drawn or lined up using it
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    saved: Optional[dict] = None
    placed_by: Optional[tuple] = field(default=None, repr=False)  # what the placement was worked out from

    def headings(self) -> List[float]:
        """The likely direction of entry, then the other one if you walked in at a slant."""
        turn = self.quarter_turns * QUARTER
        for x, z, _ in self.points:
            dx, dz = x - self.entry[0], z - self.entry[1]
            if math.hypot(dx, dz) >= HEADING_DISTANCE:
                angle = math.atan2(dz, dx)
                off = angle - snap(angle)
                first = snap(angle) + turn
                return [first, first + math.copysign(QUARTER, off)] if abs(off) > math.radians(20) else [first]
        return []


class RoomTracker:
    """Every room of the run, each kept once however often you walk in and out of it."""

    def __init__(self, library: RoomLibrary) -> None:
        self.library = library
        self.visits: List[Visit] = []
        self.current: Optional[Visit] = None
        self.position: Optional[XZ] = None
        self._waiting: Optional[Tuple[str, float]] = None
        self._left: Optional[Visit] = None  # the room you were in before this one
        self._switched = 0.0
        self._trail: List[XZ] = []  # everywhere you went this run
        self._trail_times: List[float] = []

    # ---- events

    def enter(self, name: str, when: float) -> Optional[Visit]:
        """The game logged a room. Positions read after `when` belong to it."""
        if name:
            name = self.library.known_name(name)
        if self.position is None:
            self._waiting = (name, when)  # start it once coordinates can be read
            return None
        if name == FIRST_ROOM and self._is_new_run():
            self.end_run()
        previous = self.current
        late: List[Tuple[float, Point]] = []
        if previous is not None:
            while len(previous.points) > 1 and previous.times[-1] > when:
                late.insert(0, (previous.times.pop(), previous.points.pop()))
        at = previous.points[-1][:2] if previous is not None else self.position
        visit = self._known_room(name, at)
        if visit is None:
            visit = Visit(len(self.visits) + 1, name, at, when, came_from=previous)
            self.visits.append(visit)
        if visit is not previous:
            visit.points.append((*at, True))
            visit.times.append(when)
        for t, p in late:
            visit.times.append(t)
            visit.points.append(p)
        if visit is previous:
            return visit
        self.current, self._left, self._switched = visit, previous, when
        if not self._trail:
            self._trail, self._trail_times = [at], [when]
        if previous is not None:
            previous.left_at = (previous.left_at + [at])[-5:]
            self._left_at = at
            self.place(previous)
            self._find_exit()
            self.commit(previous)
        self.place(visit)
        return visit

    def _is_new_run(self) -> bool:
        """The first room was logged: a new run, or just walking back into it?"""
        if self.current is None:
            return False
        points = self.current.points
        for a, b in zip(points, points[1:]):
            if math.dist(a[:2], b[:2]) >= TELEPORT:
                # One misread number also looks like a teleport, but comes straight back.
                if math.dist(a[:2], self.position) >= TELEPORT:
                    return True
                break
        first = next((v for v in self.visits if v.name == FIRST_ROOM), None)
        return first is not None and not self._is_near(first, self.position)

    def _is_near(self, visit: Visit, at: XZ) -> bool:
        room = self.library.get(visit.name)
        if room is not None and room.walls and visit.placement is not None:
            left, top, right, bottom = room.box()
            x, z = visit.placement.to_local(at)
            if left - NEAR <= x <= right + NEAR and top - NEAR <= z <= bottom + NEAR:
                return True
        return any(math.dist(p[:2], at) <= NEAR for p in visit.points)

    def _known_room(self, name: str, at: XZ) -> Optional[Visit]:
        """The room already on the map that this is, or None if it is a new one."""
        closest = lambda v: min(math.dist(p[:2], at) for p in v.points)
        others = [v for v in self.visits if v.name == name and v is not self.current and self._is_near(v, at)]
        if others:
            return min(others, key=closest)
        here = self.current
        if here is None or here.name != name:
            return None
        # The same name twice in a row: an identical room next door, if you were at the far end.
        room = self.library.get(name)
        if room is not None and room.doors and here.placement is not None:
            x = here.placement.to_local(at)
            door = min(room.doors, key=lambda d: distance_to_segment(x, d.a, d.b))
            far_end = door.id != here.entrance and distance_to_segment(x, door.a, door.b) <= DOOR_OPENS
        else:
            far_end = math.dist(here.entry, at) > 25
        return None if far_end else here

    def add_position(self, x: float, z: float, jumped: bool, when: float) -> bool:
        """Returns True if the room's placement or doors changed."""
        self.position = (x, z)
        if self._waiting is not None:
            name, _ = self._waiting
            self._waiting = None
            self.enter(name, when)
            return True
        visit = self.current
        if visit is None:
            return False
        if math.dist(visit.points[-1][:2], (x, z)) > BREAK and when - visit.started < 2 and not visit.pinned:
            visit.entry, visit.came_door, visit.door_sure = (x, z), None, True  # moved there, not walked
            left = self._left
            if left is not None and visit.came_from is left and left.left_at:
                left.left_at, left.exit = left.left_at[:-1], None  # so no door opened there
                self.place(left)
                self.commit(left)
        visit.points.append((x, z, jumped))
        visit.times.append(when)
        self._trail.append((x, z))
        self._trail_times.append(when)
        changed = False
        count = len(visit.points)
        if count % 4 == 0 and self._left is not None and not self._settled(visit) and self._find_exit():
            self.commit(self._left)
            changed = True
        if changed or visit.placement is None or (count <= 60 and count % 5 == 0) or (count <= 1500 and count % 30 == 0):
            before = (visit.placement, visit.entrance)
            self.place(visit)
            changed = changed or before != (visit.placement, visit.entrance)
        return changed

    def _settled(self, visit: Visit) -> bool:
        """Nothing more to learn about which door led here."""
        if visit.came_from is not self._left or visit.door_sure:
            return True
        return len(self._path_after(self._switched, APPROACH + 5)) < len(self._path_after(self._switched, 1e9))

    def _path_after(self, when: float, length: float, before: float = 0.0) -> List[XZ]:
        """Where you went from that moment, up to this many studs."""
        start = bisect_left(self._trail_times, when - before)
        end, gone = start, 0.0
        while end < len(self._trail) and gone <= length:
            if end > start and self._trail_times[end] > when:
                step = math.dist(self._trail[end - 1], self._trail[end])
                if step > BREAK:
                    break
                gone += step
            end += 1
        return self._trail[start:end]

    def add_mark(self, kind: str) -> bool:
        if self.current is None or self.position is None:
            return False
        self.current.marks.append((kind, self.position))
        return True

    def end_run(self) -> None:
        if self.current is not None:
            self.place(self.current)
            self.commit(self.current)
        self.visits, self.current, self._left = [], None, None
        self._trail, self._trail_times = [], []
        self._waiting = None

    # ---- corrections

    def rename(self, visit: Visit, name: str) -> None:
        visit.name, visit.chosen_entrance = self.library.known_name(name.strip()), None
        self._corrected(visit)

    def rotate(self, visit: Visit) -> None:
        visit.quarter_turns = (visit.quarter_turns + 1) % 4
        self._corrected(visit)

    def choose_entrance(self, visit: Visit, door_id: Optional[str]) -> None:
        visit.chosen_entrance = door_id
        self._corrected(visit)

    def align(self, visit: Visit, corner: XZ) -> None:
        """Slide the room so this room-local point is where the player stands."""
        x, z = visit.placement.to_world(corner)
        px, pz = self.position
        visit.placement = replace(visit.placement, x=visit.placement.x + px - x, z=visit.placement.z + pz - z)
        visit.pinned = True
        self.replace_all()

    def pin(self, name: str, pinned: bool = True) -> None:
        for visit in self.visits:
            if visit.name == name:
                visit.pinned = pinned and visit.placement is not None

    def _corrected(self, visit: Visit) -> None:
        visit.pinned, visit.exit = False, None
        self.place(visit)
        for later in self.visits:
            if later.came_from is visit:
                door, sure = self._exit_door(visit, later.entry, later.started)
                later.came_door, later.door_sure = (door.id if door is not None else None), sure
                visit.exit = later.came_door or visit.exit
        self.replace_all()
        for later in self.visits[self.visits.index(visit) :]:
            if later is not self.current:
                self.commit(later)

    def replace_all(self) -> None:
        """Place every room again, after rooms were drawn or their files changed."""
        for visit in self.visits:
            before = visit.came_from
            if before is not None and not visit.door_sure:
                # The door you left through may have been drawn or moved since.
                door, sure = self._exit_door(before, visit.entry, visit.started)
                if door is not None:
                    visit.came_door = before.exit = door.id
                    visit.door_sure = sure
            self.place(visit)

    # ---- where the room sits

    def _way_in(self, visit: Visit) -> Optional[Tuple[XZ, float]]:
        """The doorway into this room and which way it leads, if it belongs to a room that's drawn."""
        before = visit.came_from
        if before is None or before.placement is None or visit.came_door is None:
            return None
        room = self.library.get(before.name)
        door = room.door(visit.came_door) if room is not None else None
        if door is None:
            return None
        nx, nz = room.inward(door)
        heading = math.atan2(-nz, -nx) + before.placement.angle + visit.quarter_turns * QUARTER
        return before.placement.to_world(room.doorway(door)), heading

    def _ways_in(self, visit: Visit) -> List[Tuple[XZ, float, float, float]]:
        """Places the doorway may be, judging by your path: where, which way, and how far from where it was logged.

        Usually the door opens, and its room is logged, about 11 studs before you reach it.
        """
        turn = visit.quarter_turns * QUARTER
        path = self._path_after(visit.started, APPROACH)
        ways = []

        def add(at: XZ, dx: float, dz: float, gap: float) -> None:
            angle = math.atan2(dz, dx)
            ways.append((at, snap(angle) + turn, gap, 0.0))
            off = angle - snap(angle)
            if abs(off) > math.radians(20):
                ways.append((at, snap(angle) + math.copysign(QUARTER, off) + turn, gap, 1.0))

        ahead = 0.0 if visit.door_sure else OPEN_DISTANCE  # sure without a door: you were moved inside
        most = ahead + 5
        last: Optional[XZ] = None
        for i, p in enumerate(path):
            gap = math.dist(p, visit.entry)
            if gap > most or (last is not None and math.dist(p, last) < 1):
                continue
            back = next((q for q in reversed(path[:i]) if math.dist(q, p) >= 3), path[0])
            on = next((q for q in path[i + 1 :] if math.dist(q, p) >= 3), path[-1])
            if math.dist(back, on) >= 3:
                last = p
                add(p, on[0] - back[0], on[1] - back[1], gap)
        if not ways:  # not there yet, so look straight ahead
            before = self._path_after(visit.started, 0.0, APPROACH_BEFORE)
            far = next((p for p in path if math.dist(p, visit.entry) >= 3), None)
            near = next((p for p in reversed(before) if math.dist(p, visit.entry) >= 3), None)
            if far is not None:
                dx, dz = far[0] - visit.entry[0], far[1] - visit.entry[1]
            elif near is not None:
                dx, dz = visit.entry[0] - near[0], visit.entry[1] - near[1]
            else:
                return []
            size = math.hypot(dx, dz)
            at = (visit.entry[0] + dx / size * ahead, visit.entry[1] + dz / size * ahead)
            add(at, dx, dz, ahead)
        return ways

    def place(self, visit: Visit) -> None:
        if visit.pinned:
            visit.entrance = self._nearest_entrance(visit)
            return
        room = self.library.get(visit.name)
        joined = self._way_in(visit)
        shape = repr((room.walls, room.obstacles, [(d.a, d.b, d.flip, d.depth, d.opens) for d in room.doors])) if room else ""
        reason = (visit.name, joined, visit.entry, visit.door_sure, len(visit.points), len(visit.left_at), visit.quarter_turns, visit.chosen_entrance, shape)
        if visit.placement is not None and visit is not self.current and reason == visit.placed_by:
            return
        visit.placement, visit.entrance, visit.placed_by = None, None, reason
        if room is None or not room.doors:
            # Its 0, 0 is where it was logged.
            headings = [joined[1]] if joined is not None else visit.headings()
            if headings:
                visit.placement = Placement.matching((0.0, 0.0), 0.0, visit.entry, headings[0])
            return
        ways = [(*joined, None, 0.0)] if joined is not None else self._ways_in(visit)
        fitter, path, options = Fitter(room), thinned([p[:2] for p in visit.points]), []
        for at, heading, gap, slanted in ways:
            for order, door in enumerate(room.doors):
                nx, nz = room.inward(door)
                # Both rooms use the middle of the shared doorway, so they meet there.
                placement = Placement.matching(room.doorway(door), math.atan2(nz, nx), at, heading)
                local, opened = self._local(placement, path), self._local(placement, visit.left_at)
                unlikely = slanted
                if gap is not None and not visit.door_sure:
                    if door.opens is not None:  # seen before
                        unlikely += abs(gap - door.opens)
                    else:
                        unlikely += min(4.0, 0.4 * abs(gap - OPEN_DISTANCE))
                elif gap is not None:
                    unlikely += 0.4 * gap
                cost = unlikely + float(fitter.cost(local, opened, np.zeros((1, 2)))[0])
                options.append((door.id != visit.chosen_entrance, cost, -door.entered, order, placement, door.id, unlikely))
        options.sort(key=lambda o: o[:4])
        best = None
        for chosen, _, entered, order, placement, door_id, unlikely in options[:4]:
            # Small errors in the doors would add up from room to room, so let your path correct them.
            local, opened = self._local(placement, path), self._local(placement, visit.left_at)
            (mx, mz), cost = fitter.slide(local, opened)
            rank = (chosen, round(cost + unlikely, 2), entered, order)
            if best is None or rank < best[0]:
                x, z = placement.to_world((mx, mz))
                best = (rank, replace(placement, x=x, z=z), door_id)
        if best is not None:
            _, visit.placement, visit.entrance = best

    @staticmethod
    def _local(placement: Placement, points: List[XZ]) -> np.ndarray:
        return np.array([placement.to_local(p) for p in points], float).reshape(-1, 2)

    def _nearest_entrance(self, visit: Visit) -> Optional[str]:
        room = self.library.get(visit.name)
        if room is None or visit.placement is None:
            return None
        joined = self._way_in(visit)
        ways = [(*joined, 0.0, 0.0)] if joined is not None else self._ways_in(visit)
        if not ways:
            return None
        at, heading, *_ = min(ways, key=lambda way: abs(way[2] - OPEN_DISTANCE) + way[3])
        best = None
        for door in room.doors:
            nx, nz = room.inward(door)
            facing = math.cos(math.atan2(nz, nx) + visit.placement.angle - heading)
            gap = math.dist(visit.placement.to_world(room.doorway(door)), at)
            if gap <= ENTRANCE_REACH and facing > -0.5 and (best is None or gap < best[0]):
                best = (gap, door.id)
        return best[1] if best is not None else None

    def passages(self) -> List[Tuple[XZ, XZ, XZ, XZ]]:
        """The gaps in the walls between joined rooms, as four corners each."""
        out = []
        for visit in self.visits:
            before = visit.came_from
            if before is None or before.placement is None or visit.placement is None:
                continue
            rooms = self.library.get(before.name), self.library.get(visit.name)
            if None in rooms:
                continue
            doors = rooms[0].door(visit.came_door), rooms[1].door(visit.entrance)
            if None in doors:
                continue
            a, b = (before.placement.to_world(p) for p in (doors[0].a, doors[0].b))
            c, d = (visit.placement.to_world(p) for p in (doors[1].a, doors[1].b))
            if math.dist(a, c) + math.dist(b, d) > math.dist(a, d) + math.dist(b, c):
                c, d = d, c
            if max(math.dist(a, c), math.dist(b, d)) <= 12:
                out.append((a, b, d, c))
        return out

    def doorway_near(self, at: XZ, besides: Visit) -> Optional[Tuple[XZ, float, str]]:
        """A neighbouring room's doorway at this spot: its middle, width and room name."""
        best = None
        for visit in self.visits:
            room = self.library.get(visit.name)
            if visit is besides or visit.placement is None or room is None:
                continue
            for door in room.doors:
                middle = visit.placement.to_world(room.doorway(door))
                gap = math.dist(middle, at)
                if gap <= DOORWAY_NEAR and (best is None or gap < best[0]):
                    best = (gap, middle, math.dist(door.a, door.b), visit.name)
        return best[1:] if best is not None else None

    # ---- doors

    def _exit_door(self, left: Visit, at: XZ, when: float) -> Tuple[Optional[Door], bool]:
        """The door that led out of a room when the next one was logged, and whether you were seen using it."""
        room = self.library.get(left.name)
        if room is None or left.placement is None:
            return None, False
        path = [left.placement.to_local(p) for p in self._path_after(when, APPROACH, APPROACH_BEFORE)]
        opened = left.placement.to_local(at)
        used, near = [], []
        for door in room.doors:
            doorway = room.doorway(door)
            gap = math.dist(doorway, opened)
            if door.id == left.entrance or gap > APPROACH:
                continue
            step = crossed(path, door, doorway)
            if step is not None:
                used.append((step, door.id, door))
            elif gap <= DOOR_OPENS:
                near.append((gap, door.id, door))
        if used:
            return min(used)[2], True
        return (min(near)[2], False) if near else (None, False)

    def _find_exit(self) -> bool:
        """Returns True if it changed which door is known to lead out of the last room."""
        left, entered = self._left, self.current
        if entered.came_from is left and entered.door_sure and entered.came_door is None:
            return False  # moved by the game, so no door was used
        door, sure = self._exit_door(left, self._left_at, self._switched)
        if door is None:
            return False
        changed = left.exit != door.id
        left.exit = door.id
        if entered.came_from is left and not entered.door_sure:
            changed = changed or entered.came_door != door.id
            entered.came_door, entered.door_sure = door.id, sure
        return changed

    # ---- saving

    def unsaved_room(self, name: str) -> Room:
        """A room without a file, with the paths walked in it this run to draw around."""
        visits = [v for v in self.visits if v.name == name and v is not self.current and v.placement is not None]
        return Room(name, walks=[walk for walk in map(self._walk, visits) if walk is not None])

    def room_saved(self, name: str) -> None:
        """A room was drawn after leaving it: add what those visits taught us."""
        for visit in self.visits:
            if visit.name == name and visit is not self.current:
                self.commit(visit)

    def commit(self, visit: Visit) -> None:
        """Save what a room taught us, replacing anything it saved earlier in this run.

        Only for rooms that have a file. Going into a room never creates one.
        """
        self.library.refresh()
        old, visit.saved = visit.saved, None
        if old is not None and self.library.get(old["name"]) is not None:
            self.library.update(old["name"], lambda room: self._take_back(room, visit.id, old))
        if visit.placement is None or self.library.get(visit.name) is None:
            return
        walk = self._walk(visit)
        spots = [(kind, visit.placement.to_local(at)) for kind, at in visit.marks]
        new = {"name": visit.name, "entrance": visit.entrance, "exit": visit.exit, "spots": []}

        def add(room: Room) -> None:
            if walk is not None:
                room.walks = (room.walks + [walk])[-MAX_WALKS:]
            for door, used in ((room.door(visit.entrance), "entered"), (room.door(visit.exit), "exited")):
                if door is not None:
                    setattr(door, used, getattr(door, used) + 1)
            door = room.door(visit.entrance)
            if door is not None and (visit.pinned or (visit.door_sure and visit.came_door is not None)):
                gap = math.dist(visit.placement.to_world(room.doorway(door)), visit.entry)
                if gap <= DOOR_OPENS:
                    door.opens = round(gap, 1)  # helps when the room before isn't drawn
            for kind, at in spots:
                group = room.safe_spots if kind == "Locker" else room.marks
                if not any(s.label == kind and math.dist(s.at, at) < 3 for s in group):
                    spot = Spot((round(at[0], 2), round(at[1], 2)), kind)
                    group.append(spot)
                    new["spots"].append(spot)

        self.library.update(visit.name, add)
        visit.saved = new

    @staticmethod
    def _take_back(room: Room, visit_id: str, old: dict) -> None:
        room.walks = [w for w in room.walks if w.id != visit_id]
        for door, used in ((room.door(old["entrance"]), "entered"), (room.door(old["exit"]), "exited")):
            if door is not None:
                setattr(door, used, max(0, getattr(door, used) - 1))
        for spot in old["spots"]:
            for group in (room.safe_spots, room.marks):
                if spot in group:
                    group.remove(spot)

    @staticmethod
    def _walk(visit: Visit) -> Optional[Walk]:
        lines: List[List[XZ]] = []
        for x, z, jumped in visit.points:
            p = visit.placement.to_local((x, z))
            p = (round(p[0], 2), round(p[1], 2))
            if not lines or jumped or math.dist(p, lines[-1][-1]) > BREAK:
                lines.append([p])
            elif math.dist(p, lines[-1][-1]) >= MIN_SPACING:
                lines[-1].append(p)
        kept: List[List[XZ]] = []
        for line in lines:
            # After dying, the path carries on at the start of the next run, far outside this room.
            if len(line) > 1 and (not kept or min(math.dist(line[0], p) for k in kept for p in k) < TELEPORT):
                kept.append(line)
        lines = kept
        return Walk(visit.id, lines) if sum(map(len, lines)) >= MIN_WALK_POINTS else None
