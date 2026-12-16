"""Plain, dark, square-cornered look for every window."""

from __future__ import annotations

import ctypes

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QWidget

_DARK_TITLE, _ON = 20, 1
_CORNER_PREFERENCE, _DO_NOT_ROUND = 33, 1  # Windows 11 only; older versions ignore it

WINDOW, FIELD, BUTTON, LINE = "#24272C", "#1B1D21", "#32363D", "#4B515A"
TEXT, FAINT, CHOSEN = "#E6E8EB", "#767D87", "#434A55"

STYLE = f"""
QPushButton {{ background: {BUTTON}; border: 1px solid {LINE}; border-radius: 0; padding: 4px 12px; }}
QPushButton:hover {{ background: #3C414A; }}
QPushButton:pressed {{ background: #2A2D33; }}
QPushButton:focus {{ border-color: #8C949F; }}
QPushButton:disabled {{ color: {FAINT}; border-color: #3A3E45; }}
QLineEdit, QPlainTextEdit, QTextEdit, QListWidget {{ background: {FIELD}; border: 1px solid {LINE}; border-radius: 0; }}
QLineEdit {{ padding: 3px; }}
QListWidget {{ outline: 0; }}
QListWidget::item {{ background: {FIELD}; border: 0; padding: 3px; }}
QComboBox {{ background: {FIELD}; border: 1px solid {LINE}; border-radius: 0; padding: 3px 6px; }}
QComboBox QAbstractItemView {{ background: {FIELD}; border: 1px solid {LINE}; border-radius: 0; }}
QListWidget::item:hover {{ background: #2C3036; color: {TEXT}; }}
QListWidget::item:selected {{ background: {CHOSEN}; color: white; }}
QRadioButton::indicator, QListWidget::indicator, QMenu::indicator {{ width: 11px; height: 11px; border: 1px solid #8C949F; border-radius: 0; background: {FIELD}; }}
QRadioButton::indicator:checked, QListWidget::indicator:checked, QMenu::indicator:checked {{ background: {TEXT}; }}
QMenu {{ background: {WINDOW}; border: 1px solid {LINE}; border-radius: 0; }}
QMenu::item {{ padding: 4px 24px; border-radius: 0; }}
QMenu::indicator {{ left: 6px; }}
QMenu::item:selected, QMenuBar::item:selected {{ background: {CHOSEN}; color: white; border-radius: 0; }}
QMenu::item:disabled {{ color: {FAINT}; }}
QMenu::separator {{ height: 1px; background: {LINE}; }}
"""


def _palette() -> QPalette:
    palette, role = QPalette(), QPalette.ColorRole
    for color, roles in (
        (WINDOW, (role.Window, role.AlternateBase, role.ToolTipBase)),
        (FIELD, (role.Base,)),
        (BUTTON, (role.Button,)),
        (TEXT, (role.WindowText, role.Text, role.ButtonText, role.ToolTipText)),
        (CHOSEN, (role.Highlight,)),
        ("#FFFFFF", (role.HighlightedText, role.BrightText)),
        (FAINT, (role.PlaceholderText,)),
        ("#7FB8F5", (role.Link,)),
    ):
        for each in roles:
            palette.setColor(each, QColor(color))
    for each in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, each, QColor(FAINT))
    return palette


class _WindowFrames(QObject):
    """Dark title bars, without the rounded window corners Windows 11 adds."""

    def eventFilter(self, widget, event) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(widget, QWidget) and widget.isWindow():
            for setting, number in ((_DARK_TITLE, _ON), (_CORNER_PREFERENCE, _DO_NOT_ROUND)):
                value = ctypes.c_int(number)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(int(widget.winId())), setting, ctypes.byref(value), ctypes.sizeof(value)
                )
        return False


def apply_look(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    app.setPalette(_palette())
    app.setStyleSheet(STYLE)
    frames = _WindowFrames(app)
    app.installEventFilter(frames)
