"""Plugin files of both games: header, groups, records, subrecords and form ids. A form is keyed 'plugin:local6'.

A trimmed copy of the record walk of this repository's game-data skill (reference.md, "Sources"), so that this
skill works alone. Every size read from a file is checked before it is used.
"""
import mmap
import os
import struct
import zlib

# header flags
SMALL, MEDIUM = 0x100, 0x400        # Starfield
LIGHT = 0x200                       # Skyrim (ESL)
# record flags
DELETED, PERSISTENT, DISABLED, COMPRESSED = 0x20, 0x400, 0x800, 0x40000
# an override that carries only the subrecords it changes (read here for CELL and WRLD only)
PARTIAL = 0x4000
# the most a compressed record may unpack to (the largest in Starfield.esm and its DLC is 3.5 MB); parsed, a mesh
# takes many times its size in memory
MAX_RECORD = 1 << 24
# a walk gives the mapped pages behind it back every this many bytes, so that memory does not grow with the file
RELEASE = 1 << 25


class PluginError(ValueError):
    pass


def subrecords(body):
    """[(signature, bytes)] of a record body."""
    o, big, out = 0, None, []
    while o + 6 <= len(body):
        sig = body[o:o + 4]
        n, = struct.unpack_from('<H', body, o + 4)
        o += 6
        if sig == b'XXXX':                  # the next subrecord's size does not fit 16 bits
            if n != 4 or o + 4 > len(body):
                raise PluginError('bad XXXX subrecord')
            big, = struct.unpack_from('<I', body, o)
            o += n
            continue
        if big is not None:
            n, big = big, None
        if o + n > len(body):
            raise PluginError(f'subrecord {sig!r} of {n} bytes runs past its record')
        out.append((sig.decode('latin1'), body[o:o + n]))
        o += n
    if o != len(body) or big is not None:
        raise PluginError('record body ends inside a subrecord')
    return out


def inflate(data, size):
    """zlib `data`, declared to unpack to `size` bytes: PluginError when it holds more, less, or is cut short."""
    if size > MAX_RECORD:
        raise PluginError(f'record declares {size} bytes, more than {MAX_RECORD}')
    d = zlib.decompressobj()
    try:
        out = d.decompress(data, size + 1)      # never 0, which would mean no limit
    except zlib.error as e:
        raise PluginError(f'bad compressed record: {e}')
    if len(out) != size or not d.eof:
        raise PluginError(f'compressed data is cut short or not its declared {size} bytes')
    return out


def zstr(b):
    return b.split(b'\0')[0].decode('utf-8', 'replace')


def find_file(folders, name):
    """The file `name` in the first of `folders` that has it, whatever its case."""
    for d in folders:
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
        if os.path.isdir(d or '.'):
            for f in os.listdir(d or '.'):
                if f.lower() == name.lower():
                    return os.path.join(d, f)


def header_flags(path):
    with open(path, 'rb') as f:
        head = f.read(12)
    if len(head) < 12 or head[:4] != b'TES4':
        raise PluginError(f'{path}: not a plugin')
    return struct.unpack_from('<I', head, 8)[0]


