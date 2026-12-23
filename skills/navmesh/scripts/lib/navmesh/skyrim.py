"""Skyrim SE: NVNM version 12. Layout and checks follow envextract's decoder (reference.md, "Sources").

  u32 version (12), u32 magic, u32 worldspace (0 = interior); interior: u32 cell; exterior: i16 gridY, i16 gridX
  u32 n x { f32 x, y, z }                                                          vertices
  u32 n x { u16 v0, v1, v2; i16 e01, e12, e20; u16 flags; u16 cover }              triangles (16 bytes)
  u32 n x { u32 kind; u32 navmesh; u16 triangle }                                  edge links (10 bytes)
  u32 n x { u16 triangle; u32 crc; u32 door ref }                                  door links (10 bytes)
  u32 n x u16                                                                      cover triangles
  u32 divisor; 8 x f32; divisor^2 x { u32 n; n x u16 }                             spatial index
"""
from . import nvnm

GAME = 'skyrim'
VERSION = 12
# the game's own masters in load order; further ones (Creation Club) are named with --plugins
OFFICIAL = ['Skyrim.esm', 'Update.esm', 'Dawnguard.esm', 'HearthFires.esm', 'Dragonborn.esm']
SNAP_LIMIT = 140.0              # units, about 2 m: the farthest a `path` point may lie from the navmesh
EPS = 0.51                      # units (1/70 m): how far apart two shared points may be
LINK_KINDS = {0: 'portal', 1: 'ledge up', 2: 'drop', 3: 'enable portal'}
FLAG_DOOR, FLAG_WATER = 0x400, 0x200


def parse(data):
    r = nvnm.Reader(data)
    m = nvnm.Mesh(VERSION, *nvnm.header(r, VERSION))
    m.verts = r.counted('<3f')
    tris = r.counted('<3H3hHH')
    m.tris = [t[0:3] for t in tris]
    m.edges = [t[3:6] for t in tris]
    m.flags = [t[6] for t in tris]
    m.links = [(kind, mesh, tri, None) for kind, mesh, tri in r.counted('<IIH')]
    m.doors = [(tri, ref) for tri, _, ref in r.counted('<HII')]
    for t, in r.counted('<H'):
        if t >= len(tris):
            raise nvnm.NavmeshError('cover triangle out of range')
    nvnm.grid(r, len(tris))
    if r.left():
        raise nvnm.NavmeshError(f'{r.left()} bytes left over')
    nvnm.check(m)
    return m
