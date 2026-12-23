"""python3 <skill>/scripts/lib/navmesh/tests/test_navmesh.py    (made-up records only, no game needed)"""
import contextlib
import io
import json
import math
import os
import struct
import sys
import tempfile
import unittest
import zlib

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(os.path.dirname(HERE))]

import synth  # noqa: E402
from navmesh import cli, esm, inferred, nvnm, selfcheck, skyrim, starfield, svg, world  # noqa: E402
from navmesh.graph import Graph  # noqa: E402


class Layouts(unittest.TestCase):
    def test_skyrim(self):
        m = skyrim.parse(synth.nvnm12(doors=[(2, 7, 0x123)], links=[(0, 0x800, 4)], cover=[1], cell=0x55))
        self.assertEqual((m.cell, m.world, len(m.verts), len(m.tris), m.doors, m.links),
                         (0x55, 0, 5, 3, [(2, 0x123)], [(0, 0x800, 4, None)]))
        self.assertEqual(m.edges[1], (0, 2, -1))

    def test_starfield(self):
        m = starfield.parse(synth.nvnm17(doors=[(2, 7, 0x123)], links=[(0, 0x800, 4, 2)], world=0x3c, grid=(3, -2)))
        self.assertEqual((m.world, m.gx, m.gy, len(m.tris), m.doors, m.links),
                         (0x3c, 3, -2, 3, [(2, 0x123)], [(0, 0x800, 4, 2)]))
        self.assertEqual(m.verts[4], (4.0, 0.0, 0.0))

    def test_unknown_version_and_magic_are_refused(self):
        for parse, blob in ((skyrim.parse, synth.nvnm12()), (starfield.parse, synth.nvnm17())):
            for bad in (struct.pack('<I', 11) + blob[4:], struct.pack('<I', 18) + blob[4:]):
                with self.assertRaisesRegex(nvnm.NavmeshError, 'version'):
                    parse(bad)
            with self.assertRaisesRegex(nvnm.NavmeshError, 'magic'):
                parse(blob[:4] + b'\0\0\0\0' + blob[8:])
        with self.assertRaisesRegex(nvnm.NavmeshError, 'version'):
            starfield.parse(synth.nvnm12())

    def test_sizes(self):
        for parse, blob in ((skyrim.parse, synth.nvnm12()), (starfield.parse, synth.nvnm17())):
            for cut in range(0, len(blob), 7):
                with self.assertRaises(nvnm.NavmeshError):
                    parse(blob[:cut])
            with self.assertRaises(nvnm.NavmeshError):
                parse(blob + b'\0')
            with self.assertRaisesRegex(nvnm.NavmeshError, 'do not fit'):     # a huge count, nothing allocated
                parse(blob[:16] + struct.pack('<I', 0xffffffff) + blob[20:])

    def test_indices(self):
        bad_tris = {'vertex': (0, 1, 9, -1, -1, -1, 0), 'neighbor': (0, 1, 2, 5, -1, -1, 0),
                    'edge link': (0, 1, 2, 0, -1, -1, 1)}
        for what, tri in bad_tris.items():
            for make, parse in ((synth.nvnm12, skyrim.parse), (synth.nvnm17, starfield.parse)):
                with self.assertRaisesRegex(nvnm.NavmeshError, what):
                    parse(make(tris=[tri]))
        with self.assertRaisesRegex(nvnm.NavmeshError, 'door'):
            skyrim.parse(synth.nvnm12(doors=[(3, 0, 1)]))
        with self.assertRaisesRegex(nvnm.NavmeshError, 'edge 3'):
            starfield.parse(synth.nvnm17(links=[(0, 1, 0, 3)]))
        with self.assertRaisesRegex(nvnm.NavmeshError, 'cover'):
            starfield.parse(synth.nvnm17(mapping=((0, 1),)))
        with self.assertRaisesRegex(nvnm.NavmeshError, 'not a number'):
            skyrim.parse(synth.nvnm12(verts=[(math.nan, 0, 0)] + synth.STRIP_VERTS[1:]))

    def test_stale_waypoint_is_counted(self):
        m = starfield.parse(synth.nvnm17(waypoints=((0, 0, 0, 3, 0), (0, 0, 0, 0xffff, 0))))
        self.assertEqual(m.stale_waypoints, 1)

    def test_neighbor_faults(self):
        m = skyrim.parse(synth.nvnm12())
        self.assertEqual(nvnm.neighbor_faults(m, 0.1), (0, 0))
        m = skyrim.parse(synth.nvnm12(tris=[synth.STRIP_TRIS[0], (2, 1, 3, -1, 2, -1, 0), synth.STRIP_TRIS[2]]))
        self.assertEqual(nvnm.neighbor_faults(m, 0.1), (1, 0))
        m = skyrim.parse(synth.nvnm12(tris=[synth.STRIP_TRIS[0], (1, 2, 3, 0, 2, -1, 0), synth.STRIP_TRIS[2]]))
        self.assertGreater(nvnm.neighbor_faults(m, 0.1)[1], 0)


