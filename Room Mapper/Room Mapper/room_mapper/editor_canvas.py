"""The drawing area of the room editor."""

from __future__ import annotations

import math
from copy import deepcopy
from typing import List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QWidget

from room_mapper.library import XZ, Door, Room, Spot
from room_mapper.map_canvas import DARK, DOOR, TAPE, draw_player, draw_room, draw_square, draw_touches, draw_walk, walk_path
from room_mapper.shapes import (
    BODY_GAP,
    Touch,
    back_at_start,
    distance_to_segment,
    door_at,
    doors_onto_walls,
    extended,
    is_obstacle,
    mirror,
    outline,
    replace_walls,
    set_doorway,
    set_width,
    straightened,
)

TOOLS = {
    "Select": "Drag a point to move it. Delete removes the item. With a door selected, type its width or press F to flip it. "
    "To line the room up, click a corner, stand on it in Roblox and press Ctrl+Shift+P.",
    "Wall": "Easiest in Roblox: walk into each wall once, in order, and press F6. For slanted or curved walls, press F5 at each bend. "
    "Or click a corner here, type a length and press Enter. Tab sets the angle. Right-click finishes.",
    "Obstacle": "Click or type each corner, like a wall. Right-click closes the shape.",
    "Box": "Click a corner, then click the opposite one, or type width, Tab, height, Enter.",
    "Door": "Easiest in Roblox: stand in the doorway and press F7. Or click both sides of the doorway, or click one side and type the width. The arrow points into the room.",
    "Path": "Click to place linked nodes. Click a node to join it. Right-click ends the path.",
    "Safe spot": "Click where you're safe.",
    "Measure": "Click two points to measure between them. Nothing is drawn.",
    "Erase": "Click an item to remove it.",
}
PICK = 10  # pixels
WALK_SNAP = 1.5  # studs
Item = Tuple[str, object]  # kind, index or node id


