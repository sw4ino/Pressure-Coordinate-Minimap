# Room Mapper

Maps Roblox rooms as you play, made for Pressure. It knows which room you're in, shows your saved map of it, and flags the doors you came in and left through.

It reads coordinates from a screenshot of Roblox's debug display, and room names from the log file Roblox writes. It doesn't read Roblox's memory or change the game.

## Start

You need Windows 10 or 11 and 64-bit [Python](https://www.python.org/downloads/) 3.10 or newer.

Double-click `run.bat`. The first time on a new PC, it downloads the packages it needs.

1. In Roblox, press **Ctrl+Shift+F3** (or **Shift+F3**), then press **Shift+1** to change pages until you see `Player Replication Focus`.
2. Click **Pick Coordinates Area**, drag a tight box around its `(x: ..., y: ..., z: ...)` line, then press Enter.
3. Play. Room names are picked up by themselves, and F9 doesn't need to be open.

A room is only saved once you map it. Rooms you just walk through are forgotten when the run ends.

## Share rooms

Each room is one file in the `rooms` folder, named exactly as F9 shows it. Send single files, or zip the whole folder. Blank rooms are skipped when someone imports it.

To add other people's, click **Import Rooms**, or drop files, zips or folders on the window. Afterwards it lists what was added and any duplicates. Your own maps are kept unless you tick the ones to replace, and replaced files go to the Recycle Bin.

## Draw a room in Roblox

This is the fastest and most accurate way. The editor doesn't need to be open.

1. Walk straight into any wall and press **F6** while you're against it.
2. Go around the room in order and do the same **once at every wall**, including short ones.
3. Back at the first wall, press **F6** near where you started. The walls are drawn with exact corners and saved.
4. Stand in the middle of each doorway and press **F7**.

**F8** undoes the last wall or door. The map numbers each wall as you go. If you redraw a room, the old walls are replaced.

**Slanted walls:** press **F5** at both ends of the wall instead of F6.

**Curved walls:** press **F5** every few studs along the curve.

**Odd shapes:** mix F5 and F6 in order around the room. If the room has no straight walls, start with F5 and finish by pressing it at the first bend again.

**Pillars and obstacles:** draw the room first, then go around the obstacle the same way. Shapes inside the room become obstacles by themselves.

**Inner walls:** press F6 or F5 along them, then **Ctrl+Shift+E** to end without closing the shape. Loose ends are extended to the nearest wall.

While Room Mapper is open, F5 to F8 won't work in other programs.

## Fix a room

- **Crooked walls**: Edit > **Straighten Walls** squares them up and puts doors exactly on them.
- **Turns left when it should turn right**: the room was saved mirrored. Edit > **Mirror Room** fixes it.
- **Door width**: choose **Select**, click the door, type the width and press Enter. New doors then use that width too.
- **Room looks shifted**: choose **Select**, click a corner, stand on that corner in Roblox and press **Ctrl+Shift+P**.

## Draw with the mouse

Click a start point, then type a length and press Enter. The line goes towards your mouse. Press Tab to type an angle too: 0 is right and 90 is up. You can also click without typing.

- **Box**: type the width, Tab, then the height.
- **Door**: draw every place a door can appear. The arrow points into the room, and F flips it with **Select**.
- Right-click or Enter finishes a line. Right-drag moves the view and the wheel zooms.

## How rooms join up

Pressure logs a room when its door opens, usually about 11 studs before you get there. Room Mapper watches which door you then walk through and attaches the next room to it. After that it nudges the room by up to a few studs, so your path doesn't go through its walls.

Press F7 in the **middle** of each doorway. If the room on the other side already has that door, the new one snaps to it.

A saved room is turned to match the way you walk in, whichever way round its file is. It needs its doors drawn for that.

Each room is on the map once. Going back into a room continues it instead of adding it again. Two rooms with the same name in different places stay separate. The map starts again when a new run starts, or with Room > **New Run**.

A room that comes after one you haven't drawn is placed by your path alone, so it can be a couple of studs off. Map rooms in a row for the best result.

If something is wrong, right-click the room in the list to rename it, rotate it or choose its entrance.

## The minimap

It shows the rooms you've drawn, with the one you're in highlighted. Green is the door you came in by, orange is the one you left through and blue is any other door.

- **Ctrl+Shift+L**: drag it, resize it from the corner, or scroll to zoom. Press again when you're done.
- **Ctrl+Shift+M**: show or hide it.
- **Ctrl+Shift+D**: debug, which adds your trail and coordinates. The trail is always shown in the main window.

## Good to know

- Other shortcuts are under **Help**.
- Rooms are flat maps, so different floors of one room overlap.
- The file format is in [ROOM_FORMAT.md](ROOM_FORMAT.md).

## Credits

Screen reading comes from [Roblox Coordinate Trail](https://github.com/BlackwellArchitecture/Roblox-Coordinate-Trail) by BlackwellArchitecture, used with permission. See [CREDITS.md](CREDITS.md).
