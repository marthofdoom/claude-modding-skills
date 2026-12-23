"""BA2 archives (BTDX): GNRL (files) and DX10 (textures, rebuilt as .dds). List, read and extract."""
import glob
import mmap
import os
import struct

from .esm import inflate


def _inflate(data, size, method):
    if method == 3:
        import lz4.block
        return lz4.block.decompress(data, uncompressed_size=size)
    return inflate(data, size)


class Archive:
    def __init__(self, path):
        self.path = path
        with open(path, 'rb') as f:
            self.m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        magic, ver, kind, count, names_at = struct.unpack_from('<4sI4sIQ', self.m, 0)
        if magic != b'BTDX' or kind not in (b'GNRL', b'DX10'):
            raise ValueError(f'{path}: not a BTDX GNRL or DX10 archive')
        self.kind = kind.decode()
        o = 24 + (8 if ver >= 2 else 0)
        self.method = 0
        if ver >= 3:
            self.method, = struct.unpack_from('<I', self.m, o)
            o += 4
        records = []
        if self.kind == 'GNRL':
            for i in range(count):
                _, _, _, _, off, packed, size, _ = struct.unpack_from('<I4sIIQIII', self.m, o + i * 36)
                records.append((off, packed, size))
        else:
            for _ in range(count):
                _, _, _, _, nchunks, _, height, width, mips, fmt, flags = struct.unpack_from('<I4sIBBHHHBBH',
                                                                                             self.m, o)
                o += 24
                chunks = [struct.unpack_from('<QIIHHI', self.m, o + 24 * k) for k in range(nchunks)]
                o += 24 * nchunks
                records.append((height, width, mips, fmt, flags, chunks))
        self.entries = {}
        q = names_at
        for rec in records:
            n, = struct.unpack_from('<H', self.m, q)
            name = self.m[q + 2:q + 2 + n].decode('latin1').replace('\\', '/').lower()
            q += 2 + n
            self.entries[name] = rec

    def __contains__(self, name):
        return name in self.entries

    def chunk(self, off, packed, size):
        data = self.m[off:off + (packed or size)]
        return _inflate(data, size, self.method) if packed else bytes(data)

    def read(self, name):
        """The file's bytes; a texture comes back as a whole .dds."""
        e = self.entries[name]
        if self.kind == 'GNRL':
            return self.chunk(*e)
        height, width, mips, fmt, flags, chunks = e
        cube = flags & 1
        # DDS magic, DDS_HEADER (124 bytes, pixel format 'DX10') and DDS_HEADER_DXT10
        head = struct.pack('<4s7I44x', b'DDS ', 124, 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000, height, width, 0, 0, mips)
        head += struct.pack('<II4s20x', 32, 0x4, b'DX10')
        head += struct.pack('<5I', 0x1000 | 0x400000 | 0x8, 0xfe00 if cube else 0, 0, 0, 0)
        head += struct.pack('<5I', fmt, 3, 4 if cube else 0, 1, 0)
        return head + b''.join(self.chunk(off, packed, size) for off, packed, size, *_ in chunks)


def order(path):
    """Later archives override earlier ones: the game's own, its patches, the add-ons."""
    name = os.path.basename(path).lower()
    return not name.startswith('starfield'), 'patch' in name, name


def archive_paths(data_dir, like='*'):
    return sorted(glob.glob(os.path.join(glob.escape(data_dir), like if like.endswith('.ba2') else like + '.ba2')),
                  key=order)


class Archives:
    def __init__(self, paths):
        self.where = {}
        for p in paths:
            a = Archive(p)
            for name in a.entries:
                self.where[name] = a

    def __contains__(self, name):
        return name in self.where

    def read(self, name):
        return self.where[name].read(name)


def extract(archive, name, out):
    """Write one entry under `out`, keeping its path; returns the file written."""
    root = os.path.realpath(out)
    path = os.path.realpath(os.path.join(root, name))
    if not path.startswith(root + os.sep):
        raise ValueError(f'{name}: path leaves the output folder')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(archive.read(name))
    return path
