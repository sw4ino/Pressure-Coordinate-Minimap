"""Brings in room files from other people: single files, zips and whole folders."""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, List, Tuple, Union

from PySide6.QtCore import QFile, Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QListWidget, QListWidgetItem, QVBoxLayout

from room_mapper.library import Room, RoomLibrary, parse_room

MAX_FILE = 5 * 1024 * 1024
MAX_FILES = 20000


@dataclass
class Report:
    added: List[str] = field(default_factory=list)  # rooms that were new or had no map yet
    same: List[str] = field(default_factory=list)  # identical to a map already here
    different: List[Tuple[Room, str]] = field(default_factory=list)  # duplicates with another map, and their file
    blank: List[str] = field(default_factory=list)  # nothing drawn in them
    bad: List[Tuple[str, str]] = field(default_factory=list)  # file, what is wrong

    def summary(self) -> str:
        def line(names: List[str], text: str) -> str:
            shown = ", ".join(names[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else "")
            return f"{text}: {len(names)}" + (f"\n    {shown}" if names else "")

        lines = [line(self.added, "Maps added")]
        lines.append(line(self.same, "Duplicates, same map"))
        lines.append(line([room.name for room, _ in self.different], "Duplicates, different map"))
        if self.blank:
            lines.append(f"Blank rooms skipped: {len(self.blank)}")
        if self.bad:
            lines.append(f"Files that couldn't be used: {len(self.bad)}")
            lines += [f"    {name}: {why}" for name, why in self.bad[:5]]
        return "\n".join(lines)


def _read(paths: List[Path]) -> Iterator[Tuple[str, Union[bytes, str]]]:
    """Yields (file, contents), or (file, problem as text)."""
    for path in paths:
        try:
            if path.is_dir():
                inside = sorted(p for p in path.rglob("*") if p.suffix.lower() in (".json", ".zip") and p.is_file())
                yield from _read(inside)
            elif path.suffix.lower() == ".zip":
                with zipfile.ZipFile(path) as z:
                    for info in z.infolist()[:MAX_FILES]:
                        name = Path(info.filename).name
                        if info.is_dir() or not name.lower().endswith(".json") or name.startswith("._"):
                            continue
                        yield name, "too big to be a room" if info.file_size > MAX_FILE else z.read(info)
            elif path.suffix.lower() != ".json":
                yield path.name, "not a room file, zip or folder"
            else:
                yield path.name, "too big to be a room" if path.stat().st_size > MAX_FILE else path.read_bytes()
        except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, ValueError) as exc:
            yield path.name, f"can't be opened ({exc})"


def import_rooms(library: RoomLibrary, paths: List[Path]) -> Report:
    """Add every usable map. Maps you already have are never replaced here."""
    library.refresh()
    report = Report()
    for file, data in _read(paths):
        if isinstance(data, str):
            report.bad.append((file, data))
            continue
        try:
            room = parse_room(data)
        except ValueError as exc:
            report.bad.append((file, str(exc)))
            continue
        room.name = library.known_name(room.name)
        for door in room.doors:
            door.entered = door.exited = 0  # someone else's counts
        mine = library.get(room.name)
        if not room.drawn_points():
            report.blank.append(room.name)
        elif mine is None or not mine.drawn_points():
            library.save(room)
            report.added.append(room.name)
        elif mine.same_map(room):
            report.same.append(room.name)
        elif not any(room.same_map(other) for other, _ in report.different if other.name == room.name):
            report.different.append((room, file))
        else:
            report.same.append(room.name)
    return report


def replace_room(library: RoomLibrary, room: Room) -> bool:
    """Swap in an imported map. The old file goes to the Recycle Bin."""
    if not move_to_recycle_bin(library.paths[room.name]):
        return False
    library.refresh()
    library.save(room)
    return True


def move_to_recycle_bin(path: Path) -> bool:
    QFile.moveToTrash(str(path))
    return not path.exists()


class ImportResult(QDialog):
    """Says what happened, and lets you swap in imported versions of duplicates."""

    def __init__(self, library: RoomLibrary, report: Report, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Import finished")
        self.setMinimumWidth(480)
        self._library, self._report = library, report
        self.replaced: List[str] = []
        self.failed: List[str] = []
        col = QVBoxLayout(self)
        summary = QLabel(report.summary())
        summary.setTextFormat(Qt.TextFormat.PlainText)
        summary.setWordWrap(True)
        col.addWidget(summary)
        self.list = QListWidget()
        buttons = QDialogButtonBox()
        if report.different:
            text = "These duplicates have a different map from yours. Yours were kept. Tick any you want to replace."
            label = QLabel(text)
            label.setWordWrap(True)
            col.addWidget(label)
            for room, file in report.different:
                mine = self._size(library.rooms[room.name])
                item = QListWidgetItem(f"{room.name}\n    Yours: {mine}\n    {file}: {self._size(room)}")
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                self.list.addItem(item)
            self.list.itemChanged.connect(self._ticked)
            col.addWidget(self.list)
            self.replace = buttons.addButton("Replace Ticked", QDialogButtonBox.ButtonRole.AcceptRole)
            self.replace.setEnabled(False)
            buttons.accepted.connect(self._replace)
        buttons.addButton("Close", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)
        col.addWidget(buttons)

    @staticmethod
    def _size(room: Room) -> str:
        counts = (("wall line", room.walls), ("obstacle", room.obstacles), ("door", room.doors))
        return ", ".join(f"{len(items)} {word}{'' if len(items) == 1 else 's'}" for word, items in counts)

    def _chosen(self) -> List[int]:
        return [i for i in range(self.list.count()) if self.list.item(i).checkState() == Qt.CheckState.Checked]

    def _ticked(self, item: QListWidgetItem) -> None:
        row = self.list.row(item)
        if item.checkState() == Qt.CheckState.Checked:  # only one version of each room
            for i in self._chosen():
                if i != row and self._report.different[i][0].name == self._report.different[row][0].name:
                    self.list.item(i).setCheckState(Qt.CheckState.Unchecked)
        self.replace.setEnabled(bool(self._chosen()))

    def _replace(self) -> None:
        for i in self._chosen():
            room = self._report.different[i][0]
            (self.replaced if replace_room(self._library, room) else self.failed).append(room.name)
        self.accept()
