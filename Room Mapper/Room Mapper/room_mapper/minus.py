"""Keeps minus signs right.

Text recognition sometimes misses a minus sign. One miss at a bad moment used to turn
every later position around, so rooms drawn after it came out mirrored.
"""

from __future__ import annotations

from itertools import product
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

VOTES = 6  # readings in a row that overrule where you were
NEAR_ZERO = 10.0  # studs; closer than this you may really have crossed zero


def signs(bgr: np.ndarray, values: Sequence[float]) -> Optional[Tuple[int, int, int]]:
    """The sign of each number in a "(x: 1.00, y: 2.00, z: 3.00)" picture, or None if unsure.

    values: the numbers as read; only their digits are used. Every character of
    Roblox's display is equally wide, so a dash's position says whose it is.
    """
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    big = cv2.resize(gray, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    low, high = float(np.median(big)), float(np.percentile(big, 99.5))
    if high - low < 60:
        return None
    ink = (big > low + (high - low) * 0.45).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink)
    parts = [tuple(int(v) for v in row[:4]) for row in stats[1:] if row[4] >= 12]
    tall = [p for p in parts if p[3] >= 24]
    if len(tall) < 8:
        return None
    top = min(p[1] for p in tall)
    bottom = max(p[1] + p[3] for p in tall)
    height = float(np.median([p[3] for p in tall]))
    if bottom - top > 2.2 * height:  # more than one line
        return None
    parts = [p for p in parts if p[1] < bottom and p[1] + p[3] > top]
    left, right = min(p[0] for p in parts), max(p[0] + p[2] for p in parts)
    middle = float(np.median([p[1] + p[3] / 2 for p in tall]))
    dashes = [x + w / 2 for x, y, w, h in parts if w >= 1.5 * h and h <= height * 0.4 and w >= height * 0.25 and abs(y + h / 2 - middle) < height * 0.3]
    if len(dashes) > 3:
        return None
    digits = [f"{abs(v):.2f}" for v in values]
    best = []
    for guess in product((1, -1), repeat=3):
        if sum(s < 0 for s in guess) != len(dashes):
            continue
        text = "(" + ", ".join(f"{n}: {'-' if s < 0 else ''}{v}" for n, s, v in zip("xyz", guess, digits)) + ")"
        wide = (right - left) / (len(text) - 0.9)  # brackets don't fill their space
        at = [left + (i + 0.05) * wide for i, c in enumerate(text) if c == "-"]
        best.append((max((abs(a - b) / wide for a, b in zip(at, dashes)), default=0.0), guess))
    best.sort()
    return best[0][1] if best and best[0][0] < 1.6 else None


class SignKeeper:
    """Settles the sign of each coordinate, from the text, the dashes and where you just were."""

    def __init__(self) -> None:
        self.last: Optional[List[float]] = None
        self._against = [0, 0, 0]
        self._first: List[Tuple[int, ...]] = []

    def settle(self, values: Sequence[float], dashes: Optional[Sequence[int]]) -> Tuple[Optional[List[float]], bool]:
        """Returns the corrected numbers, and whether earlier ones had a wrong sign. None: read again first."""
        read = [-1 if v < 0 else 1 for v in values]
        # A dash that can be seen beats the text. Text that has one is right too: they are missed, not made up.
        seen = [min(r, d) for r, d in zip(read, dashes)] if dashes is not None else read
        sure = [dashes is not None and r == d for r, d in zip(read, dashes or read)]
        size = [abs(v) for v in values]
        if self.last is None:
            self._first = (self._first + [tuple(seen)])[-9:]
            if not all(sure) and (len(self._first) < 3 or len(set(self._first[-3:])) > 1) and len(self._first) < 9:
                return None, False
            self.last = [a * s for a, s in zip(size, seen)]
            return list(self.last), False
        settled, turned = [], False
        for i, (a, s) in enumerate(zip(size, seen)):
            before = self.last[i]
            keeps, changes = abs(a * -s - before), abs(a * s - before)
            if changes <= keeps or (a <= NEAR_ZERO and (sure[i] or s < 0)):
                self._against[i] = 0
            else:
                self._against[i] += 1
                if self._against[i] < VOTES:
                    s = -s
                else:
                    self._against[i], turned = 0, True
            settled.append(a * s)
        self.last = settled
        return list(settled), turned
