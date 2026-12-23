"""NIF (20.2.0.7, Starfield) block reader: node transforms, BSGeometry blocks, mesh hashes, material paths."""
import struct

import numpy as np


class Reader:
    def __init__(self, b, o=0):
        self.b, self.o = b, o

    def take(self, fmt):
        v = struct.unpack_from('<' + fmt, self.b, self.o)
        self.o += struct.calcsize('<' + fmt)
        return v

    def u32(self):
        return self.take('I')[0]

    def sized(self, width='I'):
        n = self.take(width)[0]
        s = self.b[self.o:self.o + n]
        self.o += n
        return s.rstrip(b'\0').decode('latin1')


class Nif:
    def __init__(self, data):
        if not data.startswith(b'Gamebryo File Format'):
            raise ValueError('not a NIF')
        r = Reader(data, data.index(b'\n') + 1)
        version, _, _, count, stream = r.take('IBIII')
        if version != 0x14020007:
            raise ValueError(f'NIF version {version:#x}')
        r.sized('B')                      # author
        if stream > 130:
            r.u32()
        if stream < 131:
            r.sized('B')                  # process script
        r.sized('B')                      # export script
        if stream >= 103:
            r.sized('B')                  # max file path
        types = [r.sized() for _ in range(r.take('H')[0])]
        kinds = r.take(f'{count}H')
        sizes = r.take(f'{count}I')
        nstr, _ = r.take('II')
        self.strings = [r.sized() for _ in range(nstr)]
        ngroups = r.u32()
        r.o += 4 * ngroups
        self.blocks = []
        for k, size in zip(kinds, sizes):
            self.blocks.append((types[k & 0x7fff], data[r.o:r.o + size]))
            r.o += size

    def name(self, i):
        return self.strings[i] if 0 <= i < len(self.strings) else ''

    def av_object(self, r):
        """NiObjectNET + NiAVObject: name, flags and local 4x4 transform."""
        name, extra = r.take('iI')
        r.o += 4 * extra
        r.take('i')                       # controller
        flags = r.u32()
        t = r.take('3f')
        rot = np.array(r.take('9f')).reshape(3, 3)
        scale, _ = r.take('fi')           # scale, collision object
        m = np.eye(4)
        m[:3, :3] = rot * scale
        m[:3, 3] = t
        return self.name(name), flags, m

    def node(self, i):
        kind, body = self.blocks[i]
        r = Reader(body)
        name, flags, m = self.av_object(r)
        n = r.u32()
        if n > len(self.blocks):
            raise ValueError(f'{self.blocks[i][0]}: unsupported node layout')
        children = r.take(f'{n}i')
        return name, flags, m, children

    def geometry(self, i):
        r = Reader(self.blocks[i][1])
        name, flags, m = self.av_object(r)
        box = r.take('10f')[4:]           # bounding sphere, then box: center and half extents
        skin, shader, _ = r.take('3i')
        lods = []
        for _ in range(4):
            if not r.take('B')[0]:
                lods.append(None)
                continue
            indices, vertices, mesh_flags = r.take('3I')
            if flags & 0x200:
                raise ValueError('inline geometry is not supported')
            lods.append({'hash': r.sized().replace('\\', '/').lower(), 'indices': indices, 'vertices': vertices,
                         'flags': mesh_flags})
        material = ''
        if 0 <= shader < len(self.blocks):
            material = self.name(Reader(self.blocks[shader][1]).take('i')[0])
        return {'name': name, 'flags': flags, 'transform': m, 'material': material.replace('\\', '/'), 'lods': lods,
                'skinned': skin >= 0,
                'box': box}

    def geometries(self):
        """Every visible BSGeometry with its transform in the frame the game places.

        The transform stored on block 0, the root, is not applied: `OBND` and vanilla placements ignore it."""
        children = set()
        for i, (kind, _) in enumerate(self.blocks):
            if kind.endswith('Node'):
                children.update(self.node(i)[3])
        out = []
        stack = [(i, np.eye(4)) for i, (kind, _) in enumerate(self.blocks)
                 if i not in children and (kind.endswith('Node') or kind == 'BSGeometry')]
        seen = set()
        while stack:
            i, parent = stack.pop()
            if i < 0 or i >= len(self.blocks) or i in seen:
                continue
            seen.add(i)
            kind = self.blocks[i][0]
            if kind == 'BSGeometry':
                g = self.geometry(i)
                if g['flags'] & 1 or 'editormarker' in g['name'].lower():     # hidden
                    continue
                g['transform'] = parent @ g['transform']
                g['block'] = i
                out.append(g)
            elif kind.endswith('Node'):
                name, flags, m, kids = self.node(i)
                if flags & 1 or 'editormarker' in name.lower():
                    continue
                if i == 0:
                    m = np.eye(4)
                stack += [(k, parent @ m) for k in reversed(kids)]
        return sorted(out, key=lambda g: g['block'])
