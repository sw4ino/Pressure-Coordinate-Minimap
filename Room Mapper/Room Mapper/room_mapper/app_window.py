"""Main window."""

from __future__ import annotations

import math
import os
import time
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from room_mapper.editor import EditorWindow
from room_mapper.hotkeys import Hotkeys
from room_mapper.importer import ImportResult, import_rooms
from room_mapper.library import RoomLibrary
from room_mapper.log_watcher import LogWatcher
from room_mapper.map_canvas import MARKS, MapCanvas, MapModel, placement_transform
from room_mapper.minimap import Overlay
from room_mapper.reader import PositionReader
from room_mapper.settings import APP_DIR, Settings
from room_mapper.tracker import RoomTracker, Visit
from third_party.coordinate_trail.region_selector import RegionSelectorOverlay

CREDIT = (
    "Room Mapper reads the screen using code from\n"
    "Roblox Coordinate Trail by BlackwellArchitecture,\n"
    "used with permission:\n\n"
    "- Reading text from screenshots\n"
    "- Understanding and cleaning up coordinates\n"
    "- Finding the Roblox window\n"
    "- The screen area picker\n\n"
    "https://github.com/BlackwellArchitecture/Roblox-Coordinate-Trail"
)
SHORTCUTS = (
    "These work while you're in Roblox.\n\n"
    "F6\tStraight wall: walk into it and press, once per wall, in order\n"
    "F5\tBend: press at each end of a slanted wall, or along a curve\n"
    "F7\tAdd or move a door where you're standing\n"
    "F8\tUndo the last wall or door\n\n"
    "Ctrl+Shift+P\tPlace a point where you're standing\n"
    "Ctrl+Shift+E\tEnd the line you're drawing\n"
    "Ctrl+Shift+1 to 4\tMark a locker, item, locked door or danger\n"
    "Ctrl+Shift+M\tShow or hide the minimap\n"
    "Ctrl+Shift+L\tMove, resize or zoom the minimap\n"
    "Ctrl+Shift+D\tDebug: show your trail on the minimap\n"
    "Ctrl+Shift+N\tStart a room yourself"
)


