# Credits

Room Mapper uses code from **[Roblox Coordinate Trail](https://github.com/BlackwellArchitecture/Roblox-Coordinate-Trail)** by **BlackwellArchitecture**, used with permission.

Their code is in `third_party/coordinate_trail/`. Only the import lines were changed.

| File | What it does | Original |
| --- | --- | --- |
| `ocr_engine.py` | Reads text from screenshots | `src/ocr_engine.py` |
| `coord_parser.py` | Finds the coordinates and fixes misread digits | `src/coord_parser.py` |
| `window_monitor.py` | Finds the Roblox window | `src/window_monitor.py` |
| `region_selector.py` | Picks the area of the screen to read | `src/widgets/region_selector.py` |
| `region.py` | Stores that area | `RegionRect` from `src/config.py` |

The idea of tracking position from Roblox's `Player Replication Focus` display also comes from their project.
