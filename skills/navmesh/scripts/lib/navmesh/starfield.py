"""Starfield: NVNM version 17. Worked out from the game's own files (reference.md, "Starfield layout").

  u32 version (17), u32 magic, u32 worldspace (0 = interior); interior: u32 cell; exterior: i16 gridY, i16 gridX
  u32 n x { f32 x, y, z; u32 (0 or 1, meaning unknown) }                           vertices (meters)
  u32 n x { u16 v0, v1, v2; i16 e01, e12, e20; f32 ?; u8 ?; u16 flags; u16 cover } triangles (21 bytes)
  u32 n x { u32 kind; u32 navmesh; u16 triangle; u8 edge }                         edge links (11 bytes)
  u32 n x { u16 triangle; u32 crc; u32 door ref }                                  door links (10 bytes)
  u32 n x 12 bytes                                                                 cover (not decoded)
  u32 n x { u16 ?; u16 cover index }                                               cover mapping
  u32 n x { f32 x, y, z; u16 triangle; u32 flags }                                 waypoints (18 bytes)
  u32 divisor; 8 x f32; divisor^2 x { u32 n; n x u16 }                             spatial index
  4 bytes (not decoded)
"""
from . import nvnm

GAME = 'starfield'
VERSION = 17
# the order game-data uses: every installed official plugin, BlueprintShips-*.esm left out
OFFICIAL = ['Starfield.esm', 'Constellation.esm', 'OldMars.esm', 'ShatteredSpace.esm', 'SFBGS003.esm',
            'SFBGS004.esm', 'SFBGS006.esm', 'SFBGS007.esm', 'SFBGS008.esm', 'SFBGS00D.esm', 'SFBGS047.esm',
            'SFBGS050.esm']
EPS = 0.01                      # meters
SNAP_LIMIT = 2.0                # meters: the farthest a `path` point may lie from the navmesh
LINK_KINDS = {0: 'portal'}      # no other kind occurs in the official plugins
FLAG_DOOR, FLAG_WATER = 0x400, 0    # which bit marks water is unknown
NO_TRIANGLE = 0xFFFF


def parse(data):
    r = nvnm.Reader(data)
    m = nvnm.Mesh(VERSION, *nvnm.header(r, VERSION))
    m.verts = [v[0:3] for v in r.counted('<3fI')]
    tris = r.counted('<3H3hfBHH')
    nt = len(tris)
    m.tris = [t[0:3] for t in tris]
    m.edges = [t[3:6] for t in tris]
    m.flags = [t[8] for t in tris]
    for kind, mesh, tri, edge in r.counted('<IIHB'):
        if edge > 2:
            raise nvnm.NavmeshError(f'link to edge {edge}')
        m.links.append((kind, mesh, tri, edge))
    m.doors = [(tri, ref) for tri, _, ref in r.counted('<HII')]
    ncover = len(r.counted('<12s'))
    for _, cover in r.counted('<HH'):
        if cover >= ncover:
            raise nvnm.NavmeshError('cover mapping out of range')
    # waypoints are not used here, so one that names a triangle the mesh no longer has is counted, not refused
    m.stale_waypoints = sum(tri >= nt and tri != NO_TRIANGLE for *_, tri, _flags in r.counted('<3fHI'))
    nvnm.grid(r, nt)
    if r.left() != 4:
        raise nvnm.NavmeshError(f'{r.left()} bytes after the spatial index, want 4')
    nvnm.check(m)
    return m
