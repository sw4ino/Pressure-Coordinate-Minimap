"""Draws rooms and the path you walked, for the main map and editor."""

from __future__ import annotations

import math
import time
from typing import Dict, List, NamedTuple, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QWidget

from room_mapper.library import XZ, Room
from room_mapper.tracker import BREAK, Placement, Visit

MARKS = {"Locker": "#4ADE80", "Item": "#FACC15", "Locked door": "#60A5FA", "Danger": "#F87171"}

OBSTACLE = "#909090"
NODE = "#B883E8"
SAFE = "#3FB950"
DOOR = "#4C9BEF"
ENTRANCE = "#3FB950"
EXIT = "#F0913A"
TAPE = "#F0473C"


class Theme(NamedTuple):
    background: QColor
    ink: QColor  # walls and text
    walked: QColor
    saved: QColor  # earlier walks


DARK = Theme(QColor("#1B1D21"), QColor("#E6E8EB"), QColor("#5AA2EE"), QColor("#565D67"))

MARGIN = 12.0  # studs around the map when everything is shown


def placement_transform(placement: Placement) -> QTransform:
    """Room-local studs to game studs."""
    ox, oz = placement.to_world((0.0, 0.0))
    ax, az = placement.to_world((1.0, 0.0))
    bx, bz = placement.to_world((0.0, 1.0))
    return QTransform(ax - ox, az - oz, bx - ox, bz - oz, ox, oz)


def walk_path(room: Room) -> QPainterPath:
    path = QPainterPath()
    for walk in room.walks:
        for line in walk.lines:
            path.moveTo(*line[0])
            for p in line[1:]:
                path.lineTo(*p)
    return path


def draw_walk(p: QPainter, path: QPainterPath, transform: QTransform, color: QColor) -> None:
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.BevelJoin))
    p.drawPath(transform.map(path))


def draw_square(p: QPainter, at: QPointF, half: float) -> None:
    p.drawRect(QRectF(at.x() - half, at.y() - half, half * 2, half * 2))


def draw_spot(p: QPainter, at: QPointF, color: str, label: str, ink: QColor) -> None:
    p.setPen(QPen(ink, 1))
    p.setBrush(QColor(color))
    p.drawRect(QRectF(at.x() - 4.5, at.y() - 4.5, 9, 9))
    p.setPen(ink)
    p.drawText(at + QPointF(8, 4), label)


def draw_room(
    p: QPainter, room: Room, to_screen: QTransform, ink: QColor, entrance: Optional[str] = None, exit_: Optional[str] = None
) -> None:
    at = lambda xz: to_screen.map(QPointF(*xz))
    line = lambda points: QPolygonF([at(q) for q in points])
    solid_pen = lambda color, width: QPen(
        QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin
    )
    fill = QColor(OBSTACLE)
    fill.setAlpha(90)
    p.setPen(solid_pen(OBSTACLE, 1.5))
    p.setBrush(fill)
    for shape in room.obstacles:
        p.drawPolygon(line(shape))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(solid_pen(ink, 2))
    for wall in room.walls:
        p.drawPolyline(line(wall))
    p.setPen(QPen(QColor(NODE), 1.5, Qt.PenStyle.DashLine))
    for a, b in room.links:
        p.drawLine(at(room.nodes[a]), at(room.nodes[b]))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(NODE))
    for node in room.nodes.values():
        draw_square(p, at(node), 3)
    for door in room.doors:
        color, label = DOOR, door.id
        if door.id == entrance:
            color, label = ENTRANCE, f"{door.id} entrance"
        elif door.id == exit_:
            color, label = EXIT, f"{door.id} exit"
        if door.depth:  # the way through the wall, up to where the next room takes over
            nx, nz = room.inward(door)
            through = lambda q: at((q[0] - nx * door.depth, q[1] - nz * door.depth))
            p.setPen(solid_pen(color, 1.5))
            p.drawLine(at(door.a), through(door.a))
            p.drawLine(at(door.b), through(door.b))
        p.setPen(solid_pen(color, 5))
        p.drawLine(at(door.a), at(door.b))
        p.drawText(at(door.middle) + QPointF(8, -8), label)
    for spot in room.safe_spots:
        draw_spot(p, at(spot.at), SAFE, spot.label, ink)
    for spot in room.marks:
        draw_spot(p, at(spot.at), MARKS.get(spot.label, "#FFFFFF"), spot.label, ink)


def draw_player(p: QPainter, at: QPointF) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    for color, radius in ((QColor(0, 0, 0, 70), 8.0), (QColor("#FFFFFF"), 6.5), (QColor(TAPE), 4.5)):
        p.setBrush(color)
        p.drawEllipse(at, radius, radius)


def draw_tape(p: QPainter, points: List[QPointF], studs: float, ink: QColor) -> None:
    """Points placed so far, then a line to where you are with its length."""
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(TAPE), 2, Qt.PenStyle.DashLine))
    p.drawPolyline(QPolygonF(points))
    p.setPen(ink)
    p.drawText(points[-1] + QPointF(12, -10), f"{studs:.1f} studs")


