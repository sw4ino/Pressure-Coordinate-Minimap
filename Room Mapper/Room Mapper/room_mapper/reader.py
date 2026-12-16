"""Background thread: screenshot the coordinates, read them, report the position."""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Optional

import cv2
import mss
import numpy as np
from PySide6.QtCore import QThread, Signal

from room_mapper.minus import SignKeeper, signs
from third_party.coordinate_trail.coord_parser import SpikeFilter, parse_roblox_coords
from third_party.coordinate_trail.ocr_engine import OcrManager
from third_party.coordinate_trail.region import RegionRect
from third_party.coordinate_trail.window_monitor import get_foreground_info, get_window_rect

READS_PER_SECOND = 12
RECHECK_SECONDS = 1.0


class PositionReader(QThread):
    position = Signal(float, float, float, bool)  # x, y, z, jumped
    status = Signal(str)

    def __init__(self, region: RegionRect, parent=None) -> None:
        super().__init__(parent)
        self._region = replace(region)
        self._paused = False
        self._last_status = ""
        self._filter = SpikeFilter()
        self._signs = SignKeeper()
        self._ocr: Optional[OcrManager] = None
        self._seen: Optional[np.ndarray] = None
        self._seen_at = 0.0

    def set_region(self, region: RegionRect) -> None:
        self._region = replace(region)

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    def stop(self) -> None:
        self.requestInterruption()
        self.wait(3000)

    def read_image(self, bgr: np.ndarray, now: float) -> None:
        """Read one screenshot of the coordinates. Skips images that have not changed."""
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        if self._seen is not None and self._seen.shape == gray.shape and now - self._seen_at < RECHECK_SECONDS:
            if np.count_nonzero(cv2.absdiff(gray, self._seen) > 16) < 6:
                return
        if self._ocr is None:
            self._ocr = OcrManager()
        found = None
        for mode in ("raw", "soft_inv"):
            found = parse_roblox_coords(self._ocr.recognize(bgr, scale=2.5, mode=mode).text)
            if found is not None:
                break
        self._seen, self._seen_at = gray, now
        if found is None:
            self._say("Can't see coordinates. Is the Roblox debug display open and the area right?")
            return
        read = (found.x, found.y, found.z)
        settled, turned = self._signs.settle(read, signs(bgr, read))
        if settled is None:
            self._seen = None
            return
        if turned:
            self._filter.reset()
        ok, x, y, z, reason = self._filter.accept(*settled, timestamp=now)
        if ok:
            self._say("Tracking")
            self._signs.last = [x, y, z]
            self.position.emit(x, y, z, turned or reason == "teleport_confirmed")
        else:
            self._signs.last = list(self._filter._last_accepted)
            self._seen = None  # look again at once, so a real teleport is confirmed quickly

    def run(self) -> None:
        grabber = None
        try:
            while not self.isInterruptionRequested():
                started = time.perf_counter()
                try:
                    if grabber is None:
                        grabber = mss.mss()
                    self._step(grabber, started)
                except Exception as exc:  # keep running: capture and OCR can fail briefly
                    self._say(f"Reading failed, retrying: {exc}")
                    if grabber is not None:
                        grabber.close()
                        grabber = None
                    if self._ocr is not None:
                        self._ocr.close()
                        self._ocr = None
                    self.msleep(1000)
                spare = 1 / READS_PER_SECOND - (time.perf_counter() - started)
                if spare > 0:
                    self.msleep(int(spare * 1000))
        finally:
            if grabber is not None:
                grabber.close()
            if self._ocr is not None:
                self._ocr.close()

    def _step(self, grabber, now: float) -> None:
        region = self._region
        window = get_foreground_info()
        if self._paused:
            self._say("Paused")
        elif not region.is_valid():
            self._say("Pick the coordinates area to start")
        elif not window.is_roblox:
            self._say("Waiting for Roblox")
        else:
            shot = grabber.grab(region.to_mss_dict(get_window_rect(window.hwnd)))
            self.read_image(np.ascontiguousarray(np.asarray(shot)[:, :, :3]), now)

    def _say(self, text: str) -> None:
        if text != self._last_status:
            self._last_status = text
            self.status.emit(text)