class Records(unittest.TestCase):
    def open(self, blob, name='A.esm', game='skyrim'):
        d = tempfile.mkdtemp(dir=self.dir.name)
        path = os.path.join(d, name)
        with open(path, 'wb') as f:
            f.write(blob)
        return esm.Plugin(path, game, [d])

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def test_group_smaller_than_its_header(self):
        bad = b'GRUP' + struct.pack('<I', 8) + b'CELL' + bytes(12)
        with self.assertRaisesRegex(esm.PluginError, 'does not fit'):
            list(self.open(synth.plugin(bad)).walk())
        nested = synth.group(b'CELL', 0, bad)
        with self.assertRaisesRegex(esm.PluginError, 'does not fit'):
            list(self.open(synth.plugin(nested)).walk())

    def test_record_past_group_end(self):
        r = synth.base(b'STAT', 1, 'x')
        grp = synth.group(b'CELL', 0, r[:-3])
        with self.assertRaisesRegex(esm.PluginError, 'runs past'):
            list(self.open(synth.plugin(grp + b'GRUP')).walk({b'CELL'}))

    def test_group_past_file_end(self):
        with self.assertRaises(esm.PluginError):
            list(self.open(synth.plugin(synth.group(b'CELL', 0, b'')[:4] + struct.pack('<I', 999) + bytes(16))).walk())

    def test_inflate_is_bounded(self):
        with self.assertRaisesRegex(esm.PluginError, 'more than'):
            esm.inflate(b'', esm.MAX_RECORD + 1)
        with self.assertRaisesRegex(esm.PluginError, 'cut short or not'):
            esm.inflate(zlib.compress(bytes(100000)), 10)

    def test_a_record_over_16_mb_is_refused(self):
        r = synth.base(b'STAT', 1, 'x')[:24]
        body = struct.pack('<I', (1 << 24) + 1) + zlib.compress(bytes((1 << 24) + 1))
        blob = synth.plugin(synth.group(b'CELL', 0, r[:4] + struct.pack('<II', len(body), 0x40000) + r[12:] + body))
        p = self.open(blob)
        with self.assertRaisesRegex(esm.PluginError, 'more than 16777216'):
            p.body(next(p.walk())[0])

    def test_subrecord_past_record(self):
        with self.assertRaises(esm.PluginError):
            esm.subrecords(b'NVNM' + struct.pack('<H', 50) + b'abc')

    def test_long_compressed_subrecord_head(self):
        r = synth.navm(5, synth.nvnm17(cell=0x77) + bytes(70000), compress=True)
        p = self.open(synth.plugin(synth.group(b'CELL', 0, r)))
        off = next(p.walk())[0]
        self.assertEqual(struct.unpack_from('<I', p.head_of(off, 'NVNM', 16), 12)[0], 0x77)

    def test_form_ids(self):
        p = self.open(synth.plugin(b'', ['Base.esm']), 'Mod.esl')
        self.assertEqual((p.gid(0x00012345), p.gid(0x01000abc), p.gid(0)), ('base.esm:012345', 'mod.esl:000abc', None))


def starfield_game(folder):
    """One interior cell with a navmesh of two meshes, doors and a plug; a master and a mod overriding it."""
    cell, mesh_a, mesh_b, door, load, locker, plug = 0x100, 0x200, 0x201, 0x300, 0x301, 0x302, 0x303
    bases = (synth.top(b'DOOR', [synth.base(b'DOOR', 0x10, 'KitWallMid_Door01'),
                                 synth.base(b'DOOR', 0x11, 'Locker01')])
             + synth.top(b'STAT', [synth.base(b'STAT', 0x12, 'KitRmSmWallMid_PlugA01')]))
    # mesh a: the strip; its triangle 2, edge 1 is a portal to mesh b's triangle 0, edge 2
    tris_a = [synth.STRIP_TRIS[0], synth.STRIP_TRIS[1], (3, 1, 4, 1, 0, -1, 2)]
    a = synth.nvnm17(tris=tris_a, links=[(0, mesh_b, 0, 2)], doors=[(0, 0, load)], cell=cell)
    b = synth.nvnm17(verts=[(4, 0, 0), (6, 0, 0), (3, 2, 0)], tris=[(0, 1, 2, -1, -1, 0, 4)],
                     links=[(0, mesh_a, 2, 1)], cell=cell)
    refs = [synth.ref(door, 0x10, (0.6, 0.6, 0)), synth.ref(load, 0x10, (5, 0.5, 0), teleport=0x999),
            synth.ref(locker, 0x11, (2, 1, 0)), synth.ref(plug, 0x12, (4.5, 0.5, 0))]
    content = bases + synth.interior([(synth.cell_record(cell, 'TestSite'), cell,
                                       [synth.navm(mesh_a, a, compress=True), synth.navm(mesh_b, b), *refs])])
    with open(os.path.join(folder, 'Starfield.esm'), 'wb') as f:
        f.write(synth.plugin(content))


