"""Exact room shapes from a few quick measurements."""

from __future__ import annotations

import itertools
import math
from typing import List, NamedTuple, Optional, Sequence, Tuple

from room_mapper.library import XZ, Door, Room

BODY_GAP = 0.5  # studs from the middle of your character to a wall you walk straight into
SAME_WALL = 1.6  # studs between two touches that still count as one wall
BACK_AT_START = 6.0  # studs from the first touch that finish the shape
SAME_BEND = 2.5  # the same, when the shape began at a bend
SLANT = 0.22  # about 12 degrees; flatter than this is treated as square
DOOR_REACH = 6.0  # studs a door may be moved to sit on a wall
REACH_WALL = 12.0  # studs a loose end is extended to meet another wall

# A wall's axis: 0 runs along x (so its z is fixed), 1 runs along z (so its x is fixed).


class Touch(NamedTuple):
    """One press in the game: anywhere along a straight wall, or a bend between slanted or curved walls."""

    x: float
    z: float
    bend: bool = False
    axis: int = 0  # for straight walls: a guess from the way the player walked into it

    @property
    def at(self) -> XZ:
        return (self.x, self.z)


class Line(NamedTuple):
    a: XZ
    b: XZ
    touches: Tuple[int, ...]  # which presses it came from
    axis: int  # 0, 1, or 2 for slanted


def distance_to_segment(p: XZ, a: XZ, b: XZ) -> float:
    dx, dz = b[0] - a[0], b[1] - a[1]
    size = dx * dx + dz * dz
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dz) / size)) if size else 0.0
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dz)


def _cross(u: XZ, v: XZ) -> float:
    return u[0] * v[1] - u[1] * v[0]


def _way(line: Line) -> XZ:
    dx, dz = line.b[0] - line.a[0], line.b[1] - line.a[1]
    size = math.hypot(dx, dz) or 1.0
    return dx / size, dz / size


def _meet(first: Line, second: Line) -> Optional[XZ]:
    """Where two lines cross, however far they need extending. None if nearly parallel."""
    u, v = _way(first), _way(second)
    turn = _cross(u, v)
    if abs(turn) < 0.15:
        return None
    t = _cross((second.a[0] - first.a[0], second.a[1] - first.a[1]), v) / turn
    return (first.a[0] + t * u[0], first.a[1] + t * u[1])


def _area(points: Sequence[XZ]) -> float:
    return sum(_cross(a, b) for a, b in zip(points, list(points[1:]) + [points[0]])) / 2


def _runs(touches: Sequence[Touch]) -> List[List[int]]:
    """Presses grouped into stretches of straight walls and stretches of bends."""
    return [[i for i, _ in group] for _, group in itertools.groupby(enumerate(touches), key=lambda t: t[1].bend)]


def _lines(touches: Sequence[Touch], axes: Sequence[int], closed: bool) -> List[Line]:
    """axes: the first axis of each straight stretch. After that, every wall turns 90 degrees."""
    out, straight = [], iter(axes)
    for run in _runs(touches):
        if touches[run[0]].bend:
            out += [Line(touches[i].at, touches[j].at, (i, j), 2) for i, j in zip(run, run[1:])]
            if closed and len(run) == len(touches):
                out.append(Line(touches[run[-1]].at, touches[run[0]].at, (run[-1], run[0]), 2))
            continue
        axis = next(straight)
        for n, i in enumerate(run):
            x, z = touches[i].at
            kind = (axis + n) % 2
            out.append(Line((x, z), (x + 1, z) if kind == 0 else (x, z + 1), (i,), kind))
    return out


def _join(first: Line, second: Line) -> Optional[XZ]:
    if first.axis == second.axis == 2 and first.touches[-1] == second.touches[0]:
        return second.a  # pressed exactly at this bend
    return _meet(first, second)


