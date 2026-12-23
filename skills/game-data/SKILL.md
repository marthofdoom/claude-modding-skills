---
name: game-data
description: "Read data out of an installed Starfield (Starfield only, not Skyrim or other games) with the reader library in this skill: plugin records, localized strings and dialogue lines, game settings, BA2 archives, NIF meshes, materials and textures. Use this whenever a task needs a fact from the game files (a record value, a form id or editor id, a voice line, what a cell or pack-in contains, a file in an archive, a mesh's size), and before writing any one-off script that opens an .esm, .ba2, .strings, .nif or .mesh file, even if the user only says \"look it up in the game data\"."
---

# Game data

`scripts/lib/gamedata/` already reads the game. Use it before writing a parser; extend it when a field is missing.

## Before you use it

- **Starfield only** (porting: see "More").
- **Memory:** a typical query about 250 MB; the first use of a plugin builds its index (about 600 MB, under 10 s and
  120 MB of cache for all official ones; a changed plugin is indexed again). Meshes with materials pass 1 GB, whole
  sweeps more; collecting every `REFR` takes over 4 GB.
- **Not verified** (inferred; say so when an answer rests on one):
  - a condition's `param1_maybe_form` / `param2_maybe_form`: only that a form with that number exists, printed with
    `(guess)`;
  - the extra fields of a mod's entry in a save's plugin list;
  - which of a full, medium and small mod wins an override under `--save`;
  - without a save, `BlueprintShips-*.esm` taking the full indices after the last plugin's, Starfield's first;
  - which archive wins for the same path (game, patches, add-ons, the later one; string tables: patches,
    localization, main);
  - fields the schema knows that sit inside WRLD components may still be read onto the record.

## Run

    export GAMEDATA_DATA="<Starfield>/Data"    # required
    PY=<venv outside this skill>/bin/python    # numpy; lz4 for some archives; texture2ddecoder for textures
    SKILL=~/.claude/skills/game-data           # wherever this skill is installed
    $PY -I $SKILL/scripts/gamedata <command>

From a script of your own: run it with `-I`, set `sys.dont_write_bytecode = True` first, then
`sys.path.insert(0, '<skill>/scripts/lib')` and `from gamedata import GameData`. Nothing is written into the skill
folder.

| Variable | Meaning |
|---|---|
| `GAMEDATA_DATA` | the game's Data folder |
| `GAMEDATA_CACHE` / `--cache DIR` | index cache; default `${XDG_CACHE_HOME:-~/.cache}/gamedata` |
| `GAMEDATA_PROFILE` / `--profile DIR` | folder with `loadorder.txt` / `plugins.txt` (an MO2 profile) |
| `GAMEDATA_SAVE` / `--save FILE` | a `.sfs` save whose header gives the load order |
| `GAMEDATA_PLUGINS` | comma-separated load order; beats `GAMEDATA_SAVE` and `GAMEDATA_PROFILE`, not the options |
| `GAMEDATA_ALLOW_FALLBACK_IDS` / `--fallback-ids` | accept load order ids without a profile or save |

`LS_` works in place of `GAMEDATA_`; the `GAMEDATA_` name wins.

## Load order

The game loads every installed official plugin first, then the mods, each numbered in its own full / medium (`FD`) /
small (`FE`) sequence, so mods never move an official one.

- **Save** (`--save "<MO2>/profiles/<profile>/saves/<file>.sfs"`): exactly what that game loaded; the profile around
  it (or `--profile`, else `GAMEDATA_PROFILE`) says where the mods are. It wins over `GAMEDATA_PROFILE`. Use it
  whenever a form id comes from a log or the console and that session's save exists, and when the profile changed
  since. On a large mod list, compare a profile's order with a save before trusting it (the tests do for profiles
  beside the game).
- **Profile** (`--profile`): the mods `plugins.txt` stars, in its order (`loadorder.txt` only without one), found
  through `modlist.txt` and `overwrite/`: the order of the next launch.
- **Neither**: official plugins only. No mod is seen, and load order ids outside `00xxxxxx` are refused
  (`plugin:local` and editor ids work).

A partial-form override is merged onto the last full record and marked `partial_merged`. An `LCTN`'s `AC**` lists
keep every plugin's additions (entries may repeat; `RC**` removals are not applied). `Ref.subrecords()` is the
winning copy's own bytes, not merged.

