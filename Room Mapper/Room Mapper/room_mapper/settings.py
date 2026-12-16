"""Settings saved next to the program in settings.json."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from third_party.coordinate_trail.region import RegionRect

APP_DIR = Path(__file__).resolve().parent.parent


@dataclass
class Settings:
    region: RegionRect = field(default_factory=lambda: RegionRect(0, 0, 0, 0))
    overlay_on: bool = True
    overlay_rect: tuple = (40, 80, 300, 300)
    follow: bool = True
    zoom: float = 5.0  # pixels per stud
    minimap_zoom: float = 3.0
    debug: bool = False  # show the trail on the minimap

    @classmethod
    def load(cls, path: Path) -> "Settings":
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            raw["region"] = RegionRect(**raw["region"])
            raw["overlay_rect"] = tuple(int(v) for v in raw["overlay_rect"])
            return cls(**raw)
        except (OSError, ValueError, KeyError, TypeError):
            return cls()

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
