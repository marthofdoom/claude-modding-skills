"""Skyrim: the same triangles and door links as envextract (reference.md, "Sources") on a sample of real cells.

    NAVMESH_SKYRIM_DATA=<Skyrim SE Data> NAVMESH_ENVEXTRACT=<envextract folder> python3 <this file>

Optional, a mod list instead of the five masters: NAVMESH_MO2_LIST=<MO2 folder> NAVMESH_MO2_PROFILE=<profile>.
NAVMESH_SAMPLE: how many cells (default 60). Skipped, with the reason, when the data or envextract is missing.

envextract's own record walk, override rule, ids and NVNM decoder are used on its side, one record at a time.
"""
import os
import random
import struct
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

from navmesh import esm, world  # noqa: E402

DATA = os.environ.get('NAVMESH_SKYRIM_DATA', '')
ENVEXTRACT = os.environ.get('NAVMESH_ENVEXTRACT', '')
MO2, PROFILE = os.environ.get('NAVMESH_MO2_LIST'), os.environ.get('NAVMESH_MO2_PROFILE')
SAMPLE = int(os.environ.get('NAVMESH_SAMPLE', '60'))


def missing():
    if not esm.find_file([DATA], 'Skyrim.esm') if DATA else True:
        return 'NAVMESH_SKYRIM_DATA does not name a folder with Skyrim.esm'
    if not os.path.isfile(os.path.join(ENVEXTRACT, 'navm.py')):
        return 'NAVMESH_ENVEXTRACT does not name the envextract folder'


@unittest.skipIf(missing(), str(missing()))
class Envextract(unittest.TestCase):
    def test_same_triangles_and_door_links(self):
        sys.path.append(ENVEXTRACT)
        import navm as their_nvnm
        import plugin as their_plugin
        import scan as their_scan
        if MO2 and PROFILE:
            import lists
            order, where, _ = lists.resolve(MO2, PROFILE)
        else:
            order = [n for n in world.skyrim.OFFICIAL if esm.find_file([DATA], n)]
            where = {n.lower(): esm.find_file([DATA], n) for n in order}
        their_scan._ctx(order)

        # their winners: id -> (plugin number, offset, size, flags, place); the bytes stay in the files
        plugins, theirs = [], {}
        for i, name in enumerate(order):
            pg = their_plugin.Plugin(where[name.lower()])
            plugins.append(pg)
            for label, start, end in pg.top_groups():
                if label not in (b'CELL', b'WRLD'):
                    continue
                for sig, flags, fid, off, size, _ in pg.walk(start, end):
                    if sig != b'NAVM':
                        continue
                    key = their_scan.key_of(pg, i, fid)
                    if flags & their_plugin.F_DELETED:
                        theirs.pop(key, None)
                        continue
                    nv = dict(their_plugin.subrecords(pg.data, off, size, flags)).get(b'NVNM')
                    if nv is None:
                        continue
                    w = struct.unpack_from('<I', nv, 8)[0]
                    if w:
                        gy, gx = struct.unpack_from('<hh', nv, 12)
                        place = ('grid', their_scan.key_of(pg, i, w), gx, gy)
                    else:
                        place = ('interior', their_scan.key_of(pg, i, struct.unpack_from('<I', nv, 12)[0]), None, None)
                    theirs[key] = (i, off, size, flags, place)
            if hasattr(esm.mmap, 'MADV_DONTNEED'):
                pg.data.madvise(esm.mmap.MADV_DONTNEED)

        def name_of(key):
            return f'{order[key >> 24].lower()}:{key & 0xffffff:06x}' if key else None

        places = {}
        for key, row in theirs.items():
            kind, at, gx, gy = row[4]
            places.setdefault((kind, name_of(at), gx, gy), []).append(key)

        with tempfile.TemporaryDirectory() as tmp:
            cache = os.environ.get('NAVMESH_CACHE') or tmp
            ours = world.World(DATA, 'skyrim', [where[n.lower()] for n in order], cache=cache)
            self.assertEqual({k: sorted(map(name_of, v)) for k, v in places.items()},
                             {k: sorted(v) for k, v in ours.mesh_places().items()})
            rng = random.Random(1)
            # places with a door link are few, so half of the sample is drawn from the interiors
            inside = sorted(k for k in places if k[0] == 'interior')
            outside = sorted((k for k in places if k[0] == 'grid'), key=str)
            sample = rng.sample(inside, min(SAMPLE // 2, len(inside)))
            sample += rng.sample(outside, min(SAMPLE - len(sample), len(outside)))
            count = dict(cells=0, meshes=0, triangles=0, door_links=0, links=0, mismatches=0)
            bad = []
            for place in sample:
                count['cells'] += 1
                for key in places[place]:
                    i, off, size, flags, _ = theirs[key]
                    pg = plugins[i]
                    a = their_nvnm.parse(dict(their_plugin.subrecords(pg.data, off, size, flags))[b'NVNM'])
                    b = ours.mesh(name_of(key))

                    def ref(raw, pg=pg, i=i):
                        return name_of(their_scan.key_of(pg, i, raw)) if raw else None

                    same = dict(
                        verts=a['verts'] == b.verts,
                        tris=[t[0:3] for t in a['tris']] == b.tris and [t[3:6] for t in a['tris']] == b.edges
                        and [t[6] for t in a['tris']] == b.flags,
                        doors=[(t, ref(r)) for t, _, r in a['doors']] == b.doors,
                        links=[(k, ref(m), t) for k, m, t in a['links']] == [x[:3] for x in b.links])
                    count['meshes'] += 1
                    count['triangles'] += len(a['tris'])
                    count['door_links'] += len(a['doors'])
                    count['links'] += len(a['links'])
                    if not all(same.values()):
                        count['mismatches'] += 1
                        bad.append((place, name_of(key), [k for k, v in same.items() if not v]))
        print(f'\nenvextract comparison over {len(order)} plugins, {len(theirs)} navmeshes: {count}', file=sys.stderr)
        self.assertGreater(count['triangles'], 0)
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
