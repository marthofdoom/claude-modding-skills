"""Readers for the navmeshes (NAVM / NVNM) of Skyrim SE and Starfield, straight from the plugin files.

Own code, MIT. Read-only on the game; standard library only. Whatever it extracts or caches is derived from game
files: keep it outside every repository. See the skill's SKILL.md, two folders up.

    from navmesh.world import World
    w = World('<Data folder>')                   # the game is told by Skyrim.esm / Starfield.esm
    for mesh in w.meshes(w.place('<cell or worldspace editor id>')):
        mesh.verts, mesh.tris, mesh.doors
"""
import sys

sys.dont_write_bytecode = True      # nothing may be written beside the code; set it before importing, too
