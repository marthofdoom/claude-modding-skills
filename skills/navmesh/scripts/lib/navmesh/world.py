"""The load order: which record wins, places that have navmesh, their meshes, placed refs and base forms.

One pass over each plugin lists its navmesh, cell and worldspace records; that index is cached (JSON, in the cache
folder). Meshes are read and checked only for the place asked about.
"""
import hashlib
import json
import os
import struct

from . import skyrim, starfield
from .esm import DELETED, DISABLED, PARTIAL, PERSISTENT, Plugin, PluginError, find_file, subrecords, zstr
from .nvnm import NavmeshError

GAMES = {'skyrim': skyrim, 'starfield': starfield}
INDEX_VERSION = 2
# the row of a cell or worldspace of which only a partial override is loaded
NO_ROW = {'cells': ['', None, False, False, None, None], 'worlds': ['']}
SKILL = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))


def outside_skill(path):
    """`path`, refused when it lies in the skill folder: nothing is written there."""
    real = os.path.realpath(path)
    if real == SKILL or real.startswith(SKILL + os.sep):
        raise SystemExit(f'{path}: inside the skill folder; give a folder outside it')
    return path


def cache_dir(path=None):
    """NAVMESH_CACHE, else `navmesh` in XDG_CACHE_HOME (~/.cache)."""
    path = path or os.environ.get('NAVMESH_CACHE')
    if not path:
        path = os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'), 'navmesh')
    return outside_skill(path)


def detect(data):
    for game, mod in GAMES.items():
        if find_file([data], mod.OFFICIAL[0]):
            return game
    raise SystemExit(f'{data}: neither Skyrim.esm nor Starfield.esm there (--game, --data)')


class Place:
    """An interior cell ('interior', key = cell), a whole worldspace ('world') or one of its grid cells ('grid')."""

    def __init__(self, kind, key, grid=None, edid=''):
        self.kind, self.key, self.grid, self.edid = kind, key, grid, edid

    def __str__(self):
        at = f' @{self.grid[0]},{self.grid[1]}' if self.grid else ''
        return f'{self.edid or "-"} ({self.key}){at}'


