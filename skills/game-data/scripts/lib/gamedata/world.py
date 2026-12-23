"""Placed references and composed base forms: a cell's contents, pack-ins and static collections expanded, and
a model's geometry from the archives."""
import struct

import numpy as np

from . import ba2
from .esm import DISABLED, subrecords
from .mesh import read_mesh
from .nif import Nif


def rotation(rx, ry, rz):
    """A placed reference's rotation: radians, clockwise about each axis, Z applied first."""
    cx, cy, cz, sx, sy, sz = *np.cos([rx, ry, rz]), *np.sin([rx, ry, rz])
    x = np.array([[1, 0, 0], [0, cx, sx], [0, -sx, cx]])
    y = np.array([[cy, 0, -sy], [0, 1, 0], [sy, 0, cy]])
    z = np.array([[cz, sz, 0], [-sz, cz, 0], [0, 0, 1]])
    return x @ y @ z


def placement(pos, rot, scale=1.0):
    m = np.eye(4)
    m[:3, :3] = rotation(*rot) * scale
    m[:3, 3] = pos
    return m


def cell_refs(gd, cell, sig='REFR'):
    """[(Ref, base 'plugin:local', 4x4 matrix, initially disabled)] of a cell. Enable parents are not followed."""
    out = []
    for r in gd.refs(sig, parent=cell):
        d = dict(r.subrecords())
        if 'NAME' in d and 'DATA' in d:
            v = struct.unpack_from('<6f', d['DATA'])
            scale = struct.unpack('<f', d['XSCL'])[0] if 'XSCL' in d else 1.0
            out.append((r, r.plugin.gid(struct.unpack_from('<I', d['NAME'])[0]), placement(v[:3], v[3:], scale),
                        bool(r.flags & DISABLED)))
    return out


def expand(gd, base, matrix=None, depth=0):
    """Yield (Ref of a base form, 4x4) for the pieces a base form is made of: the children of a pack-in's cell
    and the parts of a static collection, recursively; anything else is itself."""
    matrix = np.eye(4) if matrix is None else matrix
    r = gd.lookup(base)
    if r is None or depth > 6:
        return
    if r.type == 'PKIN':
        cell = dict(r.subrecords()).get('CNAM')
        if cell:
            for _, child, m, disabled in cell_refs(gd, r.plugin.gid(struct.unpack_from('<I', cell)[0])):
                if not disabled:
                    yield from expand(gd, child, matrix @ m, depth + 1)
        return
    if r.type == 'SCOL':
        part, parts = None, []
        for s, d in r.subrecords():
            if s == 'ONAM':
                part = r.plugin.gid(struct.unpack_from('<I', d)[0])
            elif s == 'DATA' and part:
                for i in range(0, len(d) - 27, 28):
                    v = struct.unpack_from('<7f', d, i)
                    parts.append((part, placement(v[:3], v[3:6], v[6])))
        if parts:
            for child, m in parts:
                yield from expand(gd, child, matrix @ m, depth + 1)
            return
    yield r, matrix


def model_path(ref):
    """The archive path of a base form's model, or None."""
    for s, d in ref.subrecords():
        if s == 'MODL' and b'.nif' in d.lower():
            return 'meshes/' + d.split(b'\0')[0].decode('latin1').replace('\\', '/').lower()


def mesh_archives(data_dir):
    return ba2.Archives([p for like in ('* - Meshes*', '* - Main*') for p in ba2.archive_paths(data_dir, like)])


def read_model(archives, path):
    """[{name, material, matrix, skinned, mesh}] of a .nif, highest detail; `mesh` is read_mesh's dict or None."""
    out = []
    for g in Nif(archives.read(path)).geometries():
        lod = next((x for x in g['lods'] if x), None)
        if lod is None:
            continue
        name = f"geometries/{lod['hash']}.mesh"
        out.append({'name': g['name'], 'material': g['material'], 'matrix': g['transform'], 'skinned': g['skinned'],
                    'mesh': read_mesh(archives.read(name)) if name in archives else None})
    return out


__all__ = ['cell_refs', 'expand', 'mesh_archives', 'model_path', 'placement', 'read_model', 'rotation',
           'subrecords']