def _score(touches: Sequence[Touch], lines: List[Line], closed: bool) -> Tuple[List[Optional[XZ]], List[int], int]:
    """Corners after each line, presses that don't fit, and how many guessed axes disagree."""
    n = len(lines)
    corners = [_join(lines[i], lines[(i + 1) % n]) for i in range(n if closed else n - 1)]
    bad = set()
    for i, line in enumerate(lines):
        before = corners[i - 1] if closed or i else None
        after = corners[i] if i < len(corners) else None
        if line.axis == 2:
            for corner, end, touch in ((before, line.a, line.touches[0]), (after, line.b, line.touches[-1])):
                if corner is not None and math.dist(corner, end) > 8:
                    bad.add(touch)
        elif before is not None and after is not None:
            low, high = sorted((before[line.axis], after[line.axis]))
            if not low - 1.5 <= line.a[line.axis] <= high + 1.5:
                bad.add(line.touches[0])
    for i in range(len(corners)):
        if corners[i] is None and 2 not in (lines[i].axis, lines[(i + 1) % n].axis):
            bad.add(lines[(i + 1) % n].touches[0])
    wrong_guess = sum(line.axis != touches[line.touches[0]].axis for line in lines if line.axis != 2)
    return corners, sorted(bad), wrong_guess


def outline(touches: Sequence[Touch], closed: bool, gap: float = BODY_GAP) -> Tuple[List[XZ], List[int]]:
    """The shape made by the presses, and which of them look wrong.

    gap: how far the real walls are beyond the presses; negative when going around an obstacle.
    """
    touches = [Touch(*t) for t in touches]
    order = list(range(len(touches)))
    if closed and any(t.bend for t in touches) and not all(t.bend for t in touches):
        # Start at the beginning of a stretch, so none is split across the ends.
        turn = next(i for i in order if touches[i].bend != touches[i - 1].bend)
        order = order[turn:] + order[:turn]
        touches = [touches[i] for i in order]
    lonely = {run[0] for run in _runs(touches) if len(run) == 1 and touches[run[0]].bend}  # half a slanted wall
    straight = [run for run in _runs(touches) if not touches[run[0]].bend]
    if closed and not any(t.bend for t in touches):
        closed = len(touches) >= 4 and len(touches) % 2 == 0
    best = None
    choices = itertools.product((0, 1), repeat=len(straight)) if len(straight) <= 7 else [[touches[r[0]].axis for r in straight]]
    for axes in choices:
        lines = _lines(touches, axes, closed)
        if len(lines) < (3 if closed else 1):
            continue
        corners, bad, guess = _score(touches, lines, closed)
        if best is None or (len(bad), guess) < best[0]:
            best = ((len(bad), guess), lines, corners, bad)
    if best is None or (len(touches) < 2):
        return [], []
    _, lines, corners, bad = best
    corners = [c if c is not None else (lines[i].b if lines[i].axis == 2 else lines[(i + 1) % len(lines)].a) for i, c in enumerate(corners)]
    base = corners if closed else [lines[0].a] + corners + [lines[-1].b if lines[-1].axis == 2 else lines[-1].a]
    area = _area(base)
    side = 0 if abs(area) < 0.5 else 1 if area > 0 else -1

    # Walking along the shape in order, move every line outwards by the gap.
    ends = list(zip([corners[-1]] + corners[:-1], corners)) if closed else list(zip(base, base[1:]))
    moved, normals = [], []
    for line, (a, b) in zip(lines, ends):
        u = _way(Line(a, b, (), 2))
        nx, nz = u[1] * side * gap, -u[0] * side * gap
        normals.append((nx, nz))
        moved.append(line._replace(a=(line.a[0] + nx, line.a[1] + nz), b=(line.b[0] + nx, line.b[1] + nz)))
    out = []
    for i, corner in enumerate(corners):
        j = (i + 1) % len(lines)
        at = _meet(moved[i], moved[j])
        if at is None or math.dist(at, corner) > 4 * abs(gap) + 0.01:  # nearly in line, as on a curve
            at = (corner[0] + (normals[i][0] + normals[j][0]) / 2, corner[1] + (normals[i][1] + normals[j][1]) / 2)
        out.append(at)
    if closed:
        out.append(out[0])
    else:
        out = [moved[0].a] + out + [moved[-1].b if moved[-1].axis == 2 else moved[-1].a]
    shape = [(round(x, 2) + 0.0, round(z, 2) + 0.0) for x, z in out]
    return shape, sorted(order[i] for i in set(bad) | lonely)


