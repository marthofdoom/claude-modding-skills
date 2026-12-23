"""Base-color textures of materials: the compiled material database (.cdb) and DX10 texture archives.

    arc = Archive(os.path.join(data, 'Starfield - Materials.ba2'))
    db = MaterialDB(arc.read(DATABASE))
    db.material('materials/.../x.mat')['color']          # a textures/... path
    decode_texture(Archives(archive_paths(data, '*Textures*')), that_path)

Only layer 0 of a material is read: its color and opacity textures (or replacement colors), tint and UV
scale/offset. Blend layers, masks, decal blending and emissive are not applied.
"""
import struct
import zlib

import numpy as np

SLOT_COLOR, SLOT_OPACITY = 0, 2
MAX_TEXTURE = 512         # longest side of the mip decoded
DATABASE = 'materials/materialsbeta.cdb'
# DXGI format: (texture2ddecoder function, bytes a block); 28 and 29 are plain RGBA
BC = {71: ('decode_bc1', 8), 72: ('decode_bc1', 8), 77: ('decode_bc3', 16), 78: ('decode_bc3', 16),
      80: ('decode_bc4', 8), 83: ('decode_bc5', 16), 98: ('decode_bc7', 16), 99: ('decode_bc7', 16)}
ROOT = 0xffffffff
BUILTIN = 0xffffff00


def crc(text):
    """Bethesda's resource CRC: CRC-32 with a zero start value and no final inversion."""
    return (~zlib.crc32(text.encode('latin1'), 0xffffffff)) & 0xffffffff


def resource_id(path):
    """(file, ext, dir) of a 'materials/...mat' path."""
    path = path.replace('\\', '/').lower()
    folder, _, name = path.rpartition('/')
    stem, _, ext = name.rpartition('.')
    return crc(stem), struct.unpack('<I', ext.encode().ljust(4, b'\0'))[0], crc(folder.replace('/', '\\'))


class MaterialDB:
    def __init__(self, data):
        self.b = data
        if data[:4] != b'BETH':
            raise ValueError('not a component database')
        o = 16
        size, = struct.unpack_from('<I', data, o + 4)
        self.strt = data[o + 8:o + 8 + size]
        o += 8 + size
        self.classes, streams = {}, []
        objects = components = None
        while o < len(data):
            sig = data[o:o + 4]
            size, = struct.unpack_from('<I', data, o + 4)
            if sig == b'CLAS':
                self._class(o + 8)
            elif sig in (b'OBJT', b'DIFF'):
                streams.append(o)
            elif sig == b'LIST':
                elem, count = struct.unpack_from('<II', data, o + 8)
                name = self.string(elem)
                if name.endswith('::ObjectInfo'):
                    objects = (o + 16, count)
                elif name.endswith('::ComponentInfo'):
                    components = (o + 16, count)
            o += 8 + size
        info = np.frombuffer(data, np.dtype([('file', '<u4'), ('ext', '<u4'), ('dir', '<u4'), ('dbid', '<u4'),
                                             ('parent', '<u4'), ('pp', 'V12'), ('has', 'u1')]),
                             objects[1], objects[0])
        self.parent = dict(zip(info['dbid'].tolist(), info['parent'].tolist()))
        self.by_path = {(f, e, d): i for f, e, d, i in
                        zip(info['file'].tolist(), info['ext'].tolist(), info['dir'].tolist(), info['dbid'].tolist())}
        comp = np.frombuffer(data, np.dtype([('obj', '<u4'), ('index', '<u2'), ('type', '<u2')]), components[1],
                             components[0])
        # the first two streams are the database's own header objects
        self.streams = streams[2:]
        if len(self.streams) != len(comp):
            raise ValueError(f'{len(self.streams)} component streams for {len(comp)} components')
        self.order = np.argsort(comp['obj'], kind='stable')
        self.obj_sorted = comp['obj'][self.order]
        self.index = comp['index']
        self._cache = {}

    def string(self, x):
        if x >= BUILTIN:
            return '#%d' % (x & 0xff)
        return self.strt[x:self.strt.index(b'\0', x)].decode('latin1')

    def _class(self, o):
        name, _, flags, n = struct.unpack_from('<IIHH', self.b, o)
        fields = [struct.unpack_from('<IIHH', self.b, o + 12 + 12 * k)[:2] for k in range(n)]
        self.classes[self.string(name)] = [(self.string(a), self.string(t)) for a, t in fields]

    # value readers: (value, next offset). Lists, maps and user classes are not needed here.
    FIXED = {'#8': '<b', '#9': '<B', '#10': '<h', '#11': '<H', '#12': '<i', '#13': '<I', '#14': '<q', '#15': '<Q',
             '#16': '<?', '#17': '<f', '#18': '<d'}

    def _value(self, kind, o, diff):
        if kind == '#2':
            n, = struct.unpack_from('<H', self.b, o)
            return self.b[o + 2:o + 2 + n].split(b'\0')[0].decode('latin1'), o + 2 + n
        if kind in self.FIXED:
            f = self.FIXED[kind]
            return struct.unpack_from(f, self.b, o)[0], o + struct.calcsize(f)
        fields = self.classes[kind]
        out = {}
        if diff:
            while True:
                i, = struct.unpack_from('<h', self.b, o)
                o += 2
                if i < 0:
                    return out, o
                out[fields[i][0]], o = self._value(fields[i][1], o, diff)
        for name, t in fields:
            out[name], o = self._value(t, o, diff)
        return out, o

    def component(self, i):
        o = self.streams[i]
        diff = self.b[o:o + 4] == b'DIFF'
        name = self.string(struct.unpack_from('<I', self.b, o + 8)[0])
        try:
            value, _ = self._value(name, o + 12, diff)
        except (KeyError, IndexError, struct.error):
            value = {}
        return name, value

    def components(self, dbid, depth=0):
        """{(class, index): value} of an object, what it inherits from its parent included."""
        if dbid in self._cache:
            return self._cache[dbid]
        out = {}
        parent = self.parent.get(dbid, 0)
        if parent and parent != dbid and depth < 16:
            out = dict(self.components(parent, depth + 1))
        a, b = np.searchsorted(self.obj_sorted, np.array([dbid, dbid + 1], self.obj_sorted.dtype))
        for i in self.order[a:b].tolist():
            name, value = self.component(i)
            key = name, int(self.index[i])
            out[key] = _merge(out.get(key), value)
        self._cache[dbid] = out
        return out

    def _ref(self, comps, cls, index=0):
        v = comps.get((cls, index))
        x = v and v.get('ID', {}).get('Value')
        return None if x in (None, 0, ROOT) else x

    def material(self, path):
        """{'color': texture path or None, 'opacity': path or None, 'tint': rgba, 'uv': (sx, sy, ox, oy),
        'flat': rgba or None} of a .mat path, or None when the database has no such material."""
        dbid = self.by_path.get(resource_id(path))
        if dbid is None:
            return None
        top = self.components(dbid)
        layers = sorted(i for c, i in top if c == 'BSMaterial::LayerID')
        out = {'color': None, 'opacity': None, 'tint': (1.0, 1.0, 1.0, 1.0), 'uv': (1.0, 1.0, 0.0, 0.0),
               'flat': None}
        layer = self._ref(top, 'BSMaterial::LayerID', layers[0]) if layers else None
        if layer is None:
            return out
        lc = self.components(layer)
        mat = self._ref(lc, 'BSMaterial::MaterialID')
        if mat is not None:
            mc = self.components(mat)
            out['tint'] = _rgba(mc.get(('BSMaterial::Color', 0)), out['tint'])
            tex = self._ref(mc, 'BSMaterial::TextureSetID')
            if tex is not None:
                tc = self.components(tex)
                for slot, key in ((SLOT_COLOR, 'color'), (SLOT_OPACITY, 'opacity')):
                    f = tc.get(('BSMaterial::MRTextureFile', slot), {}).get('FileName')
                    if f:
                        out[key] = texture_name(f)
                rep = tc.get(('BSMaterial::TextureReplacement', SLOT_COLOR))
                if not out['color'] and rep and rep.get('Enabled'):
                    out['flat'] = _rgba(rep.get('Color'), None)
        uv = self._ref(lc, 'BSMaterial::UVStreamID')
        if uv is not None:
            uc = self.components(uv)
            s = (uc.get(('BSMaterial::Scale', 0)) or {}).get('Value') or {}
            t = (uc.get(('BSMaterial::Offset', 0)) or {}).get('Value') or {}
            out['uv'] = (s.get('x', 1.0) or 1.0, s.get('y', 1.0) or 1.0, t.get('x', 0.0), t.get('y', 0.0))
        return out


