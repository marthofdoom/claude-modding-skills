"""Readers for an installed Starfield: plugins, string tables, BA2 archives, NIF/.mesh geometry and materials.

Own code, MIT. Read-only on the game. Whatever it extracts or caches is derived from game files: keep it outside
every repository. Starfield only. See the skill's SKILL.md, two folders up.

    from gamedata import GameData
    gd = GameData()                              # GAMEDATA_DATA names the Data folder
    gd.get('gJumpHeight')                        # a record by editor id, 'plugin:local' or load order form id
    for rec in gd.records('CSTY'):               # winning records of one type, decoded one at a time
        rec['edid'], rec['general']['offensive_mult']
"""
import sys

sys.dont_write_bytecode = True      # nothing may be written beside the code; set it before importing, too

from .db import GameData  # noqa: E402

__all__ = ['GameData']
