---
name: navmesh
description: "Read Bethesda navmeshes (NAVM / NVNM) of Skyrim SE and Starfield from the plugin files: where one can walk, what connects to what, how far it is, where the doors are, top-down pictures, and a strict check of every navmesh. Use this whenever a task asks about walkable area, reachability, islands, pathing distance, door positions or the layout of a cell or site in either game, and before writing any script that parses NVNM."
---

# Navmesh

`scripts/navmesh` answers from the game files. Python 3 standard library only; read-only on the game.

## Before you use it

- **Games:** Skyrim SE (NVNM version 12) and Starfield (version 17). Any other version is refused, never guessed.
- **Memory:** measured peaks: a query under 110 MB on Skyrim's masters; on Starfield up to 160 MB, 300 MB for
  `doors` or `svg` of a large site; a whole self-check 260 MB (Starfield, about 3 minutes; Skyrim's masters 25 s).
  A 3,501-plugin Skyrim order stayed under 250 MB, but over the whole of Tamriel `path` peaks
  at about 2 GB and `islands` at about 2.6 GB.
  The first query indexes each plugin (Starfield about 10 s).
- **Unverified** (say so when an answer rests on one):
  - nothing here was checked in a running game: walking distances are center-to-center lengths over triangles, and
    locked doors, disabled refs, scripts and physics are not seen;
  - Starfield's `inferred` doorways are guesses from editor ids and positions; in a prototype only about 40% of
    them separated two different spaces;
  - Starfield water, preferred-path and cover data are not decoded;
  - Skyrim's link kinds (ledge, drop, enable portal) are read from data direction and community names only;
  - Starfield medium and small mod plugins and Skyrim light plugins are tested with made-up data or not at all.

## Run

    SKILL=~/.claude/skills/navmesh             # wherever it is installed
    python3 $SKILL/scripts/navmesh --data "<game>/Data" <command>

| Option (before the command) | Meaning |
|---|---|
| `--data DIR` / `NAVMESH_DATA` | the game's Data folder; the game is told by its master |
| `--plugins a,b` or `@file` | load order, names or paths; default: the installed official plugins |
| `--mod-dir DIR` | a folder with plugins, searched before Data (repeatable, first wins) |
| `--cache DIR` / `NAVMESH_CACHE` | index cache; default `${XDG_CACHE_HOME:-~/.cache}/navmesh` |
| `--out FILE` | write the result there |

Mods are not found by themselves: a mod list needs `--plugins` in its load order, masters included and first. Nothing
is ever written into the skill folder, so it can be installed read-only.

| Command | Gives |
|---|---|
| `cells [PATTERN]` | places with navmesh: editor id, id, kind, navmesh count |
| `tris PLACE` | JSON: vertices, triangles, neighbors, flags, portals, door rows |
| `doors PLACE` | the navmesh's door links (door ref, base, where it leads); Starfield: inferred doorways too |
| `islands PLACE` | connected walkable parts with area and extent (`--limit`) |
| `path PLACE A B` | can one walk from A to B, and about how far; `x,y,z` or `navmesh/triangle` (see below) |
| `svg PLACE` | top-down picture, north up |
| `selfcheck [PLUGIN...]` | strict parse of every navmesh, neighbor and portal checks |

`PLACE` is the editor id or `plugin:local` of an interior cell or a worldspace; `worldspace@x,y` is one exterior
grid cell. Units are the game's own: Skyrim 1/70 m, Starfield meters.

    python3 $SKILL/scripts/navmesh --data "$SF" islands KreetBase01
    python3 $SKILL/scripts/navmesh --data "$SF" --out /tmp/kreet.svg svg KreetBase01
    python3 $SKILL/scripts/navmesh --data "$SK" cells Riverwood
    python3 $SKILL/scripts/navmesh --data "$SK" doors BleakFallsBarrow01

## Reading the answers

- For a `path` point given as `x,y,z` the nearest triangle is used instead, and the answer says where the point lies
  from it, beside and above or below: `start 0.5,0.5,1.8 lies 0.00 beside and 1.70 below triangle M/T (used instead)`
  means the triangle is higher than the point. A point more than **2 m** from every triangle (Starfield 2, Skyrim
  140 units), or not a finite number, is refused: there is no yes or no for it. Read the offsets before trusting a
  `yes`. Negative coordinates are written as they are: `path KreetBase01 -9,2,12 8,-3,0`.
- A step counts only when **both** sides agree: a neighbor with an edge back, a portal with a portal back. The
  games' data holds a few one-way ones; they are walls here, and `selfcheck` counts them.
- `--drops` (Skyrim) also steps down drop links. Ledge-ups and enable portals are never steps.
- Islands are normal: furniture tops, ledges, areas reached only by a lift or a load door.
- Starfield's navmesh marks almost no doorways. Use `inferred_doorways` and keep the word `inferred` in what you
  report.
- `selfcheck` exits 1 when a mesh is refused. In `Starfield.esm` six are, by design (see reference.md).

## From your own script

Go through the entry script (`--out` for JSON), or run against a copy in a worktree with bytecode off
(`python3 -B`, or `sys.dont_write_bytecode = True` before any import):

    import sys
    sys.dont_write_bytecode = True
    sys.path.insert(0, '<skill>/scripts/lib')
    from navmesh.world import World
    from navmesh.graph import Graph
    w = World('<Data>')
    graph = Graph(w.meshes(w.place('KreetBase01')))

A plain import from a read-only install also works: Python cannot write its cache there and goes on. Never import
an installed copy that is writable without bytecode off.

## Rules

- Caches, pictures and dumps are game data: keep them outside every repository.
- On a shared machine run one heavy job at a time and cap it:
  `systemd-run --user --scope --quiet -p MemoryMax=4G -p MemorySwapMax=0 <command>`.
- Never load a whole plugin's meshes at once; ask by place, or stream as `selfcheck.py` does.

Layouts, checks, tests and sources: [reference.md](reference.md).