class AppWindow(QMainWindow):
    def __init__(self, data_dir: Path = APP_DIR, log: Optional[LogWatcher] = None) -> None:
        super().__init__()
        self._settings_path = data_dir / "settings.json"
        self._settings = Settings.load(self._settings_path)
        self._library = RoomLibrary(data_dir / "rooms")
        self._library_seen = self._library.version
        self._tracker = RoomTracker(self._library)
        self._model = MapModel()
        self._picker: Optional[RegionSelectorOverlay] = None
        self._hotkeys: Optional[Hotkeys] = None

        self.setWindowTitle("Room Mapper")
        self.setAcceptDrops(True)
        self.resize(900, 600)
        self._map = MapCanvas(self._model)
        self._overlay = Overlay(self._model, self._settings.overlay_rect)
        self._editor = EditorWindow(self._library, self._tracker.unsaved_room)
        self._reader = PositionReader(self._settings.region, self)
        self._build()
        self._map.zoom_changed.connect(self._set_zoom)
        self._overlay.zoom_changed.connect(self._set_minimap_zoom)
        self._set_zoom(self._settings.zoom)
        self._set_minimap_zoom(self._settings.minimap_zoom)
        self._set_debug(self._settings.debug)
        self._set_follow(self._settings.follow)

        self._editor.saved.connect(self._editor_saved)
        self._editor.shown_changed.connect(self._update_model)
        self._reader.position.connect(self._on_position)
        self._reader.status.connect(self._status.setText)

        self._log = log or LogWatcher()
        self._log_timer = QTimer(self)
        self._log_timer.setInterval(200)
        self._log_timer.timeout.connect(self._check_log)
        self._file_timer = QTimer(self)
        self._file_timer.setInterval(1500)
        self._file_timer.timeout.connect(self._check_files)

    # ---- layout

    def _build(self) -> None:
        bar = self.menuBar()
        files = bar.addMenu("&File")
        files.addAction("Import Rooms...", self._import)
        files.addAction("Open Rooms Folder", lambda: os.startfile(self._library.folder))
        files.addSeparator()
        files.addAction("Exit", self.close)
        room = bar.addMenu("&Room")
        room.aboutToShow.connect(lambda: self._fill_room_menu(room))
        mark = bar.addMenu("&Mark")
        for kind in MARKS:
            mark.addAction(kind, lambda k=kind: self._add_mark(k))
        view = bar.addMenu("&View")
        self._overlay_box = self._check(view, "Minimap", self._settings.overlay_on, self._set_overlay)
        self._move_box = self._check(view, "Move Minimap", False, self._overlay.set_moving)
        self._debug_box = self._check(view, "Debug (Trail on Minimap)", self._settings.debug, self._set_debug)
        self._check(view, "Follow Me", self._settings.follow, self._set_follow)
        self._pause_box = self._check(view, "Pause", False, lambda on: self._reader.set_paused(on))
        about = bar.addMenu("&Help")
        about.addAction("Shortcuts", lambda: QMessageBox.information(self, "Shortcuts", SHORTCUTS))
        about.addAction("Credits", lambda: QMessageBox.information(self, "Credits", CREDIT))

        side = QWidget()
        side.setFixedWidth(230)
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 0, 0)
        self._status = QLabel("Starting")
        self._status.setWordWrap(True)
        col.addWidget(self._status)
        for text, action in (
            ("Pick Coordinates Area", self._pick_area),
            ("Open Editor", self._open_editor),
            ("Import Rooms", self._import),
        ):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, a=action: a())
            col.addWidget(button)
        drop = QLabel("You can also drop room files, zips or folders on this window.")
        drop.setWordWrap(True)
        col.addWidget(drop)
        col.addSpacing(8)
        col.addWidget(QLabel("Rooms this run (right-click to correct)"))
        self._list = QListWidget()
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._list_menu)
        self._list.itemDoubleClicked.connect(lambda _: self._open_editor())
        col.addWidget(self._list, 1)

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.addWidget(side)
        layout.addWidget(self._map, 1)
        self.setCentralWidget(root)
        self.statusBar()

    @staticmethod
    def _check(menu: QMenu, text: str, on: bool, action):
        item = menu.addAction(text)
        item.setCheckable(True)
        item.setChecked(on)
        item.toggled.connect(action)
        return item

    def _list_menu(self, at) -> None:
        if self._list.itemAt(at) is not None:
            menu = QMenu(self)
            self._fill_room_menu(menu)
            menu.exec(self._list.mapToGlobal(at))

    def _fill_room_menu(self, menu: QMenu) -> None:
        menu.clear()
        visit = self._selected()
        corrections = [menu.addAction("Rename...", self._rename), menu.addAction("Rotate 90°", self._rotate)]
        doors = menu.addMenu("Entrance")
        room = self._library.get(visit.name) if visit is not None else None
        for text, door_id in [("Automatic", None)] + [(f"Door {d.id}", d.id) for d in (room.doors if room else [])]:
            item = doors.addAction(text, lambda d=door_id: self._choose_entrance(d))
            item.setCheckable(True)
            item.setChecked(visit is not None and visit.chosen_entrance == door_id)
        for action in corrections + [doors.menuAction()]:
            action.setEnabled(visit is not None)
        menu.addSeparator()
        menu.addAction("Start Room Myself", self._enter_unnamed)
        menu.addAction("New Run", self._new_run)

    # ---- start and stop

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._hotkeys is not None:
            return
        actions = [
            ("F6", self._touch_wall),
            ("F7", self._door_here),
            ("F8", self._undo_drawing),
            ("F5", self._touch_bend),
            ("P", self._place_point),
            ("E", self._end_line),
            ("N", self._enter_unnamed),
            ("M", self._overlay_box.toggle),
            ("L", self._move_box.toggle),
            ("D", self._debug_box.toggle),
        ] + [(str(i), lambda k=kind: self._add_mark(k)) for i, kind in enumerate(MARKS, start=1)]
        self._hotkeys = Hotkeys(int(self.winId()), actions)
        QApplication.instance().installNativeEventFilter(self._hotkeys)
        self._overlay.setVisible(self._settings.overlay_on)
        self._refresh()
        self._show_problems()
        if self._hotkeys.unavailable:
            self.statusBar().showMessage("Already used by another program: " + ", ".join(self._hotkeys.unavailable))
        self._reader.start()
        self._log_timer.start()
        self._file_timer.start()

    def closeEvent(self, event) -> None:
        if self._editor.isVisible() and not self._editor.close():
            event.ignore()
            return
        self._log_timer.stop()
        self._file_timer.stop()
        self._reader.stop()
        if self._hotkeys is not None:
            QApplication.instance().removeNativeEventFilter(self._hotkeys)
            self._hotkeys.release()
        self._tracker.end_run()
        self._settings.overlay_rect = self._overlay.geometry().getRect()
        self._settings.save(self._settings_path)
        self._overlay.close()
        super().closeEvent(event)

    # ---- things that happen by themselves

    def _on_position(self, x: float, _y: float, z: float, jumped: bool) -> None:
        self._model.player = (x, z)
        if self._tracker.add_position(x, z, jumped, time.time()):
            self._refresh(select_current=True)
            return
        self._show_player_in_editor()
        self._repaint()

    def _check_log(self) -> None:
        events = self._log.poll()
        if self._log.new_log:
            self._tracker.end_run()
        for name, when in events:
            self._tracker.enter(name, when)
        if events:
            self._refresh(select_current=True)
            if self._model.player is None:
                self.statusBar().showMessage(f"Saw {events[-1][0] or 'a room'} in the log, waiting for coordinates.")

    def _check_files(self) -> None:
        self._library.refresh()
        if self._library.version != self._library_seen:
            self._tracker.replace_all()
            self._refresh()
            self._show_problems()

    def _editor_saved(self) -> None:
        # The drawing was made with the room sitting where it is now, so keep it there.
        # A mirrored one has to be lined up again.
        self._tracker.pin(self._editor.room_name, not self._editor.canvas.mirrored)
        self._editor.canvas.mirrored = False
        self._check_files()
        self._tracker.room_saved(self._editor.room_name)

    def _show_problems(self) -> None:
        if self._library.problems:
            file, why = next(iter(self._library.problems.items()))
            more = len(self._library.problems) - 1
            self.statusBar().showMessage(f"Can't use {file}: {why}" + (f" (and {more} more)" if more else ""))

    # ---- importing

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() and all(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        event.acceptProposedAction()
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls()]
        QTimer.singleShot(0, lambda: self._import_paths(paths))  # let the other window finish the drop first

    def _import(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Import Rooms", "", "Rooms (*.json *.zip)")
        if files:
            self._import_paths([Path(f) for f in files])

    def _import_paths(self, paths: List[Path]) -> None:
        report = import_rooms(self._library, paths)
        result = ImportResult(self._library, report, self)
        result.exec()
        for name in report.added + result.replaced:
            self._tracker.pin(name, False)  # the new map has its own starting point
        self._check_files()
        if result.failed:
            names = ", ".join(result.failed)
            QMessageBox.warning(self, "Import Rooms", f"Not replaced, because your file couldn't be moved to the Recycle Bin: {names}")

    # ---- drawing by walking

    def _drawing(self) -> Optional[Visit]:
        """The current room, opened for drawing. The editor window can stay closed."""
        visit = self._tracker.current
        if visit is None or visit.placement is None:
            self._say("Walk a little way into a room first.")
        elif not visit.name:
            self._say("This room has no name yet. Rename it in the list first.")
        else:
            self._editor.draw_in(visit.name)
            return visit
        return None

    def _drawn(self, visit: Visit, message: str) -> None:
        self._tracker.pin(visit.name)  # keep the room where it is while it's being drawn
        self._editor.save_if_hidden()
        self._update_model()
        self._show_player_in_editor()
        self._say(message)

    def _here(self, visit: Visit) -> tuple:
        """The player's place in the room, and the direction of a wall straight ahead of them."""
        at = visit.placement.to_local(self._tracker.position)
        points = [visit.placement.to_local(p[:2]) for p in visit.points[-40:]]
        before = next((p for p in reversed(points) if math.dist(p, at) >= 2), at)
        return (round(at[0], 2), round(at[1], 2)), (1 if abs(at[0] - before[0]) > abs(at[1] - before[1]) else 0)

    def _touch_bend(self) -> None:
        self._touch_wall(bend=True)

    def _touch_wall(self, bend: bool = False) -> None:
        visit = self._drawing()
        if visit is not None:
            if self._editor.canvas.tool != "Obstacle" or not self._editor.isVisible():
                self._editor.choose_tool("Wall") if self._editor.canvas.tool != "Wall" else None
            self._drawn(visit, self._editor.canvas.touch_wall(*self._here(visit), bend))

    def _door_here(self) -> None:
        visit = self._drawing()
        if visit is not None:
            at, axis = self._here(visit)
            width, joins = None, ""
            other = self._tracker.doorway_near(self._tracker.position, visit)
            if other is not None:  # use the same doorway as the room on the other side
                middle, width, joins = other
                at = visit.placement.to_local(middle)
            self._drawn(visit, self._editor.canvas.door_here(at, axis, width, joins))

    def _undo_drawing(self) -> None:
        visit = self._drawing()
        if visit is not None:
            self._editor.canvas.undo()
            self._drawn(visit, "Undone.")

    def _place_point(self) -> None:
        visit, canvas = self._drawing(), self._editor.canvas
        if visit is None:
            return
        if canvas.tool == "Select":
            corner = canvas.selected_point()
            if corner is None:
                self._say("Pick a drawing tool in the editor first.")
                return
            self._tracker.align(visit, corner)
            self._refresh()
            self._say("Room lined up with where you're standing.")
        else:
            self._drawn(visit, canvas.place_here(self._here(visit)[0]))

    def _end_line(self) -> None:
        visit = self._drawing()
        if visit is not None:
            canvas, message = self._editor.canvas, "Line ended."
            if canvas.touches:
                message = canvas.finish_touches()
            else:
                canvas.finish()
            self._drawn(visit, message)

    def _say(self, text: str) -> None:
        self._model.say(text)
        self.statusBar().showMessage(text, 4000)
        self._repaint()
        QTimer.singleShot(4100, self._repaint)

    # ---- buttons and menus

    def _pick_area(self) -> None:
        self._reader.set_paused(True)
        self._picker = RegionSelectorOverlay(self._settings.region)
        self._picker.region_selected.connect(self._set_area)
        self._picker.cancelled.connect(self._picker_done)
        self._picker.show()
        self._picker.activateWindow()

    def _set_area(self, region) -> None:
        self._settings.region = region
        self._settings.save(self._settings_path)
        self._reader.set_region(region)
        self._picker_done()

    def _picker_done(self) -> None:
        self._reader.set_paused(self._pause_box.isChecked())

    def _open_editor(self) -> None:
        visit = self._selected()
        self._editor.show()
        self._editor.raise_()
        self._editor.activateWindow()
        if visit is not None and visit.name:
            self._editor.open_room(visit.name)
        self._update_model()
        self._show_player_in_editor()

    def _selected(self) -> Optional[Visit]:
        row = self._list.currentRow()
        return self._tracker.visits[row] if 0 <= row < len(self._tracker.visits) else None

    def _enter_unnamed(self) -> None:
        if self._tracker.position is None:
            self._say("No coordinates read yet, so the room was not started.")
            return
        self._tracker.enter("", time.time())
        self._refresh(select_current=True)

    def _rename(self) -> None:
        visit = self._selected()
        if visit is None:
            return
        names = self._library.names()
        at = names.index(visit.name) if visit.name in names else 0
        name, ok = QInputDialog.getItem(self, "Rename", "Room name, exactly as F9 shows it:", names or [""], at, True)
        name = self._library.known_name(name.strip())
        if not ok or not name or name == visit.name:
            return
        if name not in names:
            question = f"You haven't mapped a room called {name}. Use that name anyway?\n\nIt must match F9 exactly, or the map won't show up."
            if QMessageBox.question(self, "Rename", question) != QMessageBox.StandardButton.Yes:
                return
        self._tracker.rename(visit, name)
        self._refresh()

    def _rotate(self) -> None:
        visit = self._selected()
        if visit is not None:
            self._tracker.rotate(visit)
            self._refresh()

    def _choose_entrance(self, door_id: Optional[str]) -> None:
        visit = self._selected()
        if visit is not None:
            self._tracker.choose_entrance(visit, door_id)
            self._refresh()

    def _add_mark(self, kind: str) -> None:
        if not self._tracker.add_mark(kind):
            self._say("Spots can be marked once you're in a room.")
        elif self._library.get(self._tracker.current.name) is None:
            self._say(f"{kind} marked. It's only kept if you map this room.")
        else:
            self._say(f"{kind} marked.")

    def _new_run(self) -> None:
        self._tracker.end_run()
        self._refresh()

    # ---- showing it

    def _refresh(self, select_current: bool = False) -> None:
        visits = self._tracker.visits
        row = min(self._list.currentRow(), len(visits) - 1)
        if select_current and self._tracker.current is not None:
            row = visits.index(self._tracker.current)
        self._list.clear()
        for v in visits:
            doors = f"   {v.entrance or '?'} → {v.exit or '?'}" if v.entrance or v.exit else ""
            self._list.addItem(f"{v.number}. {v.name or '(unnamed)'}{doors}")
        self._list.setCurrentRow(row)
        self._library_seen = self._library.version
        if self._editor.room_name:
            self._editor.refresh_rooms()
        self._update_model()
        self._show_player_in_editor()

    def _update_model(self) -> None:
        rooms = dict(self._library.rooms)
        if self._editor.room_name:
            rooms[self._editor.room_name] = self._editor.canvas.room  # show edits before they are saved
        self._model.update(self._tracker.visits, self._tracker.current, rooms, self._tracker.passages())
        self._repaint()

    def _show_player_in_editor(self) -> None:
        visit, at, tape, trail = self._tracker.current, None, [], None
        touches, shape = [], []
        canvas = self._editor.canvas
        if visit is not None and visit.placement is not None:
            if visit.name and visit.name == self._editor.room_name:
                at = visit.placement.to_local(self._tracker.position)
                tape = [visit.placement.to_world(p) for p in canvas.draft]
                touches = [(visit.placement.to_world(t.at), t.bend) for t in canvas.touches]
                shape = [visit.placement.to_world(p) for p in canvas.touched_shape()[0]]
                trail = (self._model.path(visit), placement_transform(visit.placement).inverted()[0])
        self._model.tape, self._model.touches, self._model.shape = tape, touches, shape
        if at != canvas.player:
            canvas.player, canvas.trail = at, trail
            canvas.update()

    def _repaint(self) -> None:
        self._map.update()
        self._overlay.update()

    def _set_overlay(self, on: bool) -> None:
        self._settings.overlay_on = on
        self._overlay.setVisible(on)

    def _set_follow(self, on: bool) -> None:
        self._settings.follow = on
        self._map.follow = self._overlay.follow = on
        self._repaint()

    def _set_zoom(self, zoom: float) -> None:
        self._settings.zoom = zoom
        self._map.zoom = zoom
        self._repaint()

    def _set_minimap_zoom(self, zoom: float) -> None:
        self._settings.minimap_zoom = self._overlay.zoom = zoom
        self._repaint()

    def _set_debug(self, on: bool) -> None:
        self._settings.debug = self._overlay.debug = on
        self._repaint()
