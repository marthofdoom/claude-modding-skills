"""Real navmeshes through the self-check. Skipped, with the reason, when a variable is not set.

    NAVMESH_SKYRIM_DATA=<Data> NAVMESH_STARFIELD_DATA=<Data> python3 <this file>

Starfield: the whole base game and official add-ons take a few minutes and about 250 MB.
"""
import os
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

from navmesh import selfcheck, world  # noqa: E402

# Starfield.esm holds six navmeshes with 12-byte vertices and no other sign of it; they are refused
STARFIELD_KNOWN_BAD = {f'starfield.esm:{i}' for i in ('110ad3', '14fc69', '17fec6', '1ba29e', '1ba29f', '2f01ca')}


class Real(unittest.TestCase):
    def check(self, game, known_bad):
        data = os.environ.get(f'NAVMESH_{game.upper()}_DATA')
        if not data or not os.path.isdir(data):
            self.skipTest(f'NAVMESH_{game.upper()}_DATA does not name a folder')
        with tempfile.TemporaryDirectory() as tmp:
            w = world.World(data, game, cache=os.environ.get('NAVMESH_CACHE') or tmp)
            st = selfcheck.run(w)
        bad = {f.split()[1].rstrip(':') for f in st['failures']}
        print(f'\n{game}: {st}', file=sys.stderr)
        self.assertGreater(st['passed'], 1000)
        self.assertLessEqual(bad, known_bad)
        self.assertEqual(st['failed'], len(bad))
        self.assertEqual(st['unknown_link_kind'], 0)

    def test_skyrim(self):
        self.check('skyrim', set())

    def test_starfield(self):
        self.check('starfield', STARFIELD_KNOWN_BAD)


if __name__ == '__main__':
    unittest.main()