class World:
    def __init__(self, data, game=None, plugins=None, mod_dirs=(), cache=None):
        """`plugins`: file names in load order (default: the installed official ones), looked up in `mod_dirs`
        (first wins) and then in `data`."""
        if not data or not os.path.isdir(data):
            raise SystemExit("give the game's Data folder (--data or NAVMESH_DATA)")
        self.game = game or detect(data)
        self.rules = GAMES[self.game]
        self.cache = cache_dir(cache)
        folders = [*mod_dirs, data]
        names = plugins or [n for n in self.rules.OFFICIAL if find_file([data], n)]
        self.plugins = []
        for n in names:
            path = find_file(folders, n)
            if not path:
                raise SystemExit(f'plugin {n} not found in the Data folder or a --mod-dir')
            self.plugins.append(Plugin(path, self.game, folders))
        loaded = set()
        for p in self.plugins:
            for m in p.masters:
                if m.lower() not in loaded:
                    raise SystemExit(f'{p.name}: master {m} is not loaded before it (name it earlier in --plugins)')
            loaded.add(p.name.lower())
        self.cells, self.worlds, self.navm = {}, {}, {}
        for i, p in enumerate(self.plugins):
            index = self._index(p)
            for table, key in ((self.cells, 'cells'), (self.worlds, 'worlds'), (self.navm, 'navm')):
                for gid, row in index[key]:
                    if row is None:
                        table.pop(gid, None)
                    elif isinstance(row, dict):      # a partial override: only the fields it carries
                        new = list(table.get(gid, NO_ROW[key]))
                        for at, value in row.items():
                            new[int(at)] = value
                        table[gid] = new
                    else:
                        table[gid] = [i, *row] if key == 'navm' else row

    # the per-plugin index

    def _index(self, p):
        st = os.stat(p.path)
        # the normalized ids in the index depend on the class of the plugin and of each of its masters
        classes = [p.full, p.medium, p.small] if self.game == 'starfield' else []
        key = json.dumps([INDEX_VERSION, self.game, os.path.realpath(p.path), st.st_size, st.st_mtime_ns,
                          p.masters, classes])
        path = os.path.join(self.cache, f'{p.name.lower()}.{hashlib.sha1(key.encode()).hexdigest()[:16]}.json')
        try:
            with open(path, encoding='utf-8') as f:
                index = json.load(f)
        except (OSError, ValueError):       # none yet, or cut short: built anew
            pass
        else:
            if not sound(index, len(p.m)):
                raise SystemExit(f'navmesh: damaged cache file {path}; delete it')
            return index
        index = build_index(p)
        p.release()
        os.makedirs(self.cache, exist_ok=True)
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(index, f)
        os.replace(tmp, path)
        return index

    # places

    def mesh_places(self):
        """{(kind, key, gx, gy): [navmesh gid]} of the winning navmeshes."""
        out = {}
        for gid, (_, _, world, cell, gx, gy) in self.navm.items():
            k = ('grid', world, gx, gy) if world else ('interior', cell, None, None)
            out.setdefault(k, []).append(gid)
        return out

    def names(self):
        """{(kind, key, gx, gy): editor id} of interior cells and grid cells."""
        out = {}
        for gid, (edid, world, interior, persist, gx, gy) in self.cells.items():
            if interior:
                out['interior', gid, None, None] = edid
            elif not persist and gx is not None:
                name = self.worlds.get(world, [''])[0]
                out['grid', world, gx, gy] = f'{name}/{edid}' if edid else name
        return out

    def place(self, text):
        """A Place from an editor id or 'plugin:local' of a cell or worldspace; 'world@x,y' is one grid cell."""
        name, _, at = text.partition('@')
        grid = tuple(int(v) for v in at.split(',')) if at else None
        if grid and len(grid) != 2:
            raise SystemExit(f'{text}: want worldspace@x,y')
        low = name.lower()
        if ':' in low:
            file, _, local = low.rpartition(':')
            low = f'{file}:{int(local, 16):06x}'
        for gid, (edid,) in self.worlds.items():
            if low in (gid, edid.lower()):
                return Place('grid' if grid else 'world', gid, grid, edid)
        for gid, (edid, world, interior, persist, gx, gy) in self.cells.items():
            if low in (gid, edid.lower()):
                if interior:
                    return Place('interior', gid, None, edid)
                if persist or gx is None:
                    raise SystemExit(f'{text}: a persistent cell; name the worldspace')
                return Place('grid', world, (gx, gy), self.worlds.get(world, [''])[0])
        raise SystemExit(f'no cell or worldspace {name}')

    def mesh_ids(self, place):
        out = []
        for gid, (_, _, world, cell, gx, gy) in self.navm.items():
            if place.kind == 'interior':
                hit = not world and cell == place.key
            else:
                hit = world == place.key and (place.kind == 'world' or (gx, gy) == place.grid)
            if hit:
                out.append(gid)
        return sorted(out)

    def read_mesh(self, plugin, off, gid=None):
        """The parsed mesh of the NAVM record at `off`, form ids turned into 'plugin:local'; None without NVNM."""
        data = next((d for s, d in subrecords(plugin.body(off)) if s == 'NVNM'), None)
        if data is None:
            return None
        m = self.rules.parse(data)
        m.gid = gid
        m.world, m.cell = plugin.gid(m.world), plugin.gid(m.cell)
        m.links = [(k, plugin.gid(f), t, e) for k, f, t, e in m.links]
        m.doors = [(t, plugin.gid(f)) for t, f in m.doors]
        return m

    def mesh(self, gid):
        pi, off = self.navm[gid][0:2]
        try:
            return self.read_mesh(self.plugins[pi], off, gid)
        except (NavmeshError, PluginError) as e:
            raise NavmeshError(f'navmesh {gid} ({self.plugins[pi].name}): {e}')

    def meshes(self, place):
        return [self.mesh(g) for g in self.mesh_ids(place)]

    def cells_of(self, place):
        """The cell gids whose placed refs belong to a place, the worldspace's persistent cell included."""
        if place.kind == 'interior':
            return {place.key}
        return {gid for gid, (_, world, _, persist, gx, gy) in self.cells.items()
                if world == place.key and (persist or place.kind == 'world' or (gx, gy) == place.grid)}

    # placed refs and base forms

    def refs(self, cells=(), ids=()):
        """{ref gid: dict} of the winning, not deleted REFRs that lie in one of `cells` or are one of `ids`."""
        cells, ids = set(cells), set(ids)
        low = {int(g.rsplit(':', 1)[1], 16) & 0xfff for g in ids}
        found = {}
        for p in self.plugins:
            seen = {}

            def cell_of(fid):
                if fid not in seen:
                    seen[fid] = p.gid(fid)
                return seen[fid]

            # a plugin without masters overrides nothing, so its other cells need no reading
            skip = None if p.masters or ids else lambda fid: cell_of(fid) not in cells
            for off, _, cell, _ in p.walk((b'CELL', b'WRLD'), skip):
                sig, _, flags, fid = p.header(off)
                if sig != b'REFR':
                    continue
                cell = cell_of(cell)
                override = (fid >> 24) < len(p.masters) or (fid >> 24) >= 0xfd
                if not (cell in cells or fid & 0xfff in low or (override and found)):
                    continue
                gid = p.gid(fid)
                if cell in cells or gid in ids:
                    found[gid] = (p, off, flags, cell)
                else:
                    found.pop(gid, None)            # a later plugin moved it away
            p.release()
        return {g: ref_fields(p, off, flags, cell) for g, (p, off, flags, cell) in found.items()
                if not flags & DELETED}

    def bases(self, ids):
        """{base gid: (signature, editor id)} of the winning records among `ids`."""
        ids = set(ids)
        low = {int(g.rsplit(':', 1)[1], 16) & 0xfff for g in ids}
        out = {}
        for p in self.plugins:
            for off, _, _, top in p.walk():
                sig, _, flags, fid = p.header(off)
                if fid & 0xfff not in low or top in (b'CELL', b'WRLD'):
                    continue
                gid = p.gid(fid)
                if gid in ids:
                    d = dict(subrecords(p.body(off)))
                    out[gid] = (sig.decode('latin1'), zstr(d.get('EDID', b'')))
            p.release()
        return out


