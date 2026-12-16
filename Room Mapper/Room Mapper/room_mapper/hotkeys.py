"""Global shortcuts using the normal Windows hotkey service (no keyboard hook)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Callable, Dict, List, Tuple

from PySide6.QtCore import QAbstractNativeEventFilter

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_CTRL_SHIFT_NO_REPEAT = 0x0002 | 0x0004 | 0x4000
_WM_HOTKEY = 0x0312


class Hotkeys(QAbstractNativeEventFilter):
    """Ctrl+Shift+<key> shortcuts, and plain function keys ("F6")."""

    def __init__(self, hwnd: int, actions: List[Tuple[str, Callable[[], None]]]) -> None:
        super().__init__()
        self._hwnd = hwnd
        self._actions: Dict[int, Callable[[], None]] = {}
        self.unavailable: List[str] = []
        for number, (key, action) in enumerate(actions, start=1):
            plain = len(key) > 1
            code, modifiers = (0x6F + int(key[1:]), 0x4000) if plain else (ord(key), _CTRL_SHIFT_NO_REPEAT)
            if _user32.RegisterHotKey(hwnd, number, modifiers, code):
                self._actions[number] = action
            else:
                self.unavailable.append(key if plain else f"Ctrl+Shift+{key}")

    def release(self) -> None:
        for number in self._actions:
            _user32.UnregisterHotKey(self._hwnd, number)
        self._actions = {}

    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == _WM_HOTKEY and msg.wParam in self._actions:
                self._actions[msg.wParam]()
                return True, 0
        return False, 0
