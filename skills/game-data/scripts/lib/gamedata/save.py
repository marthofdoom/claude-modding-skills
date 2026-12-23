"""The plugin list in the header of a save file (.sfs): the exact load order of the game that wrote it."""
import re
import struct

from .esm import inflate


def read_plugins(path):
    """(full, medium, small) plugin names of a save, each in load order. BlueprintShips files are in `full`."""
    with open(path, 'rb') as f:
        top = f.read(128)
        if top[:4] != b'BCPS':
            raise ValueError(f'{path}: not a save file')
        start, = struct.unpack_from('<Q', top, 24)
        packed, = struct.unpack_from('<I', top, 72)        # of the first chunk, which holds the whole header
        most, = struct.unpack_from('<I', top, 48)          # what a chunk holds once unpacked
        f.seek(start)
        body = inflate(f.read(packed), most)
    if body[:12] != b'SFS_SAVEGAME':
        raise ValueError(f'{path}: not a save file')
    pos = 16 + struct.unpack_from('<I', body, 12)[0] + 1    # past the header block and one byte

    def number(n):
        nonlocal pos
        pos += n
        return int.from_bytes(body[pos - n:pos], 'little')

    def string():
        nonlocal pos
        n = number(2)
        pos += n
        return body[pos - n:pos].decode('utf-8', 'replace')

    string()                                                # game version, twice
    string()
    end = number(4) + pos
    lists = []
    for width in (1, 2, 4):                                 # full, small, medium: the width of each count
        names = []
        for _ in range(number(width)):
            names.append(string())
            if number(1):                                   # a mod: three further strings and a byte
                string(), string(), string()
                number(1)
            if pos > end or not re.search(r'\.es[mpl]$', names[-1], re.I):
                raise ValueError(f'{path}: unknown plugin list layout')
        lists.append(names)
    full, small, medium = lists
    return full, medium, small
