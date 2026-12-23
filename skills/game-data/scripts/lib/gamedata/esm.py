"""Plugin (ESM) files: header, groups, records, subrecords and form ids. A form is keyed 'plugin:local6'."""
import mmap
import os
import struct
import zlib

# header flags
LOCALIZED, SMALL, MEDIUM = 0x80, 0x100, 0x400
# record flags
DELETED, DISABLED, COMPRESSED = 0x20, 0x800, 0x40000
# an override that carries only the subrecords it changes
PARTIAL = 0x4000
# group types whose label is the form the records inside belong to: world, cell (and its persistent and temporary
# children), topic, quest
CHILD_GROUPS = (1, 6, 7, 8, 9, 10)
# the most a compressed record may unpack to: the largest in Starfield.esm and the DLC is 3.5 MB, the largest stored
# uncompressed 54 MB
MAX_RECORD = 1 << 26


def subrecords(body):
    """[(signature, bytes)] of a record body."""
    o, big, out = 0, None, []
    while o + 6 <= len(body):
        sig = body[o:o + 4]
        n, = struct.unpack_from('<H', body, o + 4)
        o += 6
        if sig == b'XXXX':                  # the next subrecord's size does not fit 16 bits
            big, = struct.unpack_from('<I', body, o)
            o += n
            continue
        if big is not None:
            n, big = big, None
        out.append((sig.decode('latin1'), body[o:o + n]))
        o += n
    return out


def inflate(data, size):
    """zlib `data`, declared to unpack to `size` bytes: ValueError when it holds more, or is cut short."""
    d = zlib.decompressobj()
    out = d.decompress(data, size + 1)          # never 0, which would mean no limit
    if len(out) > size or not d.eof:
        raise ValueError(f'compressed data is cut short or longer than its declared {size} bytes')
    return out


def zstr(b):
    return b.split(b'\0')[0].decode('utf-8', 'replace')


def header_flags(path):
    with open(path, 'rb') as f:
        return struct.unpack_from('<I', f.read(12), 8)[0]


class Plugin:
    def __init__(self, path, search=()):
        """`search`: further folders to look for the masters in."""
        self.path, self.name = path, os.path.basename(path)
        with open(path, 'rb') as f:
            self.m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        if self.m[:4] != b'TES4':
            raise ValueError(f'{path}: not a plugin')
        size, self.flags = struct.unpack_from('<II', self.m, 4)
        self.start = 24 + size
        self.localized = bool(self.flags & LOCALIZED)
        self.masters = [zstr(d) for s, d in subrecords(self.m[24:self.start]) if s == 'MAST']
        # Full, medium and small files are numbered separately in a file's form ids.
        self.full, self.medium, self.small = [], [], []
        folders = [os.path.dirname(os.path.abspath(path)), *search]
        for x in self.masters:
            found = find_file(folders, x)
            if not found:
                raise FileNotFoundError(f'{self.name}: master {x} not found beside it, in the Data folder or an enabled mod')
            self._class(header_flags(found)).append(x.lower())
        self._class(self.flags).append(self.name.lower())

    def _class(self, flags):
        return self.small if flags & SMALL else self.medium if flags & MEDIUM else self.full

    def gid(self, fid):
        """'plugin:local' of a form id as this file writes it, or None for 0."""
        if not fid:
            return None
        top = fid >> 24
        if top == 0xfe:
            files, i, local = self.small, (fid >> 12) & 0xfff, fid & 0xfff
        elif top == 0xfd:
            files, i, local = self.medium, (fid >> 16) & 0xff, fid & 0xffff
        else:
            files, i, local = self.full, top, fid & 0xffffff
        return f'{files[i] if i < len(files) else self.name.lower()}:{local:06x}'

    def fid(self, file, local):
        """This file's form id for `local` of `file`, or None when it does not know that file."""
        for files, make in ((self.full, lambda i: i << 24), (self.medium, lambda i: 0xfd000000 | i << 16),
                            (self.small, lambda i: 0xfe000000 | i << 12)):
            if file in files:
                return make(files.index(file)) | local

    def header(self, off):
        """(signature, data size, flags, form id) of the record at `off`."""
        return struct.unpack_from('<4sIII', self.m, off)

    def body(self, off):
        _, size, flags, _ = self.header(off)
        b = self.m[off + 24:off + 24 + size]
        if not flags & COMPRESSED:
            return b
        declared = int.from_bytes(b[:4], 'little')
        if declared > MAX_RECORD:
            raise ValueError(f'{self.name}: record at {off:#x} declares {declared} bytes, more than {MAX_RECORD}')
        out = inflate(b[4:], declared)
        if len(out) != declared:
            raise ValueError(f'{self.name}: record at {off:#x} unpacks to {len(out)} of its declared {declared} bytes')
        return out

    def walk(self):
        """Yield (record offset, parent form id or 0) for every record, without reading the bodies."""
        m = self.m
        stack = [(self.start, len(m), 0)]
        while stack:
            o, end, parent = stack.pop()
            while o < end:
                size, = struct.unpack_from('<I', m, o + 4)
                if m[o:o + 4] == b'GRUP':
                    if size < 24 or o + size > end:         # a group's size includes its own header
                        raise ValueError(f'{self.name}: group of {size} bytes at {o:#x} does not fit')
                    label, kind = struct.unpack_from('<Ii', m, o + 8)
                    stack.append((o + size, end, parent))
                    if kind in CHILD_GROUPS:
                        parent = label
                    end = o + size
                    o += 24
                else:
                    if o + 24 + size > end:
                        raise ValueError(f'{self.name}: record of {size} bytes at {o:#x} does not fit')
                    yield o, parent
                    o += 24 + size


def find_file(folders, name):
    """The file `name` in the first of `folders` that has it, whatever its case."""
    for d in folders:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
        for f in os.listdir(d or '.'):
            if f.lower() == name.lower():
                return os.path.join(d, f)