class Plugin:
    def __init__(self, path, game, search=()):
        """`game`: 'skyrim' or 'starfield' (they number form ids differently). `search`: further folders to look
        for Starfield masters in, whose headers say how they are numbered."""
        self.path, self.name, self.game = path, os.path.basename(path), game
        self.flags = header_flags(path)
        with open(path, 'rb') as f:
            self.m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        if len(self.m) < 24:
            raise PluginError(f'{self.name}: cut short')
        size, = struct.unpack_from('<I', self.m, 4)
        self.start = 24 + size
        if self.start > len(self.m):
            raise PluginError(f'{self.name}: header record does not fit')
        self.masters = [zstr(d) for s, d in subrecords(self.m[24:self.start]) if s == 'MAST']
        me = self.name.lower()
        if game == 'starfield':
            # full, medium and small files are numbered separately in a file's form ids
            self.full, self.medium, self.small = [], [], []
            folders = [os.path.dirname(os.path.abspath(path)), *search]
            for x in self.masters:
                found = find_file(folders, x)
                if not found:
                    raise FileNotFoundError(f'{self.name}: master {x} not found (give its folder with --mod-dir)')
                self._class(header_flags(found)).append(x.lower())
            self._class(self.flags).append(me)
        else:
            self.light = bool(self.flags & LIGHT) or me.endswith('.esl')

    def _class(self, flags):
        return self.small if flags & SMALL else self.medium if flags & MEDIUM else self.full

    def gid(self, fid):
        """'plugin:local' of a form id as this file writes it, or None for 0."""
        if not fid:
            return None
        top = fid >> 24
        me = self.name.lower()
        if self.game != 'starfield':
            if top < len(self.masters):
                return f'{self.masters[top].lower()}:{fid & 0xffffff:06x}'
            return f'{me}:{fid & (0xfff if self.light else 0xffffff):06x}'
        if top == 0xfe:
            files, i, local = self.small, (fid >> 12) & 0xfff, fid & 0xfff
        elif top == 0xfd:
            files, i, local = self.medium, (fid >> 16) & 0xff, fid & 0xffff
        else:
            files, i, local = self.full, top, fid & 0xffffff
        return f'{files[i] if i < len(files) else me}:{local:06x}'

    def header(self, off):
        """(signature, data size, flags, form id) of the record at `off`."""
        return struct.unpack_from('<4sIII', self.m, off)

    def body(self, off):
        _, size, flags, _ = self.header(off)
        b = self.m[off + 24:off + 24 + size]
        if len(b) != size:
            raise PluginError(f'{self.name}: record at {off:#x} is cut short')
        if not flags & COMPRESSED:
            return b
        if size < 4:
            raise PluginError(f'{self.name}: compressed record at {off:#x} is too short')
        return inflate(b[4:], int.from_bytes(b[:4], 'little'))

    def head_of(self, off, sig, want):
        """The first `want` bytes of subrecord `sig` of the record at `off`, or None; inflates no more than it must."""
        _, size, flags, _ = self.header(off)
        if flags & COMPRESSED and size > 4:
            d = zlib.decompressobj()
            try:
                part = d.decompress(self.m[off + 28:off + 24 + size], 256)
            except zlib.error as e:
                raise PluginError(f'{self.name}: bad compressed record at {off:#x}: {e}')
            o = _start_of(part, sig)
            if o is not None and o + want <= len(part):
                return part[o:o + want]
        for s, data in subrecords(self.body(off)):
            if s == sig:
                return data[:want]

    def walk(self, tops=None, skip_cell=None):
        """Yield (record offset, world form id, cell form id, top group label) for every record inside the top
        groups `tops` (labels; None: all), without reading the bodies. A cell's children group is passed over when
        skip_cell(cell form id) is true. Ids are as written in the file, 0 for none."""
        m = self.m
        o, n = self.start, len(m)
        while o < n:
            size = self._group(o, n)
            label = m[o + 8:o + 12]
            if tops is None or label in tops:
                yield from self._inside(o + 24, o + size, label, skip_cell)
            o += size

    def release(self, start=0, length=None):
        """Drop mapped pages from this process; they are read again from the file when next asked for."""
        if hasattr(mmap, 'MADV_DONTNEED'):
            self.m.madvise(mmap.MADV_DONTNEED, start, len(self.m) - start if length is None else length)

    def _group(self, o, end):
        """The size of the group at `o`, checked."""
        if o + 24 > end or self.m[o:o + 4] != b'GRUP':
            raise PluginError(f'{self.name}: no group header at {o:#x}')
        size, = struct.unpack_from('<I', self.m, o + 4)
        if size < 24 or o + size > end:         # a group's size includes its own header
            raise PluginError(f'{self.name}: group of {size} bytes at {o:#x} does not fit')
        return size

    def _inside(self, o, end, top, skip_cell):
        m = self.m
        stack = [(o, end, 0, 0)]
        done = o - o % mmap.PAGESIZE
        while stack:
            o, end, world, cell = stack.pop()
            while o < end:
                if o - done >= RELEASE:
                    n = (o - done) - (o - done) % mmap.PAGESIZE
                    self.release(done, n)
                    done += n
                if o + 24 > end:
                    raise PluginError(f'{self.name}: cut short at {o:#x}')
                size, = struct.unpack_from('<I', m, o + 4)
                if m[o:o + 4] == b'GRUP':
                    size = self._group(o, end)
                    label, kind = struct.unpack_from('<Ii', m, o + 8)
                    if kind == 6 and skip_cell and skip_cell(label):
                        o += size
                        continue
                    stack.append((o + size, end, world, cell))      # what follows the group
                    if kind == 1:
                        world = label
                    elif kind in (6, 8, 9, 10):
                        cell = label
                    end = o + size
                    o += 24
                else:
                    if o + 24 + size > end:
                        raise PluginError(f'{self.name}: record of {size} bytes at {o:#x} runs past its group')
                    yield o, world, cell, top
                    o += 24 + size


def _start_of(body, sig):
    """Where subrecord `sig`'s data starts in a (possibly cut) record body, or None."""
    o = 0
    while o + 6 <= len(body):
        s = body[o:o + 4].decode('latin1')
        n, = struct.unpack_from('<H', body, o + 4)
        o += 6
        if s == sig:
            return o
        if s == 'XXXX':
            if o + 10 > len(body):
                return None
            big, = struct.unpack_from('<I', body, o)
            s = body[o + 4:o + 8].decode('latin1')
            o += 10
            if s == sig:
                return o
            n = big
        o += n