def draw_touches(p: QPainter, view: QTransform, touches: List[Tuple[XZ, bool]], shape: List[XZ]) -> None:
    p.setPen(QPen(QColor(TAPE), 2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(QPolygonF([view.map(QPointF(*q)) for q in shape]))
    p.setBrush(QColor(TAPE))
    for i, (touch, bend) in enumerate(touches, start=1):
        at = view.map(QPointF(*touch))
        draw_square(p, at, 4 if bend else 2)
        p.drawText(at + QPointF(6, -6), str(i))


class MapModel:
    """What both the main map and the overlay draw."""

    def __init__(self) -> None:
        self.player: Optional[XZ] = None
        self.visits: List[Visit] = []
        self.current: Optional[Visit] = None
        self.passages: List[Tuple[XZ, XZ, XZ, XZ]] = []  # between joined rooms
        self.rooms: Dict[str, Room] = {}
        self.saved: Optional[Tuple[QPainterPath, QTransform]] = None
        self.tape: List[XZ] = []  # corners placed by walking, not finished yet
        self.shape: List[XZ] = []  # walls touched so far
        self.touches: List[Tuple[XZ, bool]] = []  # and whether each is a bend
        self._message, self._message_until = "", 0.0
        self._paths: Dict[str, Tuple[QPainterPath, int]] = {}

    @property
    def message(self) -> str:
        return self._message if time.monotonic() < self._message_until else ""

    def say(self, text: str, seconds: float = 4.0) -> None:
        self._message, self._message_until = text, time.monotonic() + seconds

    def update(self, visits: List[Visit], current: Optional[Visit], rooms: Dict[str, Room], passages=()) -> None:
        """Call when rooms, placements or files change, not for every step walked."""
        self.visits, self.current, self.rooms, self.passages = visits, current, rooms, list(passages)
        self._paths = {v.id: self._paths[v.id] for v in visits if v.id in self._paths}
        room = rooms.get(current.name) if current else None
        self.saved = None
        if room is not None and current.placement is not None:
            self.saved = (walk_path(room), placement_transform(current.placement))

    def path(self, visit: Visit) -> QPainterPath:
        path, done = self._paths.get(visit.id, (None, 0))
        if path is None or done > len(visit.points):
            path, done = QPainterPath(), 0
        for i in range(done, len(visit.points)):
            x, z, jumped = visit.points[i]
            if i == 0 or jumped or math.dist((x, z), visit.points[i - 1][:2]) > BREAK:
                path.moveTo(x, z)
                path.lineTo(x + 0.01, z)  # so a single point still shows
            else:
                path.lineTo(x, z)
        self._paths[visit.id] = (path, len(visit.points))
        return path

    def placed_rooms(self) -> List[Tuple[Room, QTransform, Visit]]:
        return [
            (self.rooms[v.name], placement_transform(v.placement), v)
            for v in self.visits
            if v.placement is not None and v.name in self.rooms
        ]

    def bounds(self) -> QRectF:
        box = QRectF()
        for visit in self.visits:
            box = box.united(self.path(visit).boundingRect())
        for room, transform, _ in self.placed_rooms():
            size = room.box()
            if size is not None:
                left, top, right, bottom = size
                box = box.united(transform.mapRect(QRectF(left, top, right - left, bottom - top)))
        return box


class MapCanvas(QWidget):
    zoom_changed = Signal(float)

    def __init__(self, model: MapModel, parent=None) -> None:
        super().__init__(parent)
        self.model = model
        self.follow = True
        self.zoom = 5.0
        self.theme = DARK
        self.setMinimumSize(160, 160)

    def wheelEvent(self, event) -> None:
        step = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.zoom_changed.emit(max(0.5, min(30.0, self.zoom * step)))

    def _to_screen(self, player: Optional[XZ]) -> QTransform:
        x, z = player or (0.0, 0.0)
        scale = self.zoom
        if not self.follow or player is None:
            box = self.model.bounds()
            if not box.isNull():
                x, z = box.center().x(), box.center().y()
                pad = MARGIN
                scale = min(self.width() / (box.width() + pad), self.height() / (box.height() + pad), 12.0)
        return QTransform().translate(self.width() / 2, self.height() / 2).scale(scale, scale).translate(-x, -z)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = self.theme.ink
        p.fillRect(self.rect(), self.theme.background)
        view = self._to_screen(self.model.player)
        if self.model.saved is not None:
            path, transform = self.model.saved
            draw_walk(p, path, transform * view, self.theme.saved)
        for visit in self.model.visits:
            draw_walk(p, self.model.path(visit), view, self.theme.walked)

        p.setFont(QFont("Segoe UI", 9))
        p.setPen(QPen(ink, 1))
        for a, b, d, c in self.model.passages:
            p.drawLine(view.map(QPointF(*a)), view.map(QPointF(*c)))
            p.drawLine(view.map(QPointF(*b)), view.map(QPointF(*d)))
        for room, transform, visit in self.model.placed_rooms():
            draw_room(p, room, transform * view, ink, visit.entrance, visit.exit)
        for visit in self.model.visits:
            if visit.saved is None:  # saved marks are drawn as part of the room
                for kind, at in visit.marks:
                    draw_spot(p, view.map(QPointF(*at)), MARKS.get(kind, "#FFFFFF"), kind, ink)
            p.setPen(ink)
            room = self.model.rooms.get(visit.name)
            at = view.map(QPointF(*visit.entry)) + QPointF(8, 14)
            if room is not None and visit.placement is not None and room.drawn_points():
                left, top, right, bottom = room.box()
                at = view.map(QPointF(*visit.placement.to_world(((left + right) / 2, (top + bottom) / 2))))
            p.drawText(at, visit.name or f"Room {visit.number}")
        draw_touches(p, view, self.model.touches, self.model.shape)
        if self.model.player is not None:
            if self.model.tape:
                points = [view.map(QPointF(*q)) for q in self.model.tape + [self.model.player]]
                draw_tape(p, points, math.dist(self.model.tape[-1], self.model.player), ink)
            draw_player(p, view.map(QPointF(*self.model.player)))
        else:
            p.setPen(ink)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Waiting for coordinates")
        if self.model.message:
            p.setPen(ink)
            p.drawText(self.rect().adjusted(8, 8, -8, -8), Qt.AlignmentFlag.AlignBottom | Qt.TextFlag.TextWordWrap, self.model.message)
