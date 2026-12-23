"""Made-up plugins and navmeshes for the tests. No game data."""
import struct
import zlib


def sub(sig, data):
    if len(data) > 0xffff:
        return b'XXXX' + struct.pack('<HI', 4, len(data)) + sig + struct.pack('<H', 0) + data
    return sig + struct.pack('<H', len(data)) + data


def rec(sig, fid, subs, flags=0, compress=False):
    body = b''.join(sub(s, d) for s, d in subs)
    if compress:
        body = struct.pack('<I', len(body)) + zlib.compress(body)
        flags |= 0x40000
    return sig + struct.pack('<IIIIHH', len(body), flags, fid, 0, 44, 0) + body


def group(label, kind, content):
    label = label if isinstance(label, bytes) else struct.pack('<I', label)
    return b'GRUP' + struct.pack('<I', 24 + len(content)) + label + struct.pack('<iIHH', kind, 0, 0, 0) + content


def plugin(content, masters=(), flags=0):
    subs = [(b'HEDR', struct.pack('<fII', 1.7, 0, 0x800))] + [(b'MAST', m.encode() + b'\0') for m in masters]
    return rec(b'TES4', 0, subs, flags) + content


# A flat strip of three triangles, 0-1-2 joined in a row:  vertices (x, y)
STRIP_VERTS = [(0, 0, 0), (2, 0, 0), (0, 2, 0), (2, 2, 0), (4, 0, 0)]
# (v0, v1, v2, e01, e12, e20, flags)
STRIP_TRIS = [(0, 1, 2, -1, 1, -1, 0), (2, 1, 3, 0, 2, -1, 0), (3, 1, 4, 1, -1, -1, 0)]


def _head(version, world, cell, grid):
    b = struct.pack('<III', version, 0xA5E9A03C, world)
    return b + (struct.pack('<hh', grid[1], grid[0]) if world else struct.pack('<I', cell))


def _grid(ntri, div=1):
    cell = struct.pack('<I', ntri) + b''.join(struct.pack('<H', i) for i in range(ntri))
    return struct.pack('<I', div) + struct.pack('<8f', 1, 1, 0, 0, 0, 1, 1, 1) + cell * (div * div)


def _rows(fmt, rows):
    return struct.pack('<I', len(rows)) + b''.join(struct.pack(fmt, *r) for r in rows)


def nvnm12(verts=STRIP_VERTS, tris=STRIP_TRIS, links=(), doors=(), cover=(), world=0, cell=0, grid=(0, 0)):
    """links: (kind, navmesh, triangle); doors: (triangle, crc, ref)"""
    return (_head(12, world, cell, grid) + _rows('<3f', verts) + _rows('<3H3hHH', [(*t, 0) for t in tris])
            + _rows('<IIH', links) + _rows('<HII', doors) + _rows('<H', [(c,) for c in cover]) + _grid(len(tris)))


def nvnm17(verts=STRIP_VERTS, tris=STRIP_TRIS, links=(), doors=(), world=0, cell=0, grid=(0, 0),
           cover=1, mapping=((0, 0),), waypoints=((0, 0, 0, 0, 0),), tail=b'\x0c\0\x08\0'):
    """links: (kind, navmesh, triangle, edge)"""
    return (_head(17, world, cell, grid) + _rows('<3fI', [(*v, 1) for v in verts])
            + _rows('<3H3hfBHH', [(*t[:6], 1.0, 0, t[6], 0) for t in tris])
            + _rows('<IIHB', links) + _rows('<HII', doors) + _rows('<12s', [(b'x',)] * cover)
            + _rows('<HH', mapping) + _rows('<3fHI', waypoints) + _grid(len(tris)) + tail)


def cell_record(fid, edid, interior=True, grid=None, flags=0):
    subs = [(b'EDID', edid.encode() + b'\0'), (b'DATA', struct.pack('<H', 1 if interior else 0))]
    if grid is not None:
        subs.append((b'XCLC', struct.pack('<iiI', *grid, 0)))
    return rec(b'CELL', fid, subs, flags)


def navm(fid, nvnm, flags=0, compress=False):
    return rec(b'NAVM', fid, [(b'NVNM', nvnm)], flags, compress)


def ref(fid, base, pos, rz=0.0, teleport=None, flags=0):
    subs = [(b'NAME', struct.pack('<I', base)), (b'DATA', struct.pack('<6f', *pos, 0, 0, rz))]
    if teleport:
        subs.append((b'XTEL', struct.pack('<I6fI', teleport, 0, 0, 0, 0, 0, 0, 0)))
    return rec(b'REFR', fid, subs, flags)


def cell_children(cell, records):
    return group(cell, 6, group(cell, 9, b''.join(records)))


def interior(cells):
    """A top CELL group from [(cell record bytes, cell fid, [child records])]."""
    return group(b'CELL', 0, group(0, 2, group(0, 3, b''.join(c + cell_children(f, kids) for c, f, kids in cells))))


def world(fid, edid, persistent, cells):
    """A top WRLD group: `persistent` and each of `cells` is (cell record bytes, cell fid, [child records])."""
    inner = b''.join(c + cell_children(f, kids) for c, f, kids in [persistent] if c)
    inner += group(0, 4, group(0, 5, b''.join(c + cell_children(f, kids) for c, f, kids in cells)))
    head = rec(b'WRLD', fid, [(b'EDID', edid.encode() + b'\0')])
    return group(b'WRLD', 0, head + group(fid, 1, inner))


def base(sig, fid, edid):
    return rec(sig, fid, [(b'EDID', edid.encode() + b'\0')])


def top(sig, records):
    return group(sig, 0, b''.join(records))