def _merge(old, new):
    if not isinstance(old, dict) or not isinstance(new, dict):
        return new
    out = dict(old)
    for k, v in new.items():
        out[k] = _merge(out.get(k), v)
    return out


def _rgba(comp, default):
    v = comp.get('Value', comp) if comp else None
    if not v:
        return default
    return tuple(float(v.get(k, 1.0 if k == 'w' else 0.0)) for k in 'xyzw')


def texture_name(path):
    path = path.replace('\\', '/').lower().lstrip('/')
    if path.startswith('data/'):
        path = path[5:]
    return path if path.startswith('textures/') else 'textures/' + path


def decode_texture(archives, name, largest=MAX_TEXTURE):
    """(h, w, 4) uint8 RGBA of the largest mip no side of which passes `largest`, or None. `archives` is a
    ba2.Archives over DX10 archives."""
    a = archives.where.get(name)
    if a is None or a.kind != 'DX10':
        return None
    height, width, _, fmt, _, chunks = a.entries[name]
    level = 0
    while max(width >> level, height >> level) > largest:
        level += 1
    raw_rgba = fmt in (28, 29)
    if not raw_rgba and fmt not in BC:
        return None
    for off, packed, size, first, last, _ in chunks:
        if first <= level <= last:
            break
    else:
        return None
    data = a.chunk(off, packed, size)

    def span(k):
        w, h = max(width >> k, 1), max(height >> k, 1)
        return w, h, w * h * 4 if raw_rgba else max((w + 3) // 4, 1) * max((h + 3) // 4, 1) * BC[fmt][1]

    skip = sum(span(k)[2] for k in range(first, level))
    w, h, n = span(level)
    block = data[skip:skip + n]
    if len(block) != n:
        return None
    if raw_rgba:
        return np.frombuffer(block, np.uint8).reshape(h, w, 4).copy()
    import texture2ddecoder
    pw, ph = (w + 3) // 4 * 4, (h + 3) // 4 * 4
    img = np.frombuffer(getattr(texture2ddecoder, BC[fmt][0])(block, pw, ph), np.uint8)
    img = img.reshape(ph, pw, 4)[:h, :w, [2, 1, 0, 3]]      # the decoder writes BGRA
    return img.copy()