## Recipes

Records (`get` also takes a placed `REFR` or `ACHR` editor id):

    $PY -I $SKILL/scripts/gamedata get DefaultCombatStyle            # editor id
    $PY -I $SKILL/scripts/gamedata get 0000334D                      # load order id (mods: --save or --profile)
    $PY -I $SKILL/scripts/gamedata get starfield.esm:00334d          # plugin:local, the library's key
    $PY -I $SKILL/scripts/gamedata records CSTY --where 'general.offensive_mult>0.8'
    $PY -I $SKILL/scripts/gamedata records NPC_ --where 'edid~Spacer' --where 'race~HumanRace' --limit 20

`--where` takes `field~regex`, `=`, `!=`, `<`, `>`; dotted fields reach into structs and lists, flags take
`true`/`false`, a form matches by id or editor id. `--full` prints decoded records; undecoded subrecords are listed
by signature (`--raw`: hex; those of a component block under `_components`).

`gmst '^fJump'` shows each setting's winning value (`--all`: every plugin's). Settings no plugin sets keep the
executable's defaults and are not listed.

Dialogue: a `DIAL` topic has a quest and a four-letter subtype; its `INFO` records hold the lines.

    $PY -I $SKILL/scripts/gamedata records DIAL --parent DialogueGenericSpacers --where subtype_code=NOTA --full
    $PY -I $SKILL/scripts/gamedata records INFO --parent <topic form> --full

`gd.responses(info)` also follows a borrowed line (`shared_info`). Conditions say who speaks; their functions are
numbers, so compare with a line whose speaker you know. An actor with a level multiplier has `config.level_mult`
instead of `config.level`. A string by id: `strings 0x1234 --plugin ShatteredSpace.esm` (ids belong to one plugin).

A cell's contents, or what a pack-in is made of:

    gd = GameData()
    world.cell_refs(gd, gd.find('<cell editor id>').gid)    # [(Ref, base, 4x4, disabled)]
    for piece, matrix in world.expand(gd, gd.find('PI_AK_FarmIrrigationArm_01').gid): ...

Archives (`--archive 'Starfield - Meshes*'` narrows and is much faster; textures come out as `.dds`):

    $PY -I $SKILL/scripts/gamedata ba2 ls 'pipeindspt_end01c'
    $PY -I $SKILL/scripts/gamedata ba2 x 'pipeindspt_end01c\.nif' --out <folder outside every repository>

**`ba2` and the mesh readers see only the `*.ba2` in the Data folder:** mods' archives and all loose files are not
read and `GAMEDATA_PROFILE` is ignored, so a mesh or texture a mod replaces comes out vanilla.

Mesh and material:

    from gamedata import ba2, materials, world
    arc = world.mesh_archives(gd.data)
    parts = world.read_model(arc, world.model_path(piece))  # name, material, matrix, mesh{positions, triangles, uvs}
    cdb = ba2.Archive(os.path.join(gd.data, 'Starfield - Materials.ba2')).read(materials.DATABASE)
    mat = materials.MaterialDB(cdb).material(parts[0]['material'])
    tex = ba2.Archives(ba2.archive_paths(gd.data, '*Textures*'))
    rgba = materials.decode_texture(tex, mat['color'])

Positions are meters in the model's frame; apply the part's matrix, then the placement's.

## Rules

- Run Python on game files with `-I`.
- Extracted files, caches and dumps stay outside every repository (`ba2 x` refuses a git work tree).
- Public outputs may carry game DATA (numbers, settings, record values, names, short dialogue lines) but never
  asset FILES (meshes, textures, sounds, animations).
- On a shared machine, run one heavy reader at a time and cap big jobs:
  `systemd-run --user --scope --quiet -p MemoryMax=6G -p MemorySwapMax=0 <command>`.
- Iterate `gd.refs(type)` / `gd.records(type)`; never collect every `REFR` (5 million) in a list. Ask for one cell's
  with `parent=`.

## More

[reference.md](reference.md): adding a record schema (read before changing the library), what is not read (read before
concluding the game lacks something), porting to Skyrim, and where the format layouts come from.