def back_at_start(touches: Sequence[Touch], at: XZ) -> bool:
    if len(touches) < 3:
        return False
    first, gap = touches[0], math.dist(touches[0].at, at)
    if first.bend:
        return gap <= SAME_BEND
    if not any(t.bend for t in touches) and (len(touches) < 4 or len(touches) % 2):
        return False
    return gap <= BACK_AT_START and min(abs(first.x - at[0]), abs(first.z - at[1])) <= SAME_WALL


def contains(shape: Sequence[XZ], at: XZ) -> bool:
    inside = False
    for a, b in zip(shape, list(shape[1:]) + [shape[0]]):
        if (a[1] > at[1]) != (b[1] > at[1]) and at[0] < (b[0] - a[0]) * (at[1] - a[1]) / (b[1] - a[1]) + a[0]:
            inside = not inside
    return inside


def is_obstacle(room: Room, touches: Sequence[Touch]) -> bool:
    """True for a shape standing inside the room, rather than the room's walls being redrawn."""
    size = lambda points: math.prod(max(p[i] for p in points) - min(p[i] for p in points) for i in (0, 1))
    for wall in room.walls:
        if not touches or len(wall) < 4 or wall[0] != wall[-1] or not all(contains(wall, t.at) for t in touches):
            continue
        gaps = sorted(min(distance_to_segment(t.at, a, b) for a, b in zip(wall, wall[1:])) for t in touches)
        if gaps[len(gaps) // 2] > 2.5 and size([t.at for t in touches]) < size(wall) / 2:
            return True
    return False


def extended(shape: List[XZ], walls: Sequence[Sequence[XZ]]) -> List[XZ]:
    """Lengthen the loose ends of a line until they meet the walls ahead of them."""
    def end(a: XZ, b: XZ) -> XZ:
        size = math.dist(a, b)
        if not size:
            return b
        ray = Line(a, b, (), 2)
        hits = []
        for wall in walls:
            for c, d in zip(wall, wall[1:]):
                at = _meet(ray, Line(c, d, (), 2)) if c != d else None
                if at is not None and distance_to_segment(at, c, d) < 0.05:
                    along = ((at[0] - b[0]) * (b[0] - a[0]) + (at[1] - b[1]) * (b[1] - a[1])) / size
                    if -1 <= along <= REACH_WALL:
                        hits.append((along, (round(at[0], 2), round(at[1], 2))))
        return min(hits)[1] if hits else b

    return [end(shape[1], shape[0])] + shape[1:-1] + [end(shape[-2], shape[-1])]


def straightened(walls: Sequence[Sequence[XZ]]) -> List[List[XZ]]:
    """Square up hand-drawn walls. Slanted walls stay slanted."""
    points = sorted({p for line in walls for p in line})
    group = {(p, i): (p, i) for p in points for i in (0, 1)}

    def find(key):
        while group[key] != key:
            key = group[key]
        return key

    for line in walls:
        for a, b in zip(line, line[1:]):
            dx, dz = abs(a[0] - b[0]), abs(a[1] - b[1])
            if dz <= SLANT * dx:
                group[find((a, 1))] = find((b, 1))
            elif dx <= SLANT * dz:
                group[find((a, 0))] = find((b, 0))
    members = {}
    for key in group:
        members.setdefault(find(key), []).append(key[0][key[1]])
    level = lambda p, i: round(sum(members[find((p, i))]) / len(members[find((p, i))]), 2)
    return [[(level(p, 0), level(p, 1)) for p in line] for line in walls]


def mirror(room: Room) -> None:
    """Swap left and right, for rooms that were drawn the wrong way round."""
    if room.box() is None or not room.drawn_points():
        return
    left, _, right, _ = room.box()
    swap = lambda p: (round(left + right - p[0], 2) + 0.0, p[1])
    inward = {d.id: room.inward(d) for d in room.doors}
    room.walls = [[swap(p) for p in line] for line in room.walls]
    room.obstacles = [[swap(p) for p in line] for line in room.obstacles]
    room.nodes = {n: swap(p) for n, p in room.nodes.items()}
    for spot in room.safe_spots + room.marks:
        spot.at = swap(spot.at)
    for door in room.doors:
        door.a, door.b = swap(door.a), swap(door.b)
    for door in room.doors:
        (x, z), (nx, nz) = inward[door.id], room.inward(door)
        if -x * nx + z * nz < 0:
            door.flip = not door.flip


# ---- doors


def nearest_wall(walls: Sequence[Sequence[XZ]], at: XZ) -> Optional[Tuple[float, XZ, XZ]]:
    sides = [(distance_to_segment(at, a, b), a, b) for line in walls for a, b in zip(line, line[1:]) if a != b]
    return min(sides, default=None)


def door_at(walls: Sequence[Sequence[XZ]], at: XZ, width: float, axis: int) -> Tuple[XZ, XZ]:
    """Both sides of a door centred here, sitting exactly on the nearest wall."""
    near = nearest_wall(walls, at)
    if near is None or near[0] > DOOR_REACH:
        a, b = ((at[0] - 1, at[1]), (at[0] + 1, at[1])) if axis == 0 else ((at[0], at[1] - 1), (at[0], at[1] + 1))
        size, t = 2.0, 1.0
    else:
        _, a, b = near
        size = math.dist(a, b)
        width = min(width, size)
        t = ((at[0] - a[0]) * (b[0] - a[0]) + (at[1] - a[1]) * (b[1] - a[1])) / size
        t = max(width / 2, min(size - width / 2, t))
    ux, uz = (b[0] - a[0]) / size, (b[1] - a[1]) / size
    side = lambda d: (round(a[0] + ux * (t + d), 2), round(a[1] + uz * (t + d), 2))
    return side(-width / 2), side(width / 2)


def set_doorway(room: Room, door: Door, at: XZ) -> None:
    """Remember how far beyond the wall the middle of the doorway is."""
    nx, nz = room.inward(door)
    x, z = door.middle
    door.depth = round(max(0.0, min(DOOR_REACH, (x - at[0]) * nx + (z - at[1]) * nz)), 2)


def doors_onto_walls(room: Room, keep_doorways: bool = False) -> None:
    """Move doors onto the nearest wall. keep_doorways: they were placed by standing in them."""
    for door in room.doors:
        near = nearest_wall(room.walls, door.middle)
        if near is None or near[0] > DOOR_REACH:
            continue
        (ax, az), (bx, bz) = door.a, door.b
        inward, doorway = room.inward(door), room.doorway(door)
        axis = 0 if abs(bx - ax) > abs(bz - az) else 1
        door.a, door.b = door_at(room.walls, door.middle, round(math.dist(door.a, door.b), 1), axis)
        after = room.inward(door)
        if inward[0] * after[0] + inward[1] * after[1] < -0.5:
            door.flip = not door.flip
        if keep_doorways:
            set_doorway(room, door, doorway)


def replace_walls(room: Room, shape: List[XZ]) -> int:
    """Add a closed outline, taking out older attempts at the same walls. Returns how many went."""
    gap = lambda p: min(distance_to_segment(p, a, b) for a, b in zip(shape, shape[1:]))
    keep = [line for line in room.walls if any(gap(p) > DOOR_REACH for p in line)]
    gone = len(room.walls) - len(keep)
    room.walls = keep + [shape]
    doors_onto_walls(room, keep_doorways=True)
    return gone


def set_width(door: Door, width: float) -> None:
    (x, z), size = door.middle, math.dist(door.a, door.b)
    ux, uz = (door.b[0] - door.a[0]) / size, (door.b[1] - door.a[1]) / size
    door.a = (round(x - ux * width / 2, 2), round(z - uz * width / 2, 2))
    door.b = (round(x + ux * width / 2, 2), round(z + uz * width / 2, 2))
