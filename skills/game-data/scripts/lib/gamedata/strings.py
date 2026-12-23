"""Localized string tables (.STRINGS, .DLSTRINGS, .ILSTRINGS), loose or in an archive.

String ids belong to one plugin. `strings` holds names and short texts, `dlstrings` descriptions and book text,
`ilstrings` spoken dialogue.
"""
import os
import struct
import warnings

from .ba2 import Archive
from .esm import find_file

TABLES = ('strings', 'dlstrings', 'ilstrings')


class Table:
    def __init__(self, data, kind):
        count, _ = struct.unpack_from('<II', data, 0)
        self.data, self.base, self.prefixed = data, 8 + 8 * count, kind != 'strings'
        self.offsets = dict(struct.iter_unpack('<II', data[8:self.base]))

    def get(self, i):
        o = self.offsets.get(i)
        if o is None:
            return None
        o += self.base
        if self.prefixed:
            n, = struct.unpack_from('<I', self.data, o)
            b = self.data[o + 4:o + 4 + n]
        else:
            b = self.data[o:self.data.index(b'\0', o)]
        return b.rstrip(b'\0').decode('utf-8', 'replace')


def _priority(name):
    """Which archive to look in first: patches, the localization and main archives, then any other."""
    return 'patch' not in name, ' - localization' not in name, ' - main' not in name, name


class Strings:
    def __init__(self, folders, language='en'):
        """`folders`: the Data folder, or a list of folders by falling priority."""
        self.folders = [folders] if isinstance(folders, str) else list(folders)
        self.language, self._tables = language, {}

    def table(self, plugin, kind):
        key = plugin, kind
        if key not in self._tables:
            stem = os.path.splitext(plugin)[0]
            name = f'{stem.lower()}_{self.language}.{kind}'
            data = self._read(stem, name)
            if data is None:
                warnings.warn(f'{plugin}: no {name} in Strings/ or any "{stem} - *.ba2"; its localized text shows '
                              'as <string 0x...>')
            self._tables[key] = data and Table(data, kind)
        return self._tables[key]

    def _read(self, stem, name):
        for d in self.folders:
            loose = os.path.join(d, 'Strings')
            path = os.path.isdir(loose) and find_file([loose], name)
            if path:
                with open(path, 'rb') as f:
                    return f.read()
        prefix = stem.lower() + ' - '
        for d in self.folders:
            names = [n for n in os.listdir(d) if n.lower().startswith(prefix) and n.lower().endswith('.ba2')]
            for n in sorted(names, key=lambda n: _priority(n.lower())):
                path = os.path.join(d, n)
                with open(path, 'rb') as f:
                    if f.read(12)[8:] != b'GNRL':           # texture archives hold no tables
                        continue
                arc = Archive(path)
                if 'strings/' + name in arc:
                    return arc.read('strings/' + name)

    def get(self, plugin, kind, i):
        """The string, '' for id 0, or None when the table has no such id."""
        if not i:
            return ''
        t = self.table(plugin, kind)
        return t.get(i) if t else None
