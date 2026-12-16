# From Roblox Coordinate Trail by BlackwellArchitecture (RegionRect in src/config.py), used with permission.
# https://github.com/BlackwellArchitecture/Roblox-Coordinate-Trail

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional


@dataclass
class RegionRect:
    """Screen capture region in physical pixels (or relative to Roblox window)."""

    left: int = 2070
    top: int = 1045
    width: int = 440
    height: int = 120
    relative_to_roblox: bool = False

    def is_valid(self) -> bool:
        return self.width >= 10 and self.height >= 10

    def to_mss_dict(self, roblox_rect: Optional[tuple[int, int, int, int]] = None) -> Dict[str, int]:
        if self.relative_to_roblox and roblox_rect is not None:
            rx, ry, _, _ = roblox_rect
            return {
                "left": int(rx + self.left),
                "top": int(ry + self.top),
                "width": int(self.width),
                "height": int(self.height),
            }
        return {
            "left": int(self.left),
            "top": int(self.top),
            "width": int(self.width),
            "height": int(self.height),
        }
