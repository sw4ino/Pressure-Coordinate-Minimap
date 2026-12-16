"""The room editor window."""

from __future__ import annotations

from copy import deepcopy
from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from room_mapper.editor_canvas import TOOLS, EditorCanvas
from room_mapper.importer import move_to_recycle_bin
from room_mapper.library import Room, RoomLibrary


class EditorWindow(QMainWindow):
    saved = Signal()
    shown_changed = Signal()  # another room, an edit, or the window was hidden

    def __init__(self, library: RoomLibrary, unsaved_room: Callable[[str], Room] = Room, parent=None) -> None:
        super().__init__(parent)
        self.library = library
        self._unsaved_room = unsaved_room  # makes a room that has no file yet
        self.canvas = EditorCanvas()
        self._original: Optional[dict] = None  # layout when opened, to notice outside edits
        self._dirty = False
        self.resize(1000, 680)
        self._build()
        self.canvas.changed.connect(self._mark_changed)
        self.refresh_rooms()

    @property
    def room_name(self) -> str:
        return self.canvas.room.name

    def _build(self) -> None:
        room = self.menuBar().addMenu("&Room")
        room.addAction("Save", QKeySequence("Ctrl+S"), self.save)
        room.addAction("Notes...", self._edit_notes)
        room.addAction("Delete...", self._delete_room)
        edit = self.menuBar().addMenu("&Edit")
        edit.addAction("Undo", QKeySequence("Ctrl+Z"), self.canvas.undo)
        edit.addAction("Redo", QKeySequence("Ctrl+Y"), self.canvas.redo)
        edit.addSeparator()
        snap = edit.addAction("Snap to Grid and Corners")
        snap.setCheckable(True)
        snap.setChecked(True)
        snap.toggled.connect(lambda on: setattr(self.canvas, "snap", on))
        edit.addAction("Straighten Walls", self.canvas.straighten)
        edit.addAction("Mirror Room", self.canvas.mirror)
        edit.addAction("Fit Room in Window", self.canvas.fit)

        side = QWidget()
        side.setFixedWidth(190)
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 0, 0)
        self._rooms = QComboBox()
        self._rooms.setPlaceholderText("Choose a room")
        self._rooms.setMaxVisibleItems(25)
        self._rooms.activated.connect(lambda _: self.open_room(self._rooms.currentText()))
        col.addWidget(self._rooms)
        col.addSpacing(8)
        self._tools = QButtonGroup(self)
        for tool in TOOLS:
            button = QRadioButton(tool)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _=False, t=tool: self.choose_tool(t))
            self._tools.addButton(button)
            col.addWidget(button)
        self._safe = QLineEdit(self.canvas.safe_label)
        self._safe.setPlaceholderText("Safe spot name")
        self._safe.textChanged.connect(lambda text: setattr(self.canvas, "safe_label", text))
        col.addWidget(self._safe)
        col.addStretch(1)
        undo = QPushButton("Undo")
        undo.clicked.connect(lambda _=False: self.canvas.undo())
        col.addWidget(undo)
        self._save = QPushButton("Save")
        self._save.clicked.connect(lambda _=False: self.save())
        col.addWidget(self._save)

        self._hint = QLabel()
        self._hint.setWordWrap(True)
        self._hint.setMinimumHeight(36)
        drawing = QVBoxLayout()
        drawing.addWidget(self._hint)
        drawing.addWidget(self.canvas, 1)
        root = QWidget()
        layout = QHBoxLayout(root)
        layout.addWidget(side)
        layout.addLayout(drawing, 1)
        self.setCentralWidget(root)
        self.choose_tool("Wall")

    def choose_tool(self, tool: str) -> None:
        for button in self._tools.buttons():
            button.setChecked(button.text() == tool)
        self.canvas.set_tool(tool)
        self._hint.setText(TOOLS[tool])
        self._safe.setVisible(tool == "Safe spot")
        self.canvas.setFocus()

    # ---- rooms

    def refresh_rooms(self) -> None:
        names = self.library.names()
        if self.room_name and self.room_name not in names:
            names.append(self.room_name)
        self._rooms.clear()
        self._rooms.addItems(names)
        self._rooms.setCurrentIndex(names.index(self.room_name) if self.room_name else -1)
        # Show new walks, and outside edits too if nothing here is unsaved.
        latest = self.library.get(self.room_name)
        if latest is not None:
            if self._dirty or self.canvas.draft or self.canvas.touches:
                self.canvas.room.walks = deepcopy(latest.walks)
            elif latest.layout() != self._original or latest.walks != self.canvas.room.walks:
                self._show(latest, keep_view=True)
            self.canvas.update()
        self._title()

    def open_room(self, name: str) -> bool:
        if not name or name == self.room_name:
            return bool(name)
        if not self._can_leave():
            self._rooms.setCurrentText(self.room_name)
            return False
        self._show(self.library.get(name) or self._unsaved_room(name))
        self.refresh_rooms()
        return True

    def draw_in(self, name: str) -> None:
        """Get a room ready for drawing from inside the game, without asking anything."""
        if name != self.room_name:
            self.canvas.finish()
            if self._dirty:
                self.save()
            self.open_room(name)

    def save_if_hidden(self) -> None:
        if self._dirty and not self.isVisible() and not (self.canvas.touches or self.canvas.draft):
            self.save()

    def _show(self, room: Room, keep_view: bool = False) -> None:
        if keep_view:
            self.canvas.room = deepcopy(room)
            self.canvas.selected = None
        else:
            self.canvas.load(room)
        self._original, self._dirty = room.layout(), False
        self.canvas.mirrored = False
        self._title()
        self.shown_changed.emit()

    def _can_leave(self) -> bool:
        self.canvas.finish()
        if not self._dirty:
            return True
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self, "Unsaved changes", f"Save your changes to {self.room_name}?", buttons.Save | buttons.Discard | buttons.Cancel
        )
        if answer == buttons.Save:
            return self.save()
        if answer == buttons.Discard:
            self._show(self.library.get(self.room_name) or self._unsaved_room(self.room_name), keep_view=True)
            return True
        return False

    def save(self) -> bool:
        self.canvas.finish()
        if not self.room_name:
            return False
        self.library.refresh()
        latest = self.library.get(self.room_name)
        layout = self.canvas.room.layout()
        if latest is not None:
            opened = Room(self.room_name)
            opened.set_layout(self._original)
            if not latest.same_map(opened):
                question = f"{self.room_name}'s file was changed outside the editor. Replace those changes with yours?"
                if QMessageBox.question(self, "File changed", question) != QMessageBox.StandardButton.Yes:
                    return False
            for door in layout["doors"]:  # keep counts learned while the editor was open
                known = latest.door(door.id)
                if known is not None:
                    door.entered, door.exited = known.entered, known.exited
        if self.canvas.room.drawn_points() or layout["notes"]:
            self.library.update(self.room_name, lambda room: room.set_layout(layout))
        elif latest is not None:  # everything was undone or erased, so there's nothing to keep
            move_to_recycle_bin(self.library.paths[self.room_name])
            self.library.refresh()
        self._original, self._dirty = deepcopy(layout), False
        self._title()
        self.saved.emit()
        return True

    def _edit_notes(self) -> None:
        if not self.room_name:
            return
        text, ok = QInputDialog.getMultiLineText(self, "Notes", f"Notes for {self.room_name}:", self.canvas.room.notes)
        if ok and text != self.canvas.room.notes:
            self.canvas.room.notes = text
            self._mark_changed()

    def _delete_room(self) -> None:
        path = self.library.paths.get(self.room_name)
        if path is None:
            return
        question = f"Move {self.room_name}'s file to the Recycle Bin?"
        if QMessageBox.question(self, "Delete room", question) != QMessageBox.StandardButton.Yes:
            return
        if not move_to_recycle_bin(path):
            QMessageBox.warning(self, "Delete room", "Windows couldn't move the file to the Recycle Bin.")
            return
        self.library.refresh()
        self._show(Room(""))
        self.refresh_rooms()
        self.saved.emit()

    def _mark_changed(self) -> None:
        self._dirty = True
        self._title()
        self.shown_changed.emit()

    def _title(self) -> None:
        self.setWindowTitle(f"{self.room_name or 'No room open'}{' (not saved)' if self._dirty else ''} - Room Editor")
        self._save.setEnabled(bool(self.room_name))
        self.canvas.setEnabled(bool(self.room_name))

    def closeEvent(self, event) -> None:
        if self._can_leave():
            event.accept()
        else:
            event.ignore()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.shown_changed.emit()
