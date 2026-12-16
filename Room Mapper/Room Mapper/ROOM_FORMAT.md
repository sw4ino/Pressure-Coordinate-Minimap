# Room files

Each room is one `.json` file in the `rooms` folder. To share rooms, send their files or a zip of the whole folder. To add other people's, use **Import Rooms**. Changes are picked up while Room Mapper is running.

Windows doesn't allow `< > : " / \ | ? *` in file names, so those are swapped for lookalikes: `4WayW/Cubbies2` is saved as `4WayW／Cubbies2.json`. The `name` inside keeps the real characters.

Positions are `[x, z]` in studs, seen from above. They are local to the room, so it doesn't matter where the room appears in a run. A room with no doors drawn starts at `[0, 0]`, facing +x. Once it has doors, it is positioned by the door you came in through.

```json
{
  "format": 1,
  "name": "TurretBridge",
  "notes": "",
  "walls": [[[0, -10], [40, -10], [40, 10]]],
  "obstacles": [[[10, -2], [14, -2], [14, 2], [10, 2]]],
  "nodes": [{"id": 1, "at": [5, 0]}, {"id": 2, "at": [20, 6]}],
  "links": [[1, 2]],
  "safe_spots": [{"at": [30, 8], "label": "Locker"}],
  "marks": [{"at": [12, 5], "label": "Item"}],
  "doors": [
    {"id": "A", "a": [0, -3], "b": [0, 3], "flip": false, "entered": 0, "exited": 0, "depth": 0.5}
  ],
  "walks": []
}
```

| Part | Meaning |
| --- | --- |
| `name` | Exactly what F9 shows after `Room Name:`. The file always has this name too, and Room Mapper renames files that don't match. |
| `walls` | Lines with 2 or more corners |
| `obstacles` | Closed shapes with 3 or more corners |
| `nodes`, `links` | Path points, and which ones connect |
| `doors` | Every place a door can appear. `a` and `b` are its two sides. `flip` swaps which side is inside. |
| `depth` | Studs from the wall to the middle of the doorway, where the next room joins on |
| `opens` | Studs from the doorway at which the room gets logged when you come in this way. Learned by itself |
| `entered`, `exited` | How often you used that door each way |
| `walks` | Your last 12 paths through the room, filled in automatically |
