"""The load order: which record wins, lookup by form id or editor id, and an index per plugin cached on disk.

A plugin is indexed once (signature, form id, offset and parent of every record, plus editor ids); the records
themselves stay in the mapped file and are decoded when asked for.
"""
import array
import mmap
import os
import re
import struct
import zlib

import numpy as np

from . import save as savefile
from . import schema
from .esm import COMPRESSED, DELETED, MEDIUM, PARTIAL, SMALL, Plugin, find_file, subrecords, zstr
from .strings import Strings

# Official plugins, in the order the game loads them: every installed one before any mod, whatever the profile files
# say (save headers list them so). The BlueprintShips-*.esm files are left out: the game loads them apart from the
# load order.
OFFICIAL = ['Starfield.esm', 'Constellation.esm', 'OldMars.esm', 'ShatteredSpace.esm', 'SFBGS003.esm', 'SFBGS004.esm',
            'SFBGS006.esm', 'SFBGS007.esm', 'SFBGS008.esm', 'SFBGS00D.esm', 'SFBGS047.esm', 'SFBGS050.esm']
BLUEPRINT = 'blueprintships-'
INDEX_VERSION = 3
ROW = np.dtype([('sig', 'S4'), ('fid', '<u4'), ('off', '<u8'), ('parent', '<u4')])
# terrain, navmeshes and placed projectiles and hazards: records without editor ids worth finding. Placed references
# (REFR, ACHR) are indexed: scripts and mods name some by editor id.
NO_EDID = {b'NAVM', b'LAND', b'PGRE', b'PHZD', b'PMIS', b'PARW', b'PBAR', b'PBEA', b'PCON',
           b'PFLA'}


def env(name):
    """GAMEDATA_<name>, else its alias LS_<name>."""
    return os.environ.get('GAMEDATA_' + name) or os.environ.get('LS_' + name)


def data_dir(path=None):
    path = path or env('DATA')
    if not path:
        raise SystemExit("set GAMEDATA_DATA to the game's Data folder")
    return path


def cache_dir(path=None):
    """GAMEDATA_CACHE, else `gamedata` in XDG_CACHE_HOME (~/.cache)."""
    path = path or env('CACHE')
    if path:
        return path
    return os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'), 'gamedata')


class LoadOrderError(KeyError):
    def __str__(self):
        return self.args[0]


def _lines(path):
    if not os.path.isfile(path):
        return None
    with open(path, encoding='utf-8-sig', errors='replace') as f:
        return [x.strip() for x in f if x.strip() and not x.startswith('#')]


def read_profile(profile, data):
    """(plugins in load order, mod folders by falling priority) of a profile: a folder with loadorder.txt and/or
    plugins.txt, or one of those files. The installed official plugins come first, then the mods plugins.txt stars in
    its order, which the game follows; without a plugins.txt, the mods loadorder.txt lists. A Mod Organizer 2 profile
    also gives the folders of its enabled mods."""
    profile = os.path.abspath(profile)
    if os.path.isfile(profile):
        profile = os.path.dirname(profile)
    order, listed = (_lines(os.path.join(profile, n)) for n in ('loadorder.txt', 'plugins.txt'))
    if order is None and listed is None:
        raise FileNotFoundError(f'{profile}: no loadorder.txt or plugins.txt')

    official = [n for n in OFFICIAL if find_file([data], n)]
    plugins, seen = list(official), {n.lower() for n in official}
    for name in order if listed is None else [x[1:] for x in listed if x.startswith('*')]:
        low = name.lstrip('*').lower()
        if low not in seen and not low.startswith(BLUEPRINT):
            plugins.append(name.lstrip('*'))
        seen.add(low)
    return plugins, mod_folders(profile)


