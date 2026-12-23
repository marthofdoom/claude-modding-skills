# Navmesh: layouts, checks, tests, sources

## Layouts

Both games write the NVNM subrecord of a NAVM record as: version, `0xA5E9A03C`, worldspace, then the cell (interior)
or `i16 gridY, i16 gridX` (exterior), then counted arrays. Byte by byte: the module docstrings of
`scripts/lib/navmesh/skyrim.py` and `starfield.py`. Triangle edge k joins vertex k and k+1; flag bit k marks it
external, and its value then indexes the edge-link table. Flag `0x400` marks a door triangle, `0x200` Skyrim water.

### Starfield layout

Version 17, every navmesh of the installed official plugins. What the reading rests on:

- every accepted record is consumed to the byte, with every vertex, neighbor, link, door, cover-mapping and grid
  index in range;
- internal neighbors: of 40,359,961, one has no edge back and 2,892 do not share the same two points;
- an edge link names target navmesh, triangle and edge, and the target's link names the first back: 298,708 of the
  298,710 with an existing target do; 34 more name a triangle the target no longer has, 254 a mesh not loaded;
- on 66 sampled sites the triangle counts equal those of an independent earlier reading of the triangle table.

Not decoded: the fourth u32 of a vertex, a float and a byte in a triangle, the 12-byte cover entries, the first
value of a cover mapping, the flags of a waypoint, the 4 bytes after the spatial index.

Six records of `Starfield.esm` (`110ad3`, `14fc69`, `17fec6`, `1ba29e`, `1ba29f`, `2f01ca`, in cell `000025`) carry
12-byte vertices under the same version number. Nothing says so but the failure to parse, so they are refused.

## What is checked

On every mesh read: version, magic, each count against the bytes left (before anything is built), every index, finite
coordinates, no bytes left over. A compressed record must unpack to exactly its declared size, at most 16 MB; a group
shorter than 24 bytes or longer than its parent, and a record or subrecord running past its container, are refused.

Counted, not refused (the games' own data has them): one-way neighbors, neighbors on another edge, portals without a
way back, links to a missing triangle or mesh, Starfield waypoints naming a missing triangle. `Graph` treats the
first four as walls.

## Load order

The last record of a form id wins whole, for navmeshes and refs; a deleted one removes it. Cells and worldspaces too,
except a partial override (record flag `0x4000`): it changes only the fields it carries (in Starfield's add-ons a
partial `CELL` carries the editor id alone), so it is laid over the row before it. Default order:
the installed official plugins. Skyrim light plugins resolve with 12-bit ids; Starfield full, medium and small
masters are numbered separately, so their headers must be found. Refs are followed when a later plugin moves them.

Every master of a plugin must be named before it in the load order; otherwise nothing is answered, since the winner
could be wrong.

Not handled: Creation Club and mod plugins unless named with `--plugins`; `BlueprintShips-*.esm`; meshes that a mod
"removes" by parking them far below the map (they stay, as islands); enable parents; refs inside pack-ins.

## Known gaps

- `interior@1,2` is not parsed: the `@x,y` of an interior is ignored. Nor is an id in `navmesh/triangle` with fewer or
  more than six digits: write it as `tris` prints it.
- A cache file that is not readable JSON is rebuilt without a word.
- A partial override's persistent flag applies only when set (no case of one clearing it was seen in the data).
- A `no` from `path` counts the one-way links of the whole place, not only those on the way.

## Inferred doorways (Starfield)

Shipped navmesh carries door links for only a few doors (1,266 rows in 92,422 records), so `inferred.py` builds
doorways from placed refs of the place and, in a worldspace, its persistent cell:

- kit openings: wall plug pieces; the doorway is 2 m from the piece's origin along its own -x axis (measured on
  vanilla wall doors beside plugs: 422 of 431);
- load doors: `DOOR` refs with a teleport destination;
- wall and lift doors: `DOOR` refs whose editor id says so.

Doorways within 1 m are merged. Threshold triangles: center within 1.1 m across and 1.3 m in height. Wide
three-piece openings, windows and plugs used as wall dressing also come through this: treat the list as candidates.

## Tests

    python3 scripts/lib/navmesh/tests/test_navmesh.py       # made-up records, no game
    python3 scripts/lib/navmesh/tests/test_readonly.py      # a copy without write bits
    NAVMESH_SKYRIM_DATA=... NAVMESH_ENVEXTRACT=... python3 scripts/lib/navmesh/tests/test_envextract.py
    NAVMESH_SKYRIM_DATA=... NAVMESH_STARFIELD_DATA=... python3 scripts/lib/navmesh/tests/test_real.py

The last two read installed games and skip, with the reason, without them. `test_envextract.py` compares vertices,
triangles, neighbors, flags, links and door links with envextract's on sampled cells (`NAVMESH_SAMPLE`, default 60;
`NAVMESH_MO2_LIST` and `NAVMESH_MO2_PROFILE` for a mod list). With 200 cells: no difference on the five masters
(410 meshes, 101,440 triangles, 209 door links) or on a 3,501-plugin list (404 meshes, 60,769 triangles, 133 door
links). Change the code in the skill's own repository, never in an installed copy, and add a test with made-up data.

## Sources

Own code, MIT, by the same author as each source below. No GPL code and no other tool's source was opened or copied.

- **envextract** (the tools folder of the author's follower mod for Skyrim): the version 12 layout, its checks and
  the SVG view follow its decoder and renderer.
- **The game-data skill** beside this one: the record walk, compressed-record bound and Starfield form id numbering
  are trimmed copies of its `esm.py`, the official plugin order is its `db.py`'s. Nothing is imported from it.
- **Earlier research readers** of the author: a first reading of the Starfield triangle and link tables, and the
  doorway method.
- The Starfield version 17 tail (cover, cover mapping, waypoints, grid) was worked out from the game files by the AI
  that wrote this reader, which also knows community descriptions of related Bethesda layouts (no particular source
  can be named) and checked every guess against the files.
