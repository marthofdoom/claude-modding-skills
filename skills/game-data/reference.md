# Game data: extending, gaps, sources

## Add a record schema

1. List the raw subrecords of a few records (`gd.find(x).subrecords()`). xEdit's Starfield definitions are a guide
   to names; check every size against the data.
2. Add the type to `SCHEMA` in `scripts/lib/gamedata/schema.py`, field kinds as described at its top; a repeating
   block is a `G`.
3. Decode every record of the type: no `_rest`, `_repeated` or unexpected `_other`, and one value you know from
   elsewhere comes out right.
4. Add a test in `scripts/lib/gamedata/tests/` (made-up data only, never records or files from the game), see it fail
   on a planted bug, then run `$PY -I $SKILL/scripts/lib/gamedata/tests/test_gamedata.py`. Change the code in the
   skill's own repository, not in an installed copy.

## Known gaps

- Condition functions are numbers, so whether a parameter is a form or a value is not decoded.
- Mod archives and loose files (see "Archives"); scripts (`VMAD`), navmeshes, terrain, voice, sound, animations.
- `NPC_` looks, `AIDT` and template inheritance (`TPLT`: read the template yourself); `RACE` beyond name, keywords,
  properties; `WEAP` audio, turret, charge, mod templates (a repeated `name` lands in `_repeated`); `CSTY` space
  settings; `PNDT` temperature, density, atmosphere; `LCTN` reference lists.
- `world.cell_refs` ignores enable parents. `world.expand` keeps stray children far outside a pack-in's bounds, and
  marker pieces.
- `BlueprintShips-*.esm` are never read: their ids are refused as `unsupported (BlueprintShips)`.
- Medium mods are tested only with made-up data: the only medium plugins installed here are official ones
  (`SFBGS003.esm`, `SFBGS006.esm`).

## Porting to Skyrim

A port needs a BSA reader, the older NIF version, Skyrim's record layouts and official plugin list. Accept it only
when the load order derived from an MO2 profile matches the plugin lists in real save headers on big mod lists.

## Sources

Own code, MIT. The BA2, NIF, `.mesh` and `.cdb` layouts were not worked out from the files alone: the AI that wrote
the readers used what it already knew of these formats from community documentation (no particular source can be
named) and checked it against the game files; no other tool's source or format file was opened or copied. Field
names follow xEdit's (MPL-2.0); no xEdit code is used.