def mod_folders(profile):
    """The folders of a Mod Organizer 2 profile's enabled mods, by falling priority."""
    instance = os.path.dirname(os.path.dirname(os.path.abspath(profile)))
    modlist = _lines(os.path.join(profile, 'modlist.txt'))
    if modlist is None:
        return []
    folders = [os.path.join(instance, 'overwrite')]
    folders += [os.path.join(instance, 'mods', x[1:]) for x in modlist if x.startswith('+')]
    return [d for d in folders if os.path.isdir(d)]


def merge_classes(classes, ranked):
    """One load sequence from a save's per-class lists of Plugins. A save does not say how the classes interleave,
    and ids do not depend on it; for which record wins, take the official order, then `ranked` (the profile's),
    never a plugin before a master of its own."""
    official = [n.lower() for n in OFFICIAL]
    ranked = [n.lower() for n in ranked]

    def rank(p):
        low = p.name.lower()
        for tier, names in enumerate((official, ranked)):
            if low in names:
                return tier, names.index(low)
        return 2, 0

    queues = [list(c) for c in classes]
    waiting = {p.name.lower() for c in queues for p in c}
    out = []
    while waiting:
        heads = [q for q in queues if q]
        ready = [q for q in heads if not waiting.intersection(q[0].masters)]
        p = min(ready or heads, key=lambda q: rank(q[0])).pop(0)
        waiting.discard(p.name.lower())
        out.append(p)
    return out


def _first_edid(p, off, size, flags):
    """The editor id when it is the record's first subrecord, reading as little as possible."""
    if flags & COMPRESSED:
        head = zlib.decompressobj().decompress(p.m[off + 28:off + 24 + size], 600)
    else:
        head = p.m[off + 24:off + 24 + min(size, 600)]
    if head[:4] == b'EDID':
        return head[6:6 + struct.unpack_from('<H', head, 4)[0]].split(b'\0')[0]


def _own_ids(p, ids):
    """Write the plugin's own ids among `ids` (record or parent, in place) as Plugin.fid gives them: a small or medium
    file writes them with the next full index, not FE or FD."""
    name = p.name.lower()
    base, top = p.fid(name, 0), ids >> 24
    room = 0xfff if name in p.small else 0xffff if name in p.medium else 0xffffff
    own = (ids != 0) & (top >= len(p.full) - (name in p.full)) & (top < 0xfd) & ((ids & 0xffffff) <= room)
    ids[own] = base | (ids[own] & 0xffffff)


def build_index(p):
    """(rows sorted by form id, row numbers with an editor id, the editor ids joined by newlines)."""
    sigs, fids, offs, parents = bytearray(), array.array('I'), array.array('Q'), array.array('I')
    named, names, dropped = array.array('I'), [], 0
    for off, parent in p.walk():
        sig, size, flags, fid = p.header(off)
        if sig not in NO_EDID and size:
            name = _first_edid(p, off, size, flags)
            if name:
                named.append(len(fids))
                names.append(name)
        sigs += sig
        fids.append(fid)
        offs.append(off)
        parents.append(parent)
        if off - dropped > 1 << 26:         # give the pages already walked back
            p.m.madvise(mmap.MADV_DONTNEED, 0, off & ~(mmap.PAGESIZE - 1))
            dropped = off
    rows = np.empty(len(fids), ROW)
    rows['sig'] = np.frombuffer(sigs, 'S4')
    rows['fid'] = np.frombuffer(fids, np.uint32)
    rows['off'] = np.frombuffer(offs, np.uint64)
    rows['parent'] = np.frombuffer(parents, np.uint32)
    for column in ('fid', 'parent'):
        ids = rows[column].copy()
        _own_ids(p, ids)
        rows[column] = ids
    order = np.argsort(rows['fid'], kind='stable')
    rank = np.empty(len(order), np.uint32)
    rank[order] = np.arange(len(order), dtype=np.uint32)
    named = rank[np.frombuffer(named, np.uint32)] if len(named) else np.zeros(0, np.uint32)
    return rows[order], named, b'\n'.join(names)


