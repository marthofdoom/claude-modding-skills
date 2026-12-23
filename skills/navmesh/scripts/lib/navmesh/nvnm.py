"""What the two NVNM layouts share: the parsed mesh, a bounded reader and the checks on one mesh.
The layouts themselves are in skyrim.py and starfield.py."""
import math
import struct

MAGIC = 0xA5E9A03C              # a u32 both games write after the version
MAX_GRID = 64


class NavmeshError(ValueError):
    pass


class Reader:
    """Reads a blob front to back; a count is checked against the bytes left before anything is allocated."""

    def __init__(self, data):
        self.data, self.o = data, 0

    def one(self, fmt):
        s = struct.Struct(fmt)
        if self.o + s.size > len(self.data):
            raise NavmeshError(f'truncated at {self.o}: {s.size} bytes of {len(self.data)}')
        v = s.unpack_from(self.data, self.o)
        self.o += s.size
        return v

    def many(self, fmt, n):
        s = struct.Struct(fmt)
        if s.size * n > len(self.data) - self.o:
            raise NavmeshError(f'truncated at {self.o}: {n} entries of {s.size} bytes do not fit')
        out = list(s.iter_unpack(self.data[self.o:self.o + s.size * n]))
        self.o += s.size * n
        return out

    def counted(self, fmt):
        return self.many(fmt, self.one('<I')[0])

    def left(self):
        return len(self.data) - self.o


class Mesh:
    """One parsed navmesh. `tris`: (v0, v1, v2). `edges`: (e0, e1, e2), edge k joining vertex k and k+1: the
    neighbor triangle, -1 for none, or, when bit k of the triangle's flags is set (an external edge), an index into
    `links`. `links`: (kind, navmesh form id, triangle, edge or None). `doors`: (triangle, door ref form id).
    Form ids are as written in the plugin; world.py turns them into 'plugin:local'."""

    def __init__(self, version, world, cell, gx, gy):
        self.version, self.world, self.cell, self.gx, self.gy = version, world, cell, gx, gy
        self.verts, self.tris, self.edges, self.flags, self.links, self.doors = [], [], [], [], [], []
        self.gid = None                                 # set by world.py
        self.stale_waypoints = 0


def header(r, version):
    """(world, cell, gx, gy) after checking version and magic."""
    ver, magic, world = r.one('<III')
    if ver != version:
        raise NavmeshError(f'NVNM version {ver}, this reader knows {version} only')
    if magic != MAGIC:
        raise NavmeshError(f'magic {magic:08X}')
    if world:
        gy, gx = r.one('<hh')
        return world, 0, gx, gy
    return 0, r.one('<I')[0], None, None


def grid(r, ntri):
    """The spatial index at the end of both layouts: u32 divisor, 8 floats, divisor^2 triangle lists."""
    div, = r.one('<I')
    if not 1 <= div <= MAX_GRID:
        raise NavmeshError(f'grid divisor {div}')
    r.one('<8f')
    for _ in range(div * div):
        for t, in r.counted('<H'):
            if t >= ntri:
                raise NavmeshError('grid triangle out of range')


def check(m):
    """Every index of a parsed mesh is in range and every coordinate a number."""
    nv, nt, nl = len(m.verts), len(m.tris), len(m.links)
    for v in m.verts:
        if not all(map(math.isfinite, v)):
            raise NavmeshError('vertex is not a number')
    for t, e, f in zip(m.tris, m.edges, m.flags):
        if max(t) >= nv:
            raise NavmeshError('vertex index out of range')
        for k in range(3):
            if f & (1 << k):
                if not 0 <= e[k] < nl:
                    raise NavmeshError('edge link index out of range')
            elif not -1 <= e[k] < nt:
                raise NavmeshError('neighbor index out of range')
    for t, _ in m.doors:
        if t >= nt:
            raise NavmeshError('door triangle out of range')


def neighbor_faults(m, eps):
    """(one-way, not the same edge) counts over the internal edges: the neighbor has no edge back, or its edge back
    does not join the same two points in the opposite direction. The games' own data holds some of both."""
    def near(a, b):
        return all(abs(x - y) <= eps for x, y in zip(m.verts[a], m.verts[b]))

    one_way = moved = 0
    for i, (t, e, f) in enumerate(zip(m.tris, m.edges, m.flags)):
        for k in range(3):
            j = e[k]
            if f & (1 << k) or j < 0:
                continue
            back = [x for x in range(3) if not m.flags[j] & (1 << x) and m.edges[j][x] == i]
            if not back:
                one_way += 1
            elif not any(near(t[k], m.tris[j][(x + 1) % 3]) and near(t[(k + 1) % 3], m.tris[j][x]) for x in back):
                moved += 1
    return one_way, moved