class Queries(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.data = os.path.join(self.dir.name, 'Data')
        self.cache = os.path.join(self.dir.name, 'cache')
        os.mkdir(self.data)
        starfield_game(self.data)

    def world(self, **kw):
        return world.World(self.data, cache=self.cache, **kw)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli.main(['--data', self.data, '--cache', self.cache, *argv])
        return out.getvalue()

    def test_path_and_islands(self):
        w = self.world()
        place = w.place('testsite')
        meshes = w.meshes(place)
        graph = Graph(meshes)
        self.assertEqual(len(graph.islands()), 1)
        a, b = ('starfield.esm:000200', 0), ('starfield.esm:000201', 0)
        length, way = graph.path(a, b)
        self.assertEqual((way[0], way[-1], len(way)), (a, b, 4))
        self.assertGreater(length, 0)
        meshes[1].links = [(0, 'starfield.esm:000200', 1, 1)]           # the way back now names another triangle
        self.assertIsNone(Graph(meshes).path(a, b))
        self.assertEqual(len(Graph(meshes).islands()), 2)

    def test_one_way_neighbor_is_a_wall(self):
        w = self.world()
        meshes = w.meshes(w.place('TestSite'))
        meshes[0].edges[1] = (-1, 2, -1)
        self.assertIsNone(Graph(meshes).path(('starfield.esm:000200', 0), ('starfield.esm:000200', 1)))

    def test_nearest(self):
        w = self.world()
        graph = Graph(w.meshes(w.place('TestSite')))
        self.assertEqual(graph.nearest((0.2, 0.2, 0))[0], ('starfield.esm:000200', 0))

    def test_inferred_doorways(self):
        w = self.world()
        place = w.place('TestSite')
        found = inferred.doorways(w, place, Graph(w.meshes(place)))
        self.assertTrue(all(d['inferred'] for d in found))
        kinds = {d['kind']: d for d in found}
        self.assertEqual(sorted(kinds), ['door', 'load door', 'opening'])
        self.assertEqual(kinds['opening']['position'], (2.5, 0.5, 0.0))       # 2 m along the plug's -x
        refs = [r for d in found for r in d['refs']]
        self.assertNotIn('starfield.esm:000302', refs)                       # the locker
        self.assertTrue(kinds['door']['triangles'])

    def test_override_and_delete(self):
        over = synth.interior([(synth.cell_record(0x100, 'TestSite'), 0x100,
                                [synth.navm(0x201, synth.nvnm17(), flags=0x20),
                                 synth.ref(0x300, 0x10, (0, 0, 0), flags=0x20)])])
        with open(os.path.join(self.data, 'Mod.esm'), 'wb') as f:
            f.write(synth.plugin(over, ['Starfield.esm']))
        w = self.world(plugins=['Starfield.esm', 'Mod.esm'])
        place = w.place('TestSite')
        self.assertEqual(w.mesh_ids(place), ['starfield.esm:000200'])
        self.assertNotIn('starfield.esm:000300', w.refs(cells=w.cells_of(place)))
        st = selfcheck.run(w)
        self.assertEqual((st['records'], st['passed'], st['deleted'], st['link_target_not_loaded']), (3, 2, 1, 1))

    def mod(self, name, content, masters=('Starfield.esm',), flags=0):
        with open(os.path.join(self.data, name), 'wb') as f:
            f.write(synth.plugin(content, masters, flags))

    def test_partial_cell_override_keeps_the_cell(self):
        partial = synth.rec(b'CELL', 0x100, [(b'EDID', b'TestSite\0')], 0x4000)
        self.mod('Patch.esm', synth.interior([(partial, 0x100, [])]))
        w = self.world(plugins=['Starfield.esm', 'Patch.esm'])
        place = w.place('TestSite')
        self.assertEqual((place.kind, len(w.meshes(place))), ('interior', 2))
        self.assertIn('TestSite\tstarfield.esm:000100\tinterior\t2',
                      self.run_cli('--plugins', 'Starfield.esm,Patch.esm', 'cells', 'TestSite'))

    def test_partial_override_changes_only_what_it_carries(self):
        renamed = synth.rec(b'CELL', 0x100, [(b'EDID', b'Renamed\0')], 0x4000)
        self.mod('Patch.esm', synth.interior([(renamed, 0x100, [])]))
        w = self.world(plugins=['Starfield.esm', 'Patch.esm'])
        self.assertEqual(w.place('Renamed').kind, 'interior')

    def test_selfcheck(self):
        st = selfcheck.run(self.world())
        self.assertEqual((st['passed'], st['failed'], st['links'], st['portals_with_a_way_back']), (2, 0, 2, 2))

    def test_selfcheck_names_a_bad_mesh(self):
        bad = synth.interior([(synth.cell_record(0x400, 'Bad'), 0x400,
                               [synth.navm(0x500, struct.pack('<I', 99) + synth.nvnm17()[4:])])])
        with open(os.path.join(self.data, 'Bad.esm'), 'wb') as f:
            f.write(synth.plugin(bad, ['Starfield.esm']))
        st = selfcheck.run(self.world(plugins=['Starfield.esm', 'Bad.esm']), ['Bad.esm'])
        self.assertEqual((st['records'], st['failed']), (1, 1))
        self.assertIn('version 99', st['failures'][0])

    def test_cli(self):
        self.assertIn('TestSite\tstarfield.esm:000100\tinterior\t2', self.run_cli('cells'))
        tris = json.loads(self.run_cli('tris', 'TestSite'))
        self.assertEqual(sum(len(m['triangles']) for m in tris['meshes']), 4)
        doors = json.loads(self.run_cli('doors', 'starfield.esm:100'))
        self.assertEqual(doors['navmesh_door_links'][0]['leads_to'], 'starfield.esm:000999')
        self.assertEqual(doors['navmesh_door_links'][0]['base'], 'KitWallMid_Door01')
        self.assertIn('4 triangles, 1 islands', self.run_cli('islands', 'TestSite'))
        self.assertTrue(self.run_cli('path', 'TestSite', '0.2,0.2,0', 'starfield.esm:000201/0').startswith('yes'))
        out = os.path.join(self.dir.name, 'a.svg')
        self.run_cli('--out', out, 'svg', 'TestSite')
        with open(out) as f:
            self.assertIn('<polygon', f.read())
        self.assertIn('"failed": 0', self.run_cli('selfcheck'))

    def test_path_reports_how_far_the_points_were_moved(self):
        out = self.run_cli('path', 'TestSite', '0.5,0.5,1.5', '3,-0.5,0')
        self.assertIn('start 0.5,0.5,1.5 lies 0.00 beside and 1.50 above triangle starfield.esm:000200/0 (used instead)',
                      out)
        self.assertIn('goal 3,-0.5,0 lies 0.', out)
        self.assertNotIn('lies', self.run_cli('path', 'TestSite', 'starfield.esm:000200/0', 'starfield.esm:000201/0'))

    def two_floors(self):
        """TestSite's first mesh as two floors, at heights 0 (triangle 0) and 3.5 (triangle 1)."""
        verts = [(0, 0, 0), (2, 0, 0), (0, 2, 0), (0, 0, 3.5), (2, 0, 3.5), (0, 2, 3.5)]
        tris = [(0, 1, 2, -1, -1, -1, 0), (3, 4, 5, -1, -1, -1, 0)]
        with open(os.path.join(self.data, 'Mod.esm'), 'wb') as f:
            f.write(synth.plugin(synth.interior([(synth.cell_record(0x100, 'TestSite'), 0x100, [
                synth.navm(0x200, synth.nvnm17(verts=verts, tris=tris, cell=0x100))])]), ['Starfield.esm']))

    def test_the_nearer_floor_is_used_and_the_answer_says_where_the_point_lies(self):
        self.two_floors()
        for z, lies, tri in (('1.8', '1.70 below', 1), ('1.7', '1.70 above', 0)):
            out = self.run_cli('--plugins', 'Starfield.esm,Mod.esm', 'path', 'TestSite', f'0.5,0.5,{z}', '0.5,0.5,0')
            self.assertIn(f'start 0.5,0.5,{z} lies 0.00 beside and {lies} triangle starfield.esm:000200/{tri} '
                          '(used instead)', out)
        with self.assertRaisesRegex(SystemExit, 'it lies 0.00 beside and 2.50 above triangle starfield.esm:000200/1'):
            self.run_cli('--plugins', 'Starfield.esm,Mod.esm', 'path', 'TestSite', '0.5,0.5,6', '0.5,0.5,0')

    def test_height_is_read_from_the_slope_of_the_triangle(self):
        meshes = self.world().meshes(self.world().place('TestSite'))[:1]
        meshes[0].verts = [(0, 0, 0), (4, 0, 4), (0, 4, 8)]             # z = x + 2y
        meshes[0].tris, meshes[0].edges, meshes[0].flags = [(0, 1, 2)], [(-1, -1, -1)], [0]
        _, across, up, away = Graph(meshes).nearest((1, 0.5, 3))
        self.assertEqual((across, round(up, 6), round(away, 6)), (0.0, 1.0, 1.0))

    def test_no_triangle_near_the_point_is_named(self):
        meshes = self.world().meshes(self.world().place('TestSite'))
        with self.assertRaisesRegex(ValueError, 'no triangle near the point'):
            Graph(meshes).nearest((1.7e308, 1.7e308, 0))
        with self.assertRaisesRegex(SystemExit, 'navmesh: no triangle near the point'):
            self.run_cli('path', 'TestSite', '1.7e308,1.7e308,0', '0.5,0.5,0')
        for m in meshes:
            m.verts, m.tris, m.edges, m.flags, m.links, m.doors = [], [], [], [], [], []
        with self.assertRaisesRegex(ValueError, 'no triangle near the point'):
            Graph(meshes).nearest((0, 0, 0))

    def test_path_refuses_far_and_non_finite_points(self):
        for point in ('0.5,0.5,-900', '0.5,0.5,2.1', '9000,0,0', '8.5,0,0'):
            with self.assertRaisesRegex(SystemExit, 'limit'):
                self.run_cli('path', 'TestSite', point, '0.5,0.5,0')
            with self.assertRaisesRegex(SystemExit, 'limit'):
                self.run_cli('path', 'TestSite', '0.5,0.5,0', point)
        for point in ('nan,0,0', '0,inf,0', '0,0,1e999'):
            with self.assertRaisesRegex(SystemExit, 'finite'):
                self.run_cli('path', 'TestSite', point, '0.5,0.5,0')

    def test_point_near_an_edge_uses_the_nearest_triangle(self):
        # outside every outline, 0.5 from the edge of triangle 0 and farther from its center than the limit allows
        meshes = self.world().meshes(self.world().place('TestSite'))
        meshes[0].verts = [(x * 10, y * 10, z) for x, y, z in meshes[0].verts]
        node, across, up, away = Graph(meshes[:1]).nearest((-0.5, 10, 0))
        self.assertEqual((node[1], round(across, 2), up, round(away, 2)), (0, 0.5, 0.0, 0.5))

    def test_a_master_that_changes_class_rebuilds_the_index(self):
        record = synth.interior([(synth.cell_record(0x851, 'Own'), 0x851, [synth.navm(0x852, synth.nvnm17(cell=0x851))])])
        self.mod('M.esm', b'', ())
        self.mod('Dep.esm', record, ('M.esm',))
        plugins = ['M.esm', 'Dep.esm']
        self.assertEqual(self.world(plugins=plugins).place('Own').key, 'm.esm:000851')
        self.mod('M.esm', b'', (), esm.MEDIUM)                      # Dep.esm itself is unchanged
        self.assertEqual(self.world(plugins=plugins).place('Own').key, 'dep.esm:000851')

    def test_masters_must_be_loaded_first(self):
        self.mod('Mod.esm', b'')
        for plugins in (['Mod.esm'], ['Mod.esm', 'Starfield.esm']):
            with self.assertRaisesRegex(SystemExit, 'Mod.esm: master Starfield.esm is not loaded before it'):
                self.world(plugins=plugins)
        self.world(plugins=['starfield.esm', 'Mod.esm'])

    def test_path_takes_negative_coordinates(self):
        out = self.run_cli('path', 'TestSite', '-0.5,0.5,0', '-.5,1,-1')
        self.assertIn('start -0.5,0.5,0 lies 0.50 beside', out)
        self.assertIn('goal -.5,1,-1 lies 0.50 beside and 1.00 below', out)
        with self.assertRaisesRegex(SystemExit, 'finite'):
            self.run_cli('path', 'TestSite', '-inf,0,0', '0,0,0')

    def test_a_no_names_the_one_way_links_it_ignored(self):
        ask = ('path', 'TestSite', 'starfield.esm:000200/0', 'starfield.esm:000201/0')
        a = synth.nvnm17(tris=[synth.STRIP_TRIS[0], synth.STRIP_TRIS[1], (3, 1, 4, 1, -1, -1, 0)], cell=0x100)
        with open(os.path.join(self.data, 'Mod.esm'), 'wb') as f:
            f.write(synth.plugin(synth.interior([(synth.cell_record(0x100, 'TestSite'), 0x100,
                                                  [synth.navm(0x200, a)])]), ['Starfield.esm']))
        out = self.run_cli('--plugins', 'Starfield.esm,Mod.esm', *ask)          # b's portal has no way back now
        self.assertTrue(out.startswith('no: not connected'))
        self.assertIn('1 one-way link or portal was ignored', out)
        self.assertNotIn('ignored', self.run_cli(*ask))

    def test_a_bad_pattern_and_a_damaged_cache_are_named(self):
        with self.assertRaisesRegex(SystemExit, 'navmesh: bad pattern'):
            self.run_cli('cells', '(')
        self.run_cli('cells')
        names = os.listdir(self.cache)
        good = {}
        for name in names:
            with open(os.path.join(self.cache, name)) as f:
                good[name] = json.load(f)
        navm = good[names[0]]['navm'][0]
        bad = [[], {}, {'cells': 1, 'worlds': [], 'navm': []},
               {'cells': [['a.esm:000001', ['x']]], 'worlds': [], 'navm': []},
               {'cells': [], 'worlds': [], 'navm': [[navm[0], [10 ** 9, *navm[1][1:]]]]},
               {'cells': [], 'worlds': [], 'navm': [[navm[0], ['0', *navm[1][1:]]]]}]
        for content in bad:
            for name in names:
                with open(os.path.join(self.cache, name), 'w') as f:
                    json.dump(content, f)
            with self.assertRaisesRegex(SystemExit, 'damaged cache file'):
                self.run_cli('islands', 'TestSite')

    def test_cache_and_refusals(self):
        self.world()
        self.assertTrue(os.listdir(self.cache))
        for path in (world.SKILL, os.path.join(world.SKILL, 'cache')):
            with self.assertRaisesRegex(SystemExit, 'inside the skill'):
                world.cache_dir(path)
            with self.assertRaisesRegex(SystemExit, 'inside the skill'):
                self.run_cli('--out', os.path.join(path, 'x.txt'), 'cells')


class LoadOrder(unittest.TestCase):
    """Which copy of a record wins, and how Starfield's full, medium and small files and light plugins number forms."""
    A, B = 'starfield.esm:000200', 'starfield.esm:000201'

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.data = os.path.join(self.dir.name, 'Data')
        os.mkdir(self.data)
        starfield_game(self.data)

    def mod(self, name, content, masters=('Starfield.esm',), flags=0):
        with open(os.path.join(self.data, name), 'wb') as f:
            f.write(synth.plugin(content, masters, flags))

    def world(self, *mods):
        return world.World(self.data, plugins=['Starfield.esm', *mods], cache=os.path.join(self.dir.name, 'cache'))

    def site(self, *records, cell=0x100, edid='TestSite'):
        return synth.interior([(synth.cell_record(cell, edid), cell, list(records))])

    def test_the_last_copy_of_a_navmesh_wins(self):
        for name, x in (('One.esm', 10), ('Two.esm', 20)):
            verts = [(vx + x, vy, z) for vx, vy, z in synth.STRIP_VERTS]
            self.mod(name, self.site(synth.navm(0x200, synth.nvnm17(verts=verts, cell=0x100))))
        self.assertEqual(self.world('One.esm', 'Two.esm').mesh(self.A).verts[0][0], 20)
        self.assertEqual(self.world('Two.esm', 'One.esm').mesh(self.A).verts[0][0], 10)

    def test_a_deleted_navmesh_is_gone(self):
        self.mod('Mod.esm', self.site(synth.navm(0x201, synth.nvnm17(cell=0x100), flags=0x20)))
        w = self.world('Mod.esm')
        self.assertEqual(w.mesh_ids(w.place('TestSite')), [self.A])

    def test_the_last_copy_of_a_ref_wins_and_a_moved_ref_leaves(self):
        door, load = 'starfield.esm:000300', 'starfield.esm:000301'
        self.mod('One.esm', self.site(synth.ref(0x300, 0x10, (1, 1, 0))))
        self.mod('Two.esm', self.site(synth.ref(0x301, 0x10, (7, 7, 7)), cell=0x400, edid='Other'))
        w = self.world('One.esm', 'Two.esm')
        here = w.refs(cells={'starfield.esm:000100'})
        self.assertEqual(here[door]['pos'], (1, 1, 0))
        self.assertNotIn(load, here)
        self.assertEqual(w.refs(ids={load})[load]['cell'], 'starfield.esm:000400')

    def test_the_last_copy_of_a_base_form_wins(self):
        self.mod('Mod.esm', synth.top(b'DOOR', [synth.base(b'DOOR', 0x10, 'Renamed')]))
        w = self.world('Mod.esm')
        self.assertEqual(w.bases(['starfield.esm:000010'])['starfield.esm:000010'], ('DOOR', 'Renamed'))

    def test_a_portal_must_come_back_to_the_same_edge(self):
        w = self.world()
        meshes = w.meshes(w.place('TestSite'))
        meshes[1].links = [(0, self.A, 2, 0)]           # the right triangle, another edge
        self.assertIsNone(Graph(meshes).path((self.A, 0), (self.B, 0)))
        a = synth.nvnm17(tris=[synth.STRIP_TRIS[0], synth.STRIP_TRIS[1], (3, 1, 4, 1, 0, -1, 2)],
                         links=[(0, 0x201, 0, 1)], cell=0x100)
        self.mod('Mod.esm', self.site(synth.navm(0x200, a)))
        st = selfcheck.run(self.world('Mod.esm'))
        self.assertEqual((st['portals_with_a_way_back'], st['portals_without_a_way_back']), (0, 2))

    def test_medium_and_small_files_number_their_own_forms(self):
        for name, flags, own, local in (('Mid.esm', esm.MEDIUM, 0xfd001234, 0x1234),
                                        ('Small.esm', esm.SMALL, 0xfe000abc, 0xabc)):
            self.mod(name, self.site(synth.navm(own, synth.nvnm17(cell=own + 1)), cell=own + 1, edid=name[:-4]),
                     flags=flags)
            w = self.world(name)
            self.assertEqual(w.mesh_ids(w.place(name[:-4])), [f'{name.lower()}:{local:06x}'])
            # its own forms written as a full file's (the index past the last full master) are its own too
            p = w.plugins[1]
            self.assertEqual(p.gid(0x01000851), f'{name.lower()}:000851')
            self.assertEqual(p.gid(0x00000100), 'starfield.esm:000100')

    def test_medium_and_small_masters_are_numbered_apart_from_full_ones(self):
        self.mod('Mid.esm', b'', flags=esm.MEDIUM)
        self.mod('Small.esm', b'', flags=esm.SMALL)
        self.mod('Mod.esm', b'', ('Mid.esm', 'Starfield.esm', 'Small.esm'))
        p = esm.Plugin(os.path.join(self.data, 'Mod.esm'), 'starfield')
        self.assertEqual([p.gid(x) for x in (0x00000100, 0xfd001234, 0xfe000abc, 0x01000005)],
                         ['starfield.esm:000100', 'mid.esm:001234', 'small.esm:000abc', 'mod.esm:000005'])

    def test_a_later_medium_or_small_master_is_found_by_its_index(self):
        for name, flags in (('Mid.esm', esm.MEDIUM), ('Mid2.esm', esm.MEDIUM), ('Small.esm', esm.SMALL),
                            ('Small2.esm', esm.SMALL)):
            self.mod(name, b'', flags=flags)
        self.mod('Mod.esm', b'', ('Starfield.esm', 'Mid.esm', 'Mid2.esm', 'Small.esm', 'Small2.esm'))
        p = esm.Plugin(os.path.join(self.data, 'Mod.esm'), 'starfield')
        self.assertEqual([p.gid(x) for x in (0xfd011234, 0xfe001abc)], ['mid2.esm:001234', 'small2.esm:000abc'])

    def test_a_partial_override_with_data_changes_interior(self):
        self.mod('One.esm', synth.interior([(synth.rec(b'CELL', 0x400, [(b'EDID', b'Later\0'),
                                                                       (b'DATA', struct.pack('<H', 0))]), 0x400, [])]))
        partial = synth.rec(b'CELL', 0x400, [(b'DATA', struct.pack('<H', 1))], 0x4000)
        self.mod('Two.esm', synth.interior([(partial, 0x400, [])]), ('Starfield.esm', 'One.esm'))
        self.assertEqual(self.world('One.esm', 'Two.esm').place('Later').kind, 'interior')

    def test_light_plugins_keep_twelve_bits_of_their_own_forms(self):
        for name, flags in (('Mod.esl', 0), ('Flagged.esp', esm.LIGHT)):
            self.mod(name, b'', ('Skyrim.esm',), flags)
            p = esm.Plugin(os.path.join(self.data, name), 'skyrim')
            self.assertEqual((p.gid(0x01123abc), p.gid(0x00123abc)),
                             (f'{name.lower()}:000abc', 'skyrim.esm:123abc'))


class Skyrim(unittest.TestCase):
    """Exterior grid cells, and the link kinds Skyrim has."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        wrld, c1, c2 = 0x3c, 0x40, 0x41
        a = synth.nvnm12(tris=[synth.STRIP_TRIS[0], synth.STRIP_TRIS[1], (3, 1, 4, 1, 0, -1, 2)],
                         links=[(2, 0x201, 0)], world=wrld, grid=(0, 0))
        b = synth.nvnm12(world=wrld, grid=(1, -1))
        content = synth.world(wrld, 'TestWorld', (None, 0, []), [
            (synth.cell_record(c1, 'First', False, (0, 0)), c1, [synth.navm(0x200, a)]),
            (synth.cell_record(c2, '', False, (1, -1)), c2, [synth.navm(0x201, b)])])
        with open(os.path.join(self.dir.name, 'Skyrim.esm'), 'wb') as f:
            f.write(synth.plugin(content))
        self.world = world.World(self.dir.name, cache=os.path.join(self.dir.name, 'c'))

    def test_places(self):
        w = self.world
        self.assertEqual(w.game, 'skyrim')
        self.assertEqual(len(w.mesh_ids(w.place('TestWorld'))), 2)
        self.assertEqual(w.mesh_ids(w.place('testworld@1,-1')), ['skyrim.esm:000201'])
        self.assertEqual(w.mesh_ids(w.place('First')), ['skyrim.esm:000200'])
        self.assertEqual(w.names()['grid', 'skyrim.esm:00003c', 0, 0], 'TestWorld/First')

    def test_partial_overrides_of_a_world_and_its_cells(self):
        wrld = synth.rec(b'WRLD', 0x3c, [(b'FULL', b'x\0')], 0x4000)
        cell = synth.rec(b'CELL', 0x40, [(b'FULL', b'x\0')], 0x4000)
        inner = synth.group(0, 4, synth.group(0, 5, cell))
        with open(os.path.join(self.dir.name, 'Patch.esm'), 'wb') as f:
            f.write(synth.plugin(synth.group(b'WRLD', 0, wrld + synth.group(0x3c, 1, inner)), ['Skyrim.esm']))
        w = world.World(self.dir.name, plugins=['Skyrim.esm', 'Patch.esm'], cache=os.path.join(self.dir.name, 'c'))
        self.assertEqual(w.names()['grid', 'skyrim.esm:00003c', 0, 0], 'TestWorld/First')
        self.assertEqual(w.mesh_ids(w.place('First')), ['skyrim.esm:000200'])

    def test_a_partial_override_with_xclc_moves_the_cell(self):
        cell = synth.rec(b'CELL', 0x40, [(b'XCLC', struct.pack('<iiI', 5, -3, 0))], 0x4000)
        inner = synth.group(0, 4, synth.group(0, 5, cell))
        with open(os.path.join(self.dir.name, 'Patch.esm'), 'wb') as f:
            f.write(synth.plugin(synth.group(b'WRLD', 0, synth.group(0x3c, 1, inner)), ['Skyrim.esm']))
        w = world.World(self.dir.name, plugins=['Skyrim.esm', 'Patch.esm'], cache=os.path.join(self.dir.name, 'c'))
        place = w.place('First')
        self.assertEqual((place.kind, place.grid), ('grid', (5, -3)))

    def test_path_takes_a_point_up_to_140_units_from_the_navmesh(self):
        def path(z):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.main(['--data', self.dir.name, '--cache', os.path.join(self.dir.name, 'c'), 'path', 'First',
                          f'0.5,0.5,{z}', 'skyrim.esm:000200/0'])
            return out.getvalue()

        self.assertIn('139.00 above', path(139))
        with self.assertRaisesRegex(SystemExit, 'past the limit of 140'):
            path(141)

    def test_drop_is_one_way_and_only_when_asked(self):
        meshes = self.world.meshes(self.world.place('TestWorld'))
        top, low = ('skyrim.esm:000200', 0), ('skyrim.esm:000201', 0)
        self.assertIsNone(Graph(meshes).path(top, low))
        self.assertIsNotNone(Graph(meshes, drops=True).path(top, low))
        self.assertIsNone(Graph(meshes, drops=True).path(low, top))

    def test_svg_marks_doors(self):
        meshes = self.world.meshes(self.world.place('TestWorld'))
        text = svg.render(meshes, skyrim, 'a<b', [(0, 0, 0)])
        self.assertIn('#d33', text)
        self.assertIn('a&lt;b', text)


if __name__ == '__main__':
    unittest.main()