class Index:
    def __init__(self, plugin, folder):
        st = os.stat(plugin.path)
        # the normalized ids in the index depend on the class of the plugin and of each of its masters
        classes = zlib.crc32(repr((plugin.full, plugin.medium, plugin.small)).encode())
        stamp = np.array([INDEX_VERSION, st.st_size, st.st_mtime_ns, classes], np.int64)
        path = os.path.join(folder, plugin.name.lower() + '.idx.npz')
        data = None
        if os.path.exists(path):
            with np.load(path) as z:
                if np.array_equal(z['stamp'], stamp):
                    data = z['rows'], z['named'], z['names'].tobytes()
        if data is None:
            data = build_index(plugin)
            os.makedirs(folder, exist_ok=True)
            part = f'{path}.{os.getpid()}.tmp.npz'
            np.savez(part, stamp=stamp, rows=data[0], named=data[1], names=np.frombuffer(data[2], np.uint8))
            os.replace(part, path)
        self.rows, self.named, self._blob = data
        # contiguous copies: searching a column of the structured array copies it every time
        self.fids, self.sigs = self.rows['fid'].copy(), self.rows['sig'].copy()
        self._edids = self._by_name = None

    @property
    def edids(self):
        """{row: editor id}"""
        if self._edids is None:
            names = self._blob.decode('utf-8', 'replace').split('\n') if len(self.named) else []
            self._edids = dict(zip(self.named.tolist(), names))
        return self._edids

    @property
    def by_name(self):
        """{lower case editor id: row}"""
        if self._by_name is None:
            self._by_name = {v.lower(): k for k, v in self.edids.items()}
        return self._by_name

    def find(self, fid):
        i = int(np.searchsorted(self.fids, np.uint32(fid)))
        if i < len(self.fids) and self.fids[i] == fid:
            return i


def _merge(out, new):
    """Lay a partial override's fields over `out`: a field it has replaces the old one, the others stay. A location's
    AC** lists are what each plugin adds, so those collect, in load order, without exact repeats."""
    for key, value in new.items():
        if key == '_other' and new.get('type') == 'LCTN':
            old = out.setdefault(key, {})
            for sig, chunks in value.items():
                old[sig] = list(dict.fromkeys(old.get(sig, []) + chunks)) if sig.startswith('AC') else chunks
        elif key in ('_other', '_repeated', '_components'):
            out.setdefault(key, {}).update(value)
        elif key != 'edid' or value:
            out[key] = value
            if key not in new.get('_repeated', {}):
                out.get('_repeated', {}).pop(key, None)


def _refuse_blueprint(text, file):
    if file.startswith(BLUEPRINT):
        raise LoadOrderError(f'{text}: unsupported (BlueprintShips): the library does not read {file}')


class Ref:
    """Where the winning copy of a form is."""

    def __init__(self, gd, pi, row):
        self.gd, self.pi, self.row = gd, pi, row
        self.plugin, self.index = gd.plugins[pi], gd.index(pi)
        r = self.index.rows[row]
        self.type = r['sig'].decode('latin1')
        self.off, self.fid = int(r['off']), int(r['fid'])
        self.flags = self.plugin.header(self.off)[2]
        self.gid = self.plugin.gid(self.fid)
        self.parent = self.plugin.gid(int(r['parent']))

    @property
    def edid(self):
        name = self.index.edids.get(self.row)
        if name is None:
            name = next((zstr(d) for s, d in self.subrecords() if s == 'EDID'), '')
        if not name and self.flags & PARTIAL:
            name = next((r.edid for r in reversed(list(self.gd.copies(self.gid))) if r.pi < self.pi), '')
        return name

    @property
    def deleted(self):
        return bool(self.flags & DELETED)

    def subrecords(self):
        """This copy's own subrecords: for a partial override only those it changes (GameData.decode merges)."""
        return subrecords(self.plugin.body(self.off))