def sound(index, size):
    """Whether a cached index has the shape build_index gives it, for a plugin of `size` bytes."""
    name, number = (str, type(None)), (int, type(None))
    shapes = {'cells': (str, name, bool, bool, number, number), 'worlds': (str,),
              'navm': (int, name, name, number, number)}
    try:
        for key, types in shapes.items():
            for gid, row in index[key]:
                if not isinstance(gid, str):
                    return False
                if row is None:
                    continue
                if isinstance(row, dict) and key != 'navm':     # a partial override
                    fields = [(value, types[int(at)]) for at, value in row.items()]
                elif isinstance(row, list) and len(row) == len(types):
                    fields = list(zip(row, types))
                else:
                    return False
                if not all(isinstance(value, t) for value, t in fields):
                    return False
                if key == 'navm' and not 0 <= row[0] <= size - 24:
                    return False
    except (TypeError, KeyError, ValueError, IndexError):
        return False
    return True


def ref_fields(p, off, flags, cell):
    d = dict(subrecords(p.body(off)))
    out = {'cell': cell, 'disabled': bool(flags & DISABLED), 'base': None, 'pos': None, 'rot': None,
           'teleport': None}
    if len(d.get('NAME', b'')) >= 4:
        out['base'] = p.gid(struct.unpack_from('<I', d['NAME'])[0])
    if len(d.get('DATA', b'')) >= 24:
        v = struct.unpack_from('<6f', d['DATA'])
        out['pos'], out['rot'] = v[0:3], v[3:6]
    if len(d.get('XTEL', b'')) >= 4:
        out['teleport'] = p.gid(struct.unpack_from('<I', d['XTEL'])[0])
    return out


def build_index(p):
    """The navmesh, cell and worldspace records of one plugin, a deleted one as [gid, None]."""
    cells, worlds, navm = [], [], []
    tables = {b'CELL': cells, b'WRLD': worlds, b'NAVM': navm}
    for off, world, _, _ in p.walk((b'CELL', b'WRLD')):
        sig, _, flags, fid = p.header(off)
        out = tables.get(sig)
        if out is None:
            continue
        gid = p.gid(fid)
        if flags & DELETED:
            out.append([gid, None])
        elif sig == b'NAVM':
            head = p.head_of(off, 'NVNM', 16)
            if head is None:
                continue
            if len(head) < 16:
                raise PluginError(f'{p.name}: navmesh {gid} is too short')
            w, = struct.unpack_from('<I', head, 8)
            if w:
                gy, gx = struct.unpack_from('<hh', head, 12)
                out.append([gid, [off, p.gid(w), None, gx, gy]])
            else:
                out.append([gid, [off, None, p.gid(struct.unpack_from('<I', head, 12)[0]), None, None]])
        else:
            d = dict(subrecords(p.body(off)))
            edid = zstr(d.get('EDID', b''))
            # A partial override (CELL: often EDID alone) keeps every field it does not carry, so only those it
            # carries are listed, by their place in the row. Its persistent flag is taken only when set.
            partial = flags & PARTIAL
            if sig == b'WRLD':
                out.append([gid, ({'0': edid} if 'EDID' in d else {}) if partial else [edid]])
                continue
            interior = bool(d.get('DATA', b'') and d['DATA'][0] & 1)
            persist = bool(flags & PERSISTENT)
            gx = gy = None
            if not interior and not persist and len(d.get('XCLC', b'')) >= 8:
                gx, gy = struct.unpack_from('<ii', d['XCLC'])
            row = [edid, p.gid(world), interior, persist, gx, gy]
            if partial:
                carried = ('EDID' in d, world, 'DATA' in d, persist, gx is not None, gy is not None)
                row = {str(at): value for at, value in enumerate(row) if carried[at]}
            out.append([gid, row])
    return {'cells': cells, 'worlds': worlds, 'navm': navm}