class EditorCanvas(QWidget):
    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(400, 300)
        self.room = Room("")
        self.tool = "Select"
        self.snap = True
        self.safe_label = "Locker"
        self._point: Optional[Tuple[Item, int]] = None  # the exact point that was selected
        self._typed = ["", ""]  # length and angle, or width and height
        self._field = 0
        self._walking = False  # measuring to the player instead of the mouse
        self.player: Optional[XZ] = None
        self.trail = None  # (path, transform) of the walk in progress
        self.selected: Optional[Item] = None
        self._center, self._scale = (0.0, 0.0), 8.0
        self._fitted = False
        self.draft: List[XZ] = []
        self.touches: List[Touch] = []  # made in the game
        self.mirrored = False  # since the last save
        self.door_width = 8.0
        self._mouse: XZ = (0.0, 0.0)
        self._last_node: Optional[int] = None
        self._drag = None  # (item, point index) being moved
        self._pan = None  # (start pixel, start center, moved)
        self._undo: List[dict] = []
        self._redo: List[dict] = []

    def load(self, room: Room) -> None:
        self.room = deepcopy(room)
        self._undo, self._redo, self.selected = [], [], None
        self.cancel()
        self.fit()

    def set_tool(self, tool: str) -> None:
        self.finish()
        self.tool, self.selected = tool, None
        self.setCursor(Qt.CursorShape.ArrowCursor if tool in ("Select", "Erase") else Qt.CursorShape.CrossCursor)
        self.update()

    # ---- view

    def fit(self) -> None:
        box = self.room.box() or (-30.0, -30.0, 30.0, 30.0)
        left, top, right, bottom = box
        self._center = ((left + right) / 2, (top + bottom) / 2)
        self._scale = max(1.0, min(20.0, self.width() / (right - left + 20), self.height() / (bottom - top + 20)))
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._fitted and self.isVisible():
            self._fitted = True
            self.fit()

    def _view(self) -> QTransform:
        x, z = self._center
        return (
            QTransform().translate(self.width() / 2, self.height() / 2).scale(self._scale, self._scale).translate(-x, -z)
        )

    def _studs(self, pixel: QPointF) -> XZ:
        return (
            (pixel.x() - self.width() / 2) / self._scale + self._center[0],
            (pixel.y() - self.height() / 2) / self._scale + self._center[1],
        )

    def wheelEvent(self, event) -> None:
        before = self._studs(event.position())
        self._scale = max(1.0, min(60.0, self._scale * (1.15 if event.angleDelta().y() > 0 else 1 / 1.15)))
        after = self._studs(event.position())
        self._center = (self._center[0] + before[0] - after[0], self._center[1] + before[1] - after[1])
        self.update()

    # ---- finding things

    def _handles(self) -> List[Tuple[Item, int, XZ]]:
        """Every point that can be dragged."""
        r, out = self.room, []
        for i, d in enumerate(r.doors):
            out += [(("door", i), 0, d.a), (("door", i), 1, d.b)]
        out += [(("node", n), 0, at) for n, at in r.nodes.items()]
        for kind, spots in (("safe", r.safe_spots), ("mark", r.marks)):
            out += [((kind, i), 0, s.at) for i, s in enumerate(spots)]
        for kind, lines in (("wall", r.walls), ("obstacle", r.obstacles)):
            out += [((kind, i), j, p) for i, line in enumerate(lines) for j, p in enumerate(line)]
        return out

    def _handle_at(self, at: XZ) -> Optional[Tuple[Item, int, XZ]]:
        best = min(self._handles(), key=lambda h: math.dist(h[2], at), default=None)
        return best if best is not None and math.dist(best[2], at) * self._scale <= PICK else None

    def _item_at(self, at: XZ) -> Optional[Item]:
        handle = self._handle_at(at)
        if handle is not None:
            return handle[0]
        r, near = self.room, []
        near += [(distance_to_segment(at, d.a, d.b), ("door", i)) for i, d in enumerate(r.doors)]
        near += [(distance_to_segment(at, r.nodes[a], r.nodes[b]), ("link", i)) for i, (a, b) in enumerate(r.links)]
        for i, line in enumerate(r.walls):
            near.append((min(distance_to_segment(at, a, b) for a, b in zip(line, line[1:])), ("wall", i)))
        for i, shape in enumerate(r.obstacles):
            gap = min(distance_to_segment(at, a, b) for a, b in zip(shape, shape[1:] + shape[:1]))
            if QPolygonF([QPointF(*p) for p in shape]).containsPoint(QPointF(*at), Qt.FillRule.OddEvenFill):
                gap = min(gap, PICK / 2 / self._scale)
            near.append((gap, ("obstacle", i)))
        best = min(near, key=lambda n: n[0], default=None)
        return best[1] if best is not None and best[0] * self._scale <= PICK else None

    def _snapped(self, at: XZ, shift: bool, start: Optional[XZ] = None) -> XZ:
        """Line up with nearby corners first, then Shift angles, then the 1-stud grid."""
        corners = [p for item, _, p in self._handles() if self._drag is None or item != self._drag[0]] + self.draft[:1]
        near = min(corners, key=lambda p: math.dist(p, at), default=None)
        if self.snap and not shift and near is not None and math.dist(near, at) * self._scale <= PICK:
            return near
        if shift and start is not None:
            angle = round(math.atan2(at[1] - start[1], at[0] - start[0]) / (math.pi / 4)) * (math.pi / 4)
            length = math.dist(at, start)
            length = round(length) if self.snap else length
            return (round(start[0] + length * math.cos(angle), 2), round(start[1] + length * math.sin(angle), 2))
        digits = 0 if self.snap else 2
        return (float(round(at[0], digits)), float(round(at[1], digits)))

    # ---- changing things

    def _record(self) -> None:
        self._undo.append(self.room.layout())
        del self._undo[:-200]
        self._redo = []

    def _changed(self) -> None:
        self.changed.emit()
        self.update()

    def undo(self) -> None:
        if self.touches:
            self.touches.pop()
            self.update()
        elif self.draft:
            self.draft.pop()
            self._typed, self._field = ["", ""], 0
            self.update()
        elif self._undo:
            self._step(self._undo, self._redo)

    def redo(self) -> None:
        if self._redo:
            self._step(self._redo, self._undo)

    def _step(self, source: List[dict], target: List[dict]) -> None:
        target.append(self.room.layout())
        self.room.set_layout(source.pop())
        self.selected = self._last_node = None
        self._changed()

    def cancel(self) -> None:
        self.draft, self.touches, self._last_node, self._drag = [], [], None, None
        self._typed, self._field, self._walking = ["", ""], 0, False
        self.update()

    def finish(self) -> None:
        if self.touches:
            self.finish_touches()
            return
        points = [p for i, p in enumerate(self.draft) if i == 0 or p != self.draft[i - 1]]
        if self.tool == "Wall" and len(points) >= 2:
            self._record()
            self.room.walls.append(points)
            self._changed()
        elif self.tool == "Obstacle":
            if len(points) > 1 and points[0] == points[-1]:
                points.pop()
            if len(points) >= 3:
                self._record()
                self.room.obstacles.append(points)
                self._changed()
        self.cancel()

    def remove(self, item: Item) -> None:
        kind, key = item
        r = self.room
        self._record()
        if kind == "node":
            del r.nodes[key]
            r.links = [link for link in r.links if key not in link]
        else:
            lists = {"door": r.doors, "safe": r.safe_spots, "mark": r.marks, "wall": r.walls,
                     "obstacle": r.obstacles, "link": r.links}
            del lists[kind][key]
        self.selected = self._last_node = None
        self._changed()

    def _move(self, item: Item, index: int, to: XZ) -> None:
        kind, key = item
        r = self.room
        if kind == "door":
            door = r.doors[key]
            if to != (door.b if index == 0 else door.a):
                setattr(door, "ab"[index], to)
                door.depth = 0.0  # no longer where you stood
        elif kind == "node":
            r.nodes[key] = to
        elif kind in ("safe", "mark"):
            (r.safe_spots if kind == "safe" else r.marks)[key].at = to
        else:
            (r.walls if kind == "wall" else r.obstacles)[key][index] = to

    def _add_node(self, at: XZ) -> None:
        r = self.room
        existing = next((n for n, p in r.nodes.items() if math.dist(p, at) * self._scale <= PICK), None)
        if existing is not None and self._last_node in (None, existing):
            self._last_node = existing
            return
        self._record()
        node = existing
        if node is None:
            node = max(r.nodes, default=0) + 1
            r.nodes[node] = at
        if self._last_node is not None:
            link = (self._last_node, node)
            if link not in r.links and link[::-1] not in r.links:
                r.links.append(link)
        self._last_node = node
        self._changed()

    def _add_door(self, a: XZ, b: XZ) -> None:
        used = {d.id for d in self.room.doors}
        letters = [chr(65 + i) for i in range(26)] + [f"D{i}" for i in range(1, 1000)]
        self._record()
        self.room.doors.append(Door(next(i for i in letters if i not in used), a, b))
        self._changed()

    def _place(self, at: XZ) -> None:
        """Add the next corner for the current tool."""
        self._typed, self._field = ["", ""], 0
        if self.tool in ("Wall", "Obstacle"):
            closing = len(self.draft) >= 3 and at == self.draft[0]
            self.draft.append(at)
            if closing:
                self.finish()
        elif self.tool in ("Box", "Door", "Measure"):
            if len(self.draft) != 1:
                self.draft = [at]
            elif self.tool == "Measure":
                self.draft.append(at)
            else:
                (ax, az), (bx, bz) = self.draft[0], at
                if self.tool == "Door" and math.dist(self.draft[0], at) >= 1:
                    self.draft = []
                    self._add_door((ax, az), at)
                elif self.tool == "Box" and ax != bx and az != bz:
                    self.draft = []
                    self._record()
                    self.room.obstacles.append([(ax, az), (bx, az), (bx, bz), (ax, bz)])
                    self._changed()
        elif self.tool == "Path":
            self._add_node(at)
        elif self.tool == "Safe spot":
            self._record()
            self.room.safe_spots.append(Spot(at, self.safe_label.strip() or "Safe"))
            self._changed()
        self.update()

    # ---- typed sizes

    def _number(self, field: int) -> Optional[float]:
        try:
            value = float(self._typed[field])
        except ValueError:
            return None
        is_angle = field == 1 and self.tool != "Box"
        return value if is_angle or 0 < value <= 10000 else None

    def _target(self) -> XZ:
        """Where the next corner would go: the mouse or player, adjusted by typed sizes."""
        aim = self.player if self._walking and self.player is not None else self._mouse
        first, second = self._number(0), self._number(1)
        if not self.draft or (first is None and second is None):
            return aim
        x, z = self.draft[-1]
        dx, dz = aim[0] - x, aim[1] - z
        if self.tool == "Box":
            across = dx if first is None else math.copysign(first, dx)
            down = dz if second is None else math.copysign(second, dz)
            return (round(x + across, 2), round(z + down, 2))
        length = math.hypot(dx, dz) if first is None else first
        if second is None:
            second = math.degrees(math.atan2(-dz, dx))
            straight = round(second / 45) * 45
            second = straight if abs(second - straight) <= 7 else round(second)
        turn = math.radians(second)
        return (round(x + length * math.cos(turn), 2), round(z - length * math.sin(turn), 2))

    def _type(self, key: int, text: str) -> bool:
        """Handle a key while a line is started. Returns False if it isn't a size."""
        if key == Qt.Key.Key_Tab:
            self._field = 1 - self._field
        elif key == Qt.Key.Key_Backspace:
            self._typed[self._field] = self._typed[self._field][:-1]
        elif text and text in "0123456789.,-" and len(self._typed[self._field]) < 8:
            self._typed[self._field] += text.replace(",", ".")
        else:
            return False
        self.update()
        return True

    def focusNextPrevChild(self, forward: bool) -> bool:
        return False if self.draft else super().focusNextPrevChild(forward)  # Tab switches length and angle

    # ---- touching walls in the game

    def touch_wall(self, at: XZ, axis: int, bend: bool = False) -> str:
        """The player walked into a wall, or stands at a bend between slanted or curved walls."""
        if self.draft:
            self.finish()
        if back_at_start(self.touches, at):
            return self.finish_touches()
        if self.touches and math.dist(self.touches[-1].at, at) < 1:
            return f"{len(self.touches)} is already marked here."
        if len(self.touches) >= 3 and math.dist(self.touches[0].at, at) < 2:
            return f"That's wall 1, but {len(self.touches)} straight walls can't close a room. One was missed or doubled."
        self.touches.append(Touch(*at, bend, axis))
        self.update()
        n, count = len(self.touches), "Bend" if bend else "Wall"
        if n == 1:
            return f"{count} 1. Go to the next one along."
        if bend and not self.touches[-2].bend:
            return f"Bend {n}. Press F5 again at the next bend or the end of the slant."
        can_close = n >= 3 if any(t.bend for t in self.touches) else n >= 4 and n % 2 == 0
        return f"{count} {n}." + (" Go back to 1 and press again to finish." if can_close else "")

    def touched_shape(self, closed: bool = False) -> Tuple[List[XZ], List[int]]:
        gap = -BODY_GAP if self.tool == "Obstacle" or self._inside else BODY_GAP
        return outline(self.touches, closed, gap)

    @property
    def _inside(self) -> bool:
        return is_obstacle(self.room, self.touches)

    def finish_touches(self) -> str:
        shape, bad = self.touched_shape(closed=True)
        count = len(self.touches)
        closed = len(shape) > 3 and shape[0] == shape[-1]
        obstacle = self.tool == "Obstacle" or self._inside
        if len(shape) < 2:
            self.cancel()
            return "Not enough walls to make a shape."
        self._record()
        what = "Walls"
        if closed and obstacle:
            self.room.obstacles.append(shape[:-1])
            what = "Obstacle"
        elif closed:
            replace_walls(self.room, shape)
        else:
            self.room.walls.append(extended(shape, self.room.walls))
            doors_onto_walls(self.room, keep_doorways=True)
        self.cancel()
        self._changed()
        if bad:
            return f"{what} drawn, but number {bad[0] + 1} doesn't fit. One may be missing or doubled. F8 undoes it."
        return f"{what} drawn from {count} presses." + ("" if closed else " It isn't a closed shape.")

    def door_here(self, at: XZ, axis: int, width: Optional[float] = None, joins: str = "") -> str:
        """The player is standing in a doorway. width, joins: from the room on the other side, if drawn."""
        a, b = door_at(self.room.walls, at, width or self.door_width, axis)
        door = min(self.room.doors, key=lambda d: math.dist(d.middle, at), default=None)
        done = f" and joined to {joins}" if joins else ""
        if door is None or math.dist(door.middle, at) > 6:
            self._add_door(a, b)
            door, text = self.room.doors[-1], "added"
        else:
            self._record()
            door.a, door.b, text = a, b, "moved here"
        if self.room.walls:
            set_doorway(self.room, door, at)
        self._changed()
        return f"Door {door.id} {text}{done}."

    def straighten(self) -> None:
        if self.room.walls:
            self._record()
            self.room.walls = straightened(self.room.walls)
            doors_onto_walls(self.room)
            self._changed()

    def mirror(self) -> None:
        if self.room.drawn_points():
            self._record()
            mirror(self.room)
            self.mirrored = True
            self._changed()

    def _selected_door(self) -> Optional[Door]:
        if self.tool == "Select" and self.selected is not None and self.selected[0] == "door":
            return self.room.doors[self.selected[1]]
        return None

    # ---- drawing by walking

    def selected_point(self) -> Optional[XZ]:
        if self._point is None or self._point[0] != self.selected:
            return None
        return next((at for item, i, at in self._handles() if (item, i) == self._point), None)

    def place_here(self, at: XZ) -> str:
        """Use the player's position as a click. Returns what to tell them."""
        if self.tool == "Erase":
            return "Pick a drawing tool in the editor first."
        at = (round(at[0], 1), round(at[1], 1))
        last = self.draft[-1] if self.draft and not (self.tool == "Measure" and len(self.draft) == 2) else None
        if self.snap:
            at = self._straightened(at, last)
        self._walking, self._mouse = True, at
        self._place(at)
        if last is not None:
            return f"{self.tool}: {math.dist(last, at):.1f} studs"
        return f"{self.tool}: placed"

    def _straightened(self, at: XZ, last: Optional[XZ]) -> XZ:
        """Join corners you are standing on, and square up lines that are nearly straight."""
        if len(self.draft) >= 3 and self.tool in ("Wall", "Obstacle") and math.dist(at, self.draft[0]) <= WALK_SNAP:
            return self.draft[0]
        if self.tool in ("Wall", "Obstacle", "Door"):
            near = min((h[2] for h in self._handles()), key=lambda p: math.dist(p, at), default=None)
            if near is not None and near != last and math.dist(near, at) <= WALK_SNAP:
                return near
        if last is not None and self.tool != "Box":
            dx, dz = abs(at[0] - last[0]), abs(at[1] - last[1])
            if min(dx, dz) <= WALK_SNAP and min(dx, dz) <= 0.18 * max(dx, dz):  # within about 10 degrees
                return (last[0], at[1]) if dx < dz else (at[0], last[1])
        return at

    # ---- mouse and keyboard

    def mousePressEvent(self, event) -> None:
        if event.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            self._pan = (event.position(), self._center, False)
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        raw = self._studs(event.position())
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        at = self._snapped(raw, shift, self.draft[-1] if self.draft else None)
        if self.tool == "Select":
            handle = self._handle_at(raw)
            self.selected = handle[0] if handle else self._item_at(raw)
            self._point = handle[:2] if handle else None
            self._typed, self._field = ["", ""], 0
            if handle:
                self._record()
                self._drag = (handle[0], handle[1])
        elif self.tool == "Erase":
            item = self._item_at(raw)
            if item is not None:
                self.remove(item)
        else:
            self._mouse, self._walking = at, False
            self._place(self._target())
        self._mouse = at
        self.update()

    def mouseMoveEvent(self, event) -> None:
        self._walking = False
        if self._pan is not None:
            start, center, _ = self._pan
            delta = event.position() - start
            if delta.manhattanLength() > 5:
                self._pan = (start, center, True)
                self._center = (center[0] - delta.x() / self._scale, center[1] - delta.y() / self._scale)
                self.update()
            return
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        start_at = self.draft[-1] if self.draft else None
        self._mouse = self._snapped(self._studs(event.position()), shift, start_at)
        if self._drag is not None:
            self._move(*self._drag, self._mouse)
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._pan is not None and event.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            moved = self._pan[2]
            self._pan = None
            if not moved and event.button() == Qt.MouseButton.RightButton:
                self.finish()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._drag is not None:
            self._drag = None
            if self._undo and self._undo[-1] == self.room.layout():
                self._undo.pop()  # only a click, nothing moved
            else:
                self._changed()
        elif self.tool in ("Box", "Door", "Measure") and len(self.draft) == 1:
            if math.dist(self.draft[0], self._mouse) >= 1:  # dragged instead of clicked twice
                self._place(self._mouse)
        self.update()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        door = self._selected_door()
        if door is not None and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._number(0) is not None:
            self._record()
            self.door_width = self._number(0)  # the next doors probably match
            set_width(door, self.door_width)
            self._typed = ["", ""]
            self._changed()
        elif door is not None and (any(self._typed) or key != Qt.Key.Key_Backspace) and key != Qt.Key.Key_Tab and self._type(key, event.text()):
            pass
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.draft and (self._number(0) is not None or self._number(1) is not None):
                self._place(self._target())
            else:
                self.finish()
        elif key == Qt.Key.Key_Escape:
            if any(self._typed):
                self._typed, self._field = ["", ""], 0
                self.update()
            else:
                self.cancel()
        elif self.draft and self._type(key, event.text()):
            pass
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.selected is not None:
            self.remove(self.selected)
        elif key == Qt.Key.Key_F and self.selected is not None and self.selected[0] == "door":
            self._record()
            door = self.room.doors[self.selected[1]]
            door.flip = not door.flip
            self._changed()
        else:
            super().keyPressEvent(event)

    # ---- drawing

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), DARK.background)
        view = self._view()
        at = lambda xz: view.map(QPointF(*xz))
        self._grid(p, at)
        draw_walk(p, walk_path(self.room), view, DARK.saved)
        if self.trail is not None:
            path, to_room = self.trail
            draw_walk(p, path, to_room * view, DARK.walked)
        p.setFont(QFont("Segoe UI", 9))
        draw_room(p, self.room, view, DARK.ink)

        p.setPen(QPen(QColor(DOOR), 1.5))
        for door in self.room.doors:  # arrow pointing into the room
            nx, nz = self.room.inward(door)
            middle, tip = at(door.middle), QPointF(nx, nz) * 16
            p.drawLine(middle, middle + tip)
            draw_square(p, middle + tip, 2)
        p.setBrush(DARK.background)
        for item, i, point in self._handles() if self.tool == "Select" else []:
            chosen = (item, i) == self._point if self._point else item == self.selected
            p.setPen(QPen(QColor(TAPE if chosen else "#9AA3AF"), 2 if chosen else 1))
            draw_square(p, at(point), 4)

        if self.tool == "Select" and self.selected is not None:
            self._sizes(p, at)
        p.setPen(QPen(QColor(TAPE), 2, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        target = self._target()
        draw_touches(p, view, [(t.at, t.bend) for t in self.touches], self.touched_shape()[0])
        p.setPen(QPen(QColor(TAPE), 2, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.tool == "Measure" and len(self.draft) == 2:
            p.drawLine(at(self.draft[0]), at(self.draft[1]))
            self._label(p, at(self.draft[1]), f"{math.dist(*self.draft):.2f} studs")
        elif self.draft:
            (x, z), (tx, tz) = self.draft[-1], target
            if self.tool == "Box":
                p.drawPolygon(QPolygonF([at((x, z)), at((tx, z)), at(target), at((x, tz))]))
                sizes = (("Width", abs(tx - x), ""), ("Height", abs(tz - z), ""))
            else:
                p.drawPolyline(QPolygonF([at(q) for q in self.draft + [target]]))
                angle = math.degrees(math.atan2(z - tz, tx - x)) % 360
                sizes = (("Length", math.dist((x, z), target), ""), ("Angle", angle, "°"))
            text = []
            for i, (name, value, unit) in enumerate(sizes):
                typed = self._typed[i] + ("|" if any(self._typed) and i == self._field else "")
                text.append(f"{name} {typed or format(value, '.1f')}{unit}")
            self._label(p, at(target), "    ".join(text))
        elif self._last_node in self.room.nodes:
            p.drawLine(at(self.room.nodes[self._last_node]), at(target))
        if self.player is not None:
            draw_player(p, at(self.player))
        p.setPen(QColor("#9AA3AF"))
        p.drawText(10, self.height() - 10, f"x {self._mouse[0]:g}, z {self._mouse[1]:g}")

    def _sizes(self, p: QPainter, at) -> None:
        """Lengths of the selected wall, obstacle or door."""
        kind, key = self.selected
        lines = {
            "wall": lambda: self.room.walls[key],
            "obstacle": lambda: self.room.obstacles[key] + self.room.obstacles[key][:1],
            "door": lambda: [self.room.doors[key].a, self.room.doors[key].b],
        }
        points = lines[kind]() if kind in lines else []
        if kind == "door" and any(self._typed):
            self._label(p, at(self.room.doors[key].middle), f"Width {self._typed[0]}|")
            return
        for a, b in zip(points, points[1:]):
            self._label(p, (at(a) + at(b)) / 2, f"{math.dist(a, b):.1f}")

    def _label(self, p: QPainter, at: QPointF, text: str) -> None:
        size = p.fontMetrics().size(0, text)
        box = QRectF(at.x() + 12, at.y() - size.height() - 10, size.width() + 10, size.height() + 4)
        p.save()
        p.setPen(QPen(QColor("#4B515A"), 1))
        p.setBrush(DARK.background)
        p.drawRect(box)
        p.setPen(DARK.ink)
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()

    def _grid(self, p: QPainter, at) -> None:
        step = next(s for s in (1, 5, 10, 50, 100) if s * self._scale >= 14 or s == 100)
        left, top = self._studs(QPointF(0, 0))
        right, bottom = self._studs(QPointF(self.width(), self.height()))
        for vertical, low, high in ((True, left, right), (False, top, bottom)):
            for i in range(math.floor(low / step), math.ceil(high / step) + 1):
                p.setPen(QPen(QColor("#23262B" if i % 5 else "#30343B"), 1))
                v = i * step
                p.drawLine(at((v, top)), at((v, bottom))) if vertical else p.drawLine(at((left, v)), at((right, v)))