class GameData:
    def __init__(self, data=None, cache=None, plugins=None, language='en', profile=None, fallback_ids=None,
                 save=None):
        """The load order is the first of: `plugins` (names or paths, in order), `save` (a .sfs file: exactly what
        that game loaded), `profile` (see read_profile), GAMEDATA_PLUGINS (comma separated), GAMEDATA_SAVE,
        GAMEDATA_PROFILE, else the installed official plugins. A save's own plugin list decides what loads; the mods
        are found through `profile`, else the profile whose saves folder holds it, else GAMEDATA_PROFILE, whose order
        is never applied to the save. The last choice is a `fallback`: it has no mods, so load order
        form ids outside 00xxxxxx are refused unless `fallback_ids` (GAMEDATA_ALLOW_FALLBACK_IDS) is set."""
        self.data, self.cache = data_dir(data), cache_dir(cache)
        folders, order = [], None
        if plugins is None and not save and not profile:
            if env('PLUGINS'):
                plugins = env('PLUGINS').split(',')
            else:
                save = env('SAVE')
        if plugins is None:
            if save and not profile:
                beside = os.path.dirname(os.path.dirname(os.path.abspath(save)))
                if os.path.isfile(os.path.join(beside, 'modlist.txt')):
                    profile = beside
            named = profile                 # given or the save's own: it may rank a save's plugins
            profile = profile or env('PROFILE')
            if profile:
                order, folders = read_profile(profile, self.data)
            if not save:
                plugins = order
            elif not named:
                order = None
        self.fallback = plugins is None and not save
        self.fallback_ids = bool(env('ALLOW_FALLBACK_IDS') if fallback_ids is None else fallback_ids)
        if self.fallback:
            plugins = [n for n in OFFICIAL if find_file([self.data], n)]
        folders = [*folders, self.data]

        def load(n):
            path = n if os.path.sep in n else find_file(folders, n)
            if not path:
                raise FileNotFoundError(f'plugin {n} not in the Data folder or an enabled mod')
            return Plugin(path, folders)

        if save and plugins is None:
            classes = savefile.read_plugins(save)
            self.blueprint = [n.lower() for n in classes[0] if n.lower().startswith(BLUEPRINT)]
            classes = [[load(n) for n in c if n.lower() not in self.blueprint] for c in classes]
            self.plugins = merge_classes(classes, order or [])
        else:
            self.plugins = [load(n) for n in plugins]
            # they take the full indices after the last plugin's
            self.blueprint = sorted((n.lower() for n in os.listdir(self.data)
                                     if n.lower().startswith(BLUEPRINT) and n.lower().endswith('.esm')),
                                    key=lambda n: n != BLUEPRINT + 'starfield.esm')
        self.strings = Strings(folders, language)
        self._index, self._exists = {}, {}

    def index(self, i):
        if i not in self._index:
            self._index[i] = Index(self.plugins[i], self.cache)
        return self._index[i]

    # form ids

    def gid(self, text):
        """A 'plugin:local' key from 'plugin:local' or a load order form id in hex (as the console shows it)."""
        if ':' in text:
            file, _, local = text.rpartition(':')
            _refuse_blueprint(text, file.lower())
            return f'{file.lower()}:{int(local, 16):06x}'
        fid = int(text, 16)
        classes = {0: [], SMALL: [], MEDIUM: []}
        for p in self.plugins:
            classes[SMALL if p.flags & SMALL else MEDIUM if p.flags & MEDIUM else 0].append(p.name.lower())
        top = fid >> 24
        if top == 0xfe:
            files, i, local = classes[SMALL], (fid >> 12) & 0xfff, fid & 0xfff
        elif top == 0xfd:
            files, i, local = classes[MEDIUM], (fid >> 16) & 0xff, fid & 0xffff
        else:
            files, i, local = classes[0] + self.blueprint, top, fid & 0xffffff
        if top and self.fallback and not self.fallback_ids:
            raise LoadOrderError(f'{text}: the load order is a guess, so only 00xxxxxx ids are safe; give a profile '
                                 '(--profile, GAMEDATA_PROFILE), use plugin:local, or allow it (--fallback-ids)')
        if i >= len(files):
            raise KeyError(f'{text}: no plugin at that load order index')
        _refuse_blueprint(text, files[i])
        return f'{files[i]}:{local:06x}'

    def load_order_id(self, gid):
        file, local = gid.rsplit(':', 1)
        classes = {0: [], SMALL: [], MEDIUM: []}
        for p in self.plugins:
            classes[SMALL if p.flags & SMALL else MEDIUM if p.flags & MEDIUM else 0].append(p.name.lower())
        for flag, base, shift in ((0, 0, 24), (MEDIUM, 0xfd000000, 16), (SMALL, 0xfe000000, 12)):
            if file in classes[flag]:
                fid = base | classes[flag].index(file) << shift | int(local, 16)
                return None if fid >> 24 and self.fallback and not self.fallback_ids else fid

    # lookup

    def lookup(self, gid):
        """The winning Ref of a 'plugin:local' key, or None."""
        file, local = gid.rsplit(':', 1)
        for pi in range(len(self.plugins) - 1, -1, -1):
            fid = self.plugins[pi].fid(file, int(local, 16))
            if fid is None:
                continue
            row = self.index(pi).find(fid)
            if row is not None:
                return Ref(self, pi, row)

    def copies(self, gid):
        """The Ref of every plugin's copy of a 'plugin:local' key, in load order."""
        file, local = gid.rsplit(':', 1)
        for pi, p in enumerate(self.plugins):
            fid = p.fid(file, int(local, 16))
            if fid is not None:
                row = self.index(pi).find(fid)
                if row is not None:
                    yield Ref(self, pi, row)

    def find(self, name):
        """The winning Ref of an editor id, 'plugin:local' or load order form id, or None."""
        if ':' not in name:
            for pi in range(len(self.plugins) - 1, -1, -1):
                row = self.index(pi).by_name.get(name.lower())
                if row is not None:
                    return self.lookup(Ref(self, pi, row).gid)
            if not re.fullmatch(r'(0x)?[0-9a-fA-F]{1,8}', name):
                return None
        return self.lookup(self.gid(name))

    def edid(self, gid):
        """The editor id of a form, or ''."""
        r = gid and self.lookup(gid)
        return r.edid if r else ''

    def refs(self, sig, parent=None):
        """The winning Ref of every form of a type, deleted ones left out. `parent`: only those inside this
        cell, world, topic or quest."""
        sig = sig.encode()
        if parent is not None:
            yield from self._children(sig, parent)
            return
        files = {}
        keys, plugins, rows = [], [], []
        for pi, p in enumerate(self.plugins):
            index = self.index(pi)
            pick = np.flatnonzero(index.sigs == sig)
            fid = index.fids[pick].astype(np.int64)
            key = np.empty(len(pick), np.int64)
            top = fid >> 24
            for names, mask, i, local in (
                    (p.full, top < 0xfd, top, fid & 0xffffff),
                    (p.medium, top == 0xfd, (fid >> 16) & 0xff, fid & 0xffff),
                    (p.small, top == 0xfe, (fid >> 12) & 0xfff, fid & 0xfff)):
                if not mask.any():
                    continue
                ids = np.array([files.setdefault(n, len(files)) for n in names] +
                               [files.setdefault(p.name.lower(), len(files))], np.int64)
                key[mask] = ids[np.minimum(i[mask], len(names))] << 32 | local[mask]
            keys.append(key)
            plugins.append(np.full(len(pick), pi, np.uint16))
            rows.append(pick.astype(np.uint32))
        keys, plugins, rows = np.concatenate(keys), np.concatenate(plugins), np.concatenate(rows)
        _, last = np.unique(keys[::-1], return_index=True)      # the last plugin's copy wins
        last = len(keys) - 1 - last
        last.sort()                                             # load order, then form id
        del keys
        for start in range(0, len(last), 4096):
            part = last[start:start + 4096]
            for pi, row in zip(plugins[part].tolist(), rows[part].tolist()):
                r = Ref(self, pi, row)
                if not r.deleted:
                    yield r

    def _children(self, sig, parent):
        file, local = parent.rsplit(':', 1)
        for pi, p in enumerate(self.plugins):
            fid = p.fid(file, int(local, 16))
            if fid is None:
                continue
            index = self.index(pi)
            parents = index.rows['parent']
            for row in np.flatnonzero((parents == fid) & (index.sigs == sig)).tolist():
                r = self.lookup(Ref(self, pi, row).gid)     # a later plugin may delete or move it
                if r.pi == pi and r.row == row and not r.deleted:
                    yield r

    # decoded records

    def decode(self, ref):
        """A record as a dict: see schema.py. Localized strings are resolved, form ids are 'plugin:local'.

        A partial override is laid over the last full copy before it and marked `partial_merged`; `partial` marks
        one with no full copy in the load order."""
        if not ref.flags & PARTIAL:
            return self._decode(ref)
        chain = [r for r in self.copies(ref.gid) if r.pi < ref.pi]
        full = [i for i, r in enumerate(chain) if not r.flags & PARTIAL]
        if not full:
            return {**self._decode(ref), 'partial': True}
        out = self._decode(chain[full[-1]])
        out.pop('deleted', None)
        for r in chain[full[-1] + 1:] + [ref]:
            _merge(out, self._decode(r))
        out['partial_merged'] = True
        return out

    def _decode(self, ref):
        """One copy of a record, by itself."""
        out = {'formid': ref.gid, 'type': ref.type, 'plugin': ref.plugin.name, 'edid': ref.edid}
        if ref.parent:
            out['parent'] = ref.parent
        if ref.deleted:
            out['deleted'] = True
        out.update(schema.decode(ref.type, ref.subrecords(), schema.Context(
            ref.plugin.gid, self.strings, ref.plugin.name, ref.plugin.localized, out['edid'], self.exists)))
        return out

    def exists(self, gid):
        """Whether any plugin has a record for a 'plugin:local' key."""
        if gid not in self._exists:
            file, local = gid.rsplit(':', 1)
            self._exists[gid] = any(
                self.index(pi).find(fid) is not None for pi, p in enumerate(self.plugins)
                if (fid := p.fid(file, int(local, 16))) is not None)
        return self._exists[gid]

    def get(self, name):
        r = self.find(name)
        return None if r is None else self.decode(r)

    def records(self, sig, parent=None):
        for r in self.refs(sig, parent):
            yield self.decode(r)

    def responses(self, info):
        """The response texts of a decoded INFO, following its shared INFO when it has none of its own."""
        for _ in range(4):
            texts = [r['text'] for r in info.get('responses', []) if r.get('text')]
            if texts or not info.get('shared_info'):
                return texts
            info = self.get(info['shared_info']) or {}
        return []

    def gmst(self, pattern, overrides=False):
        """(editor id, value, plugin) of every game setting a plugin sets whose name matches the regex: the one the
        game uses, or with `overrides` every plugin's, in load order. The game knows settings by name, so the last
        one wins whatever its form id. Settings no plugin sets keep the executable's default and are not here."""
        want = re.compile(pattern, re.I)
        if overrides:
            refs = (Ref(self, pi, row) for pi in range(len(self.plugins))
                    for row in np.flatnonzero(self.index(pi).sigs == b'GMST').tolist())
            found = (r for r in refs if not r.deleted and want.search(r.edid))
        else:
            found = {r.edid.lower(): r for r in self.refs('GMST') if want.search(r.edid)}.values()
        for r in found:
            yield r.edid, self.decode(r).get('value'), r.plugin.name
