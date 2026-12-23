"""python3 <skill>/scripts/lib/navmesh/tests/test_readonly.py    (no game needed)

The skill is installed read-only: a copy without write bits is used through the entry script and by a plain import
from outside, and stays byte for byte the same."""
import hashlib
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))


def snapshot(root):
    out = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs + files:
            path = os.path.join(folder, name)
            data = b''
            if os.path.isfile(path):
                with open(path, 'rb') as f:
                    data = f.read()
            out[os.path.relpath(path, root)] = hashlib.sha256(data).hexdigest()
    return out


def set_writable(root, on):
    for folder, dirs, files in os.walk(root):
        for name in [''] + files:
            path = os.path.join(folder, name) if name else folder
            mode = os.stat(path).st_mode
            os.chmod(path, mode | stat.S_IWUSR if on else mode & ~0o222)


class ReadOnly(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.copy = os.path.join(self.tmp, 'navmesh')
        shutil.copytree(SKILL, self.copy, ignore=shutil.ignore_patterns('__pycache__'))
        set_writable(self.copy, False)
        self.addCleanup(shutil.rmtree, self.tmp)
        self.addCleanup(set_writable, self.copy, True)
        self.before = snapshot(self.copy)
        self.env = {k: v for k, v in os.environ.items() if k not in ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX')}

    def run_python(self, *args):
        r = subprocess.run([sys.executable, *args], cwd=self.tmp, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(snapshot(self.copy), self.before)
        return r.stdout

    def test_entry_script(self):
        sys.path.insert(0, HERE)
        import test_navmesh
        data = os.path.join(self.tmp, 'Data')
        os.mkdir(data)
        test_navmesh.starfield_game(data)
        common = [os.path.join(self.copy, 'scripts', 'navmesh'), '--data', data, '--cache',
                  os.path.join(self.tmp, 'cache')]
        for command in (['cells'], ['tris', 'TestSite'], ['doors', 'TestSite'], ['islands', 'TestSite'],
                        ['path', 'TestSite', '0,0,0', '2,2,0'], ['svg', 'TestSite'], ['selfcheck']):
            self.assertTrue(self.run_python(*common, *command))

    def test_import_from_outside(self):
        script = os.path.join(self.tmp, 'outside.py')
        with open(script, 'w') as f:
            f.write('import sys\nsys.path.insert(0, sys.argv[1])\n'
                    'from navmesh import cli, graph, inferred, selfcheck, svg, world\nprint("ok")\n')
        self.assertEqual(self.run_python(script, os.path.join(self.copy, 'scripts', 'lib')), 'ok\n')


if __name__ == '__main__':
    unittest.main()
