"""Starfield .mesh reader: positions (meters), triangle indices, first UV set, normals."""
import struct

import numpy as np


def read_mesh(b):
    version, nindex = struct.unpack_from('<II', b, 0)
    if version not in (1, 2):
        raise ValueError(f'.mesh version {version}')
    o = 8
    tris = np.frombuffer(b, '<u2', nindex, o).reshape(-1, 3)
    o += 2 * nindex
    scale, _, nvert = struct.unpack_from('<fII', b, o)
    o += 12
    pos = np.frombuffer(b, '<i2', nvert * 3, o).reshape(-1, 3) / 32767.0 * scale
    o += 6 * nvert

    def array(dtype, width):
        nonlocal o
        n, = struct.unpack_from('<I', b, o)
        o += 4
        if n not in (0, nvert):
            raise ValueError(f'.mesh stream of {n} entries for {nvert} vertices')
        a = np.frombuffer(b, dtype, n * width, o).reshape(-1, width)
        o += a.nbytes
        return a

    uv = array('<f2', 2).astype(np.float32)
    array('<f2', 2)                         # second UV set
    array('<u4', 1)                         # colors
    packed = array('<u4', 1)[:, 0]
    normals = np.stack([(packed >> s) & 1023 for s in (0, 10, 20)], 1) / 511.5 - 1.0
    if len(tris) and tris.max() >= nvert:
        raise ValueError('.mesh index out of range')
    return {'positions': pos.astype(np.float32), 'triangles': tris.astype(np.uint32), 'uvs': uv,
            'normals': normals.astype(np.float32)}
