"""The small map that floats over Roblox."""

from __future__ import annotations

import math
import time
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF, QTransform

from room_mapper.library import XZ, Room
from room_mapper.map_canvas import (
    DOOR,
    ENTRANCE,
    EXIT,
    MARKS,
    NODE,
    SAFE,
    MapCanvas,
    MapModel,
    draw_player,
    draw_tape,
    draw_touches,
    draw_walk,
)
from room_mapper.tracker import BREAK

PANEL = QColor(16, 18, 22, 215)
BORDER = QColor(255, 255, 255, 70)
BAR = QColor(8, 9, 12, 225)
TEXT = QColor("#F2F4F7")
FAINT = QColor("#9AA3AF")
FLOOR = QColor("#3A4350")
WALL = QColor("#F2F4F7")
OTHER_FLOOR = QColor("#252B34")  # rooms you aren't in
OTHER_WALL = QColor("#7C8694")
BLOCK = QColor("#6B7480")
TRAIL = QColor("#6CB0F5")
OLD_TRAIL = QColor("#6B7280")

BAR_HEIGHT = 24
CATCH_UP = 14.0  # how quickly the dot glides to a new position; higher is quicker
FRAME_MS = 16


class Overlay(MapCanvas):
    """The map floating over Roblox. Clicks pass through unless it is being moved."""

    def __init__(self, model: MapModel, rect: tuple) -> None:
        super().__init__(model)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Room Mapper overlay")
        self.moving = False
        self.debug = False  # shows the trail, names and coordinates
        self._grab = None
        self._shown: Optional[XZ] = None  # where the dot is drawn, gliding between readings
        self._shown_at = 0.0
        self._frame = QTimer(self)
        self._frame.setSingleShot(True)
        self._frame.setInterval(FRAME_MS)
        self._frame.timeout.connect(self.update)
        self._apply_flags()
        self.setGeometry(*rect)

    # ---- drawing

    def _glide(self) -> Optional[XZ]:
        """Positions are read about 12 times a second. Move smoothly between them."""
        target, now = self.model.player, time.perf_counter()
        step, self._shown_at = min(0.025, now - self._shown_at), now
        if target is None or self._shown is None or math.dist(self._shown, target) > BREAK:
            self._shown = target
        elif self._shown != target:
            part = 1 - math.exp(-CATCH_UP * step)
            x, z = self._shown
            self._shown = (x + (target[0] - x) * part, z + (target[1] - z) * part)
            if math.dist(self._shown, target) < 0.02:
                self._shown = target
            else:
                self._frame.start()
        return self._shown

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(QFont("Segoe UI", 9))
        player = self._glide()
        p.fillRect(self.rect(), PANEL)
        p.save()
        p.setClipRect(self.rect().adjusted(0, BAR_HEIGHT, 0, 0))
        p.translate(0, BAR_HEIGHT / 2)
        self._draw_map(p, self._to_screen(player), player)
        p.restore()
        self._draw_frame(p)

    def _draw_map(self, p: QPainter, view: QTransform, player: Optional[XZ]) -> None:
        model = self.model
        rooms = model.placed_rooms()
        rooms.sort(key=lambda r: r[2] is model.current)  # the one you're in goes on top
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(OTHER_FLOOR)
        for corners in model.passages:
            p.drawPolygon(QPolygonF([view.map(QPointF(*q)) for q in corners]))
        for room, transform, visit in rooms:
            self._draw_floor(p, room, transform * view, visit is model.current)
        if self.debug:
            if model.saved is not None:
                draw_walk(p, model.saved[0], model.saved[1] * view, OLD_TRAIL)
            for visit in model.visits:
                draw_walk(p, model.path(visit), view, TRAIL)
        for room, transform, visit in rooms:
            self._draw_walls(p, room, transform * view, visit is model.current, visit.entrance, visit.exit)
        for visit in model.visits:
            if visit.saved is None:  # saved marks are drawn as part of the room
                for kind, at in visit.marks:
                    self._draw_spot(p, view.map(QPointF(*at)), MARKS.get(kind, "#FFFFFF"), kind)
        draw_touches(p, view, model.touches, model.shape)
        if player is not None:
            if model.tape:
                points = [view.map(QPointF(*q)) for q in model.tape + [player]]
                draw_tape(p, points, math.dist(model.tape[-1], player), TEXT)
            draw_player(p, view.map(QPointF(*player)))

    @staticmethod
    def _draw_floor(p: QPainter, room: Room, to_screen: QTransform, here: bool) -> None:
        shape = lambda points: QPolygonF([to_screen.map(QPointF(*q)) for q in points])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(FLOOR if here else OTHER_FLOOR)
        for wall in room.walls:
            if len(wall) > 3 and wall[0] == wall[-1]:
                p.drawPolygon(shape(wall))
        for door in room.doors:
            if door.depth:  # the way through to the next room
                nx, nz = room.inward(door)
                out = lambda q: (q[0] - nx * door.depth, q[1] - nz * door.depth)
                p.drawPolygon(shape([door.a, door.b, out(door.b), out(door.a)]))
        p.setBrush(BLOCK if here else OTHER_WALL.darker(170))
        for obstacle in room.obstacles:
            p.drawPolygon(shape(obstacle))

    def _draw_walls(
        self, p: QPainter, room: Room, to_screen: QTransform, here: bool, entrance: Optional[str], exit_: Optional[str]
    ) -> None:
        at = lambda q: to_screen.map(QPointF(*q))
        pen = lambda color, width: QPen(
            QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin
        )
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen(WALL if here else OTHER_WALL, 2.5 if here else 1.5))
        for wall in room.walls:
            p.drawPolyline(QPolygonF([at(q) for q in wall]))
        if here:
            p.setPen(QPen(QColor(NODE), 1.5, Qt.PenStyle.DashLine))
            for a, b in room.links:
                p.drawLine(at(room.nodes[a]), at(room.nodes[b]))
        for door in room.doors:
            color = QColor(ENTRANCE if door.id == entrance else EXIT if door.id == exit_ else DOOR)
            p.setPen(pen(color if here else color.darker(140), 5 if here else 4))
            p.drawLine(at(door.a), at(door.b))
        if here or self.debug:
            for spot in room.safe_spots:
                self._draw_spot(p, at(spot.at), SAFE, spot.label)
            for spot in room.marks:
                self._draw_spot(p, at(spot.at), MARKS.get(spot.label, "#FFFFFF"), spot.label)

    def _draw_spot(self, p: QPainter, at: QPointF, color: str, label: str) -> None:
        p.setPen(QPen(QColor(16, 18, 22), 1.5))
        p.setBrush(QColor(color))
        p.drawRect(QRectF(at.x() - 4, at.y() - 4, 8, 8))
        if self.debug or self.zoom >= 5:
            p.setPen(TEXT)
            p.drawText(at + QPointF(8, 4), label)

    def _draw_frame(self, p: QPainter) -> None:
        """The room's name along the top, messages along the bottom, and a thin border."""
        model, wide, high = self.model, self.width(), self.height()
        bar = QRectF(0, 0, wide, BAR_HEIGHT)
        p.fillRect(bar, BAR)
        middle = Qt.AlignmentFlag.AlignVCenter
        visit = model.current
        title, note = "Waiting for coordinates" if model.player is None else "Waiting for a room", ""
        if visit is not None:
            title = visit.name or f"Room {visit.number}"
            room = model.rooms.get(visit.name)
            note = "" if room is not None and room.walls else "not drawn yet"
        if self.debug and model.player is not None:
            note = f"{model.player[0]:.1f}, {model.player[1]:.1f}"
        space = p.fontMetrics().horizontalAdvance(note) + 12 if note else 0
        p.setPen(FAINT)
        p.drawText(bar.adjusted(8, 0, -8, 0), middle | Qt.AlignmentFlag.AlignRight, note)
        p.setPen(TEXT)
        title = p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, int(wide - 16 - space))
        p.drawText(bar.adjusted(8, 0, -8, 0), middle | Qt.AlignmentFlag.AlignLeft, title)

        text = "Drag to move, corner to resize, scroll to zoom" if self.moving else model.message
        if text:
            flags = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft
            size = p.fontMetrics().boundingRect(0, 0, wide - 16, high, flags, text)
            strip = QRectF(0, high - size.height() - 10, wide, size.height() + 10)
            p.fillRect(strip, BAR)
            p.setPen(TEXT)
            p.drawText(strip.adjusted(8, 5, -8, -5), flags, text)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#FACC15") if self.moving else BORDER, 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if self.moving:
            p.drawText(self.rect().adjusted(0, 0, -6, -4), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom, "◢")

    # ---- moving it

    def _apply_flags(self) -> None:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        if not self.moving:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)

    def set_moving(self, moving: bool) -> None:
        visible, rect = self.isVisible(), self.geometry()
        self.moving = moving
        self._apply_flags()
        self.setGeometry(rect)
        self.setVisible(visible)

    def mousePressEvent(self, event) -> None:
        pos = event.position().toPoint()
        resizing = pos.x() > self.width() - 24 and pos.y() > self.height() - 24
        self._grab = (resizing, event.globalPosition().toPoint() - self.pos())

    def mouseMoveEvent(self, event) -> None:
        if self._grab is None:
            return
        resizing, offset = self._grab
        if resizing:
            pos = event.position().toPoint()
            self.resize(max(160, pos.x() + 6), max(160, pos.y() + 6))
        else:
            self.move(event.globalPosition().toPoint() - offset)

    def mouseReleaseEvent(self, _event) -> None:
        self._grab = None
