"""Reader tests. The ones that read game files run only when GAMEDATA_DATA names the Starfield Data folder.

    GAMEDATA_DATA="<Starfield>/Data" python3 <skill>/scripts/lib/gamedata/tests/test_gamedata.py

Run this file itself: `-m unittest` imports the package before any of it can stop Python writing bytecode.
"""
import glob
import io
import os
import re
import signal
import struct
import sys
import tempfile
import unittest
import warnings
import zlib
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
from gamedata import GameData, ba2, cli, save, schema  # noqa: E402
from gamedata.db import OFFICIAL, env  # noqa: E402
from gamedata.esm import Plugin, subrecords  # noqa: E402
from gamedata.strings import Table  # noqa: E402

DATA = env('DATA')


def sub(sig, data):
    return sig.encode() + struct.pack('<H', len(data)) + data


def record(sig, fid, body, flags=0):
    return sig.encode() + struct.pack('<III8x', len(body), flags, fid) + body


def plugin(folder, name, records=(), masters=(), flags=0):
    head = b''.join(sub('MAST', m.encode() + b'\0') for m in masters)
    with open(os.path.join(folder, name), 'wb') as f:
        f.write(record('TES4', 0, head, flags) + b''.join(records))


def save_file(path, full, small=(), medium=(), chunk=0x40000):
    """A save that carries only what the reader looks at: the header and the plugin lists."""
    def string(x):
        return struct.pack('<H', len(x)) + x.encode()

    def entries(names):     # a name ending in '*' has the further strings a mod's entry carries
        return b''.join(string(n.rstrip('*')) + (b'\1' + string('') + string('') + string('1.0') + b'\0'
                                                 if n.endswith('*') else b'\0') for n in names)

    lists = b''.join(struct.pack('<' + c, len(x)) + entries(x) for c, x in (('B', full), ('H', small), ('I', medium)))
    head = bytes(8)
    body = (b'SFS_SAVEGAME' + struct.pack('<I', len(head)) + head + b'\x99' + string('1.16') * 2 +
            struct.pack('<I', len(lists)) + lists)
    packed = zlib.compress(body)
    top = bytearray(128)
    top[:4] = b'BCPS'
    struct.pack_into('<QQ', top, 24, len(top), len(body))
    struct.pack_into('<I', top, 48, chunk)                  # the most a chunk holds once unpacked
    struct.pack_into('<I', top, 72, len(packed))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(top + packed)


def context(**k):
    return schema.Context(lambda f: f'a.esm:{f:06x}' if f else None, None, 'a.esm', False, **k)


def text(path, *lines):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write('\n'.join(lines) + '\n')


class Synthetic(unittest.TestCase):
    def test_long_subrecord(self):
        body = sub('XXXX', struct.pack('<I', 3)) + b'DATA\0\0abc' + sub('EDID', b'x\0')
        self.assertEqual(subrecords(body), [('DATA', b'abc'), ('EDID', b'x\0')])

    def test_string_tables(self):
        head = struct.pack('<4I', 1, 7, 5, 0)          # one string, id 5 at offset 0
        self.assertEqual(Table(head + b'name\0', 'strings').get(5), 'name')
        self.assertEqual(Table(head + struct.pack('<I', 5) + b'text\0', 'ilstrings').get(5), 'text')
        self.assertIsNone(Table(head + b'name\0', 'strings').get(6))

    def test_leveled_entries_keep_their_conditions(self):
        ctda = struct.pack('<B3xfH2xIIIIi', 0x60, 2.0, 77, 0, 0, 0, 0, -1)
        entry = struct.pack('<H2xIHBx', 3, 0x800, 2, 25)
        subs = [('CTDA', ctda), ('LVLO', entry), ('CTDA', ctda), ('LVLO', entry), ('LVLL', b'\1')]
        out = schema.decode('LVLI', subs, schema.Context(lambda f: f'a.esm:{f:06x}', None, 'a.esm', False))
        self.assertEqual(len(out['conditions']), 1)
        self.assertEqual([len(e.get('conditions', [])) for e in out['entries']], [1, 0])
        self.assertEqual(out['entries'][0]['entry'],
                         {'level': 3, 'form': 'a.esm:000800', 'count': 2, 'chance_none': 25})
        self.assertEqual(out['conditions'][0]['op'], '>=')
        self.assertEqual(out['_other'], {'LVLL': ['01']})

    def test_extract_stays_in_the_folder(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                ba2.extract(None, '../x', d)


    def test_partial_override_keeps_the_other_fields(self):
        with tempfile.TemporaryDirectory() as d:
            plugin(d, 'base.esm', [record('LCTN', 0x800, sub('EDID', b'Town\0') + sub('FULL', b'The Town\0') +
                                          sub('PNAM', struct.pack('<I', 0x801)) + sub('XNAM', struct.pack('<I', 3)))])
            plugin(d, 'patch.esm', [record('LCTN', 0x800, sub('EDID', b'Town\0') + sub('XNAM', struct.pack('<I', 9)),
                                           0x4000)], masters=['base.esm'])
            r = GameData(d, os.path.join(d, 'cache'), ['base.esm', 'patch.esm']).get('Town')
            self.assertEqual((r.get('name'), r.get('parent_location'), r['system_id'], r['plugin']),
                             ('The Town', 'base.esm:000801', 9, 'patch.esm'))
            self.assertTrue(r['partial_merged'])

    def test_partial_location_lists_add_up(self):
        with tempfile.TemporaryDirectory() as d:
            def lctn(flags, *refs):
                return record('LCTN', 0x800, sub('EDID', b'Town\0') + b''.join(sub('ACSR', x) for x in refs), flags)

            plugin(d, 'base.esm', [lctn(0)])
            plugin(d, 'one.esm', [lctn(0x4000, b'aaaa')], masters=['base.esm'])
            plugin(d, 'two.esm', [lctn(0x4000, b'bbbb')], masters=['base.esm'])
            plugin(d, 'three.esm', [lctn(0x4000, b'aaaa')], masters=['base.esm'])
            r = GameData(d, os.path.join(d, 'cache'), ['base.esm', 'one.esm', 'two.esm', 'three.esm']).get('Town')
            self.assertEqual(r['_other']['ACSR'], [b'aaaa'.hex(), b'bbbb'.hex()])

    def test_partial_component_blocks_keep_the_records_own_fields(self):
        with tempfile.TemporaryDirectory() as d:
            def block(name, value):
                return sub('BFCB', name + b'\0') + sub('NAM2', value) + sub('BFCE', b'')

            def wrld(flags, *body):
                return record('WRLD', 0x800, sub('EDID', b'World\0') + b''.join(body), flags)

            plugin(d, 'base.esm', [wrld(0, block(b'One', b'base'), block(b'Two', b'kept'), sub('NAM2', b'mine'))])
            plugin(d, 'patch.esm', [wrld(0x4000, block(b'One', b'new!'))], masters=['base.esm'])
            r = GameData(d, os.path.join(d, 'cache'), ['base.esm', 'patch.esm']).get('World')
            self.assertEqual(r['_other'], {'NAM2': [b'mine'.hex()]})
            self.assertEqual(r['_components'], {'One': {'NAM2': [b'new!'.hex()]}, 'Two': {'NAM2': [b'kept'.hex()]}})

    def test_load_order_comes_from_the_profile(self):
        with tempfile.TemporaryDirectory() as d:
            data, profile = os.path.join(d, 'data'), os.path.join(d, 'profiles', 'P')
            mod = os.path.join(d, 'mods', 'M')
            os.makedirs(data)
            os.makedirs(mod)
            plugin(data, 'Starfield.esm')
            for folder, name in ((data, 'ShatteredSpace.esm'), (mod, 'mod.esm'), (mod, 'other.esm'), (mod, 'off.esm')):
                plugin(folder, name, [record('GLOB', 0x01000800, sub('EDID', name.encode() + b'\0'))],
                       masters=['Starfield.esm'])
            # the game follows plugins.txt; MO2's loadorder.txt may list the mods otherwise
            text(os.path.join(profile, 'loadorder.txt'), '# MO2', 'Starfield.esm', 'other.esm', 'mod.esm',
                 'off.esm', 'ShatteredSpace.esm')
            text(os.path.join(profile, 'plugins.txt'), '*mod.esm', 'off.esm', '*other.esm', 'ShatteredSpace.esm')
            text(os.path.join(profile, 'modlist.txt'), '+M')
            gd = GameData(data, os.path.join(d, 'cache'), profile=profile)
            self.assertEqual([p.name for p in gd.plugins],
                             ['Starfield.esm', 'ShatteredSpace.esm', 'mod.esm', 'other.esm'])
            self.assertEqual(gd.get('01000800')['edid'], 'ShatteredSpace.esm')
            self.assertEqual(gd.get('02000800')['edid'], 'mod.esm')

    def test_every_official_plugin_loads_before_the_mods(self):
        with tempfile.TemporaryDirectory() as d:
            names = ['Starfield.esm', 'Constellation.esm', 'OldMars.esm', 'ShatteredSpace.esm', 'SFBGS003.esm',
                     'SFBGS004.esm', 'SFBGS006.esm', 'SFBGS007.esm', 'SFBGS008.esm', 'SFBGS00D.esm',
                     'SFBGS047.esm', 'SFBGS050.esm']
            for name in names + ['mod.esm']:
                plugin(d, name)
            text(os.path.join(d, 'plugins.txt'), '*mod.esm', '*SFBGS050.esm', '*SFBGS003.esm')
            gd = GameData(d, os.path.join(d, 'cache'), profile=d)
            self.assertEqual([p.name for p in gd.plugins], names + ['mod.esm'])

    def test_load_order_comes_from_the_save(self):
        with tempfile.TemporaryDirectory() as d:
            data, profile = os.path.join(d, 'data'), os.path.join(d, 'profiles', 'P')
            os.makedirs(data)
            plugin(data, 'Starfield.esm')
            plugin(data, 'ShatteredSpace.esm')
            for name, flags, own in (('a.esm', 0, 0x01000800), ('b.esm', 0, 0x01000800),
                                     ('light.esm', 0x100, 0xfe000800), ('mid.esm', 0x400, 0xfd000800),
                                     ('BlueprintShips-Starfield.esm', 0, 0x01000800)):
                plugin(data, name, [record('GLOB', own, sub('EDID', name.encode() + b'\0'))],
                       masters=['Starfield.esm'], flags=flags)
            text(os.path.join(profile, 'plugins.txt'), '*a.esm', '*light.esm', '*b.esm', '*mid.esm')
            path = os.path.join(profile, 'saves', 's.sfs')
            save_file(path, ['Starfield.esm', 'ShatteredSpace.esm', 'b.esm*', 'a.esm*', 'BlueprintShips-Starfield.esm'],
                      ['light.esm*'], ['mid.esm*'])
            gd = GameData(data, os.path.join(d, 'cache'), save=path)
            self.assertEqual(gd.get('02000800')['edid'], 'b.esm')
            self.assertEqual(gd.get('03000800')['edid'], 'a.esm')
            self.assertEqual(gd.get('FE000800')['edid'], 'light.esm')
            self.assertEqual(gd.get('FD000800')['edid'], 'mid.esm')
            self.assertNotIn('BlueprintShips-Starfield.esm', [p.name for p in gd.plugins])
            text(os.path.join(profile, 'loadorder.txt'), 'Starfield.esm')
            for order in (gd, GameData(data, os.path.join(d, 'cache'), profile=profile)):
                after = f'{sum(not p.flags & 0x500 for p in order.plugins):02X}000800'   # the next full index
                for name in (after, 'blueprintships-starfield.esm:000800'):
                    with self.assertRaisesRegex(KeyError, r'unsupported \(BlueprintShips\)'):
                        order.get(name)

    def test_save_wins_over_the_profile_variable(self):
        with tempfile.TemporaryDirectory() as d:
            data, profiles = os.path.join(d, 'data'), os.path.join(d, 'profiles')
            os.makedirs(data)
            plugin(data, 'Starfield.esm')
            for mod, name, flags, own in (('A', 'a.esm', 0, 0x01000800), ('A', 'mid.esm', 0x400, 0xfd000800),
                                          ('B', 'other.esm', 0, 0x01000800)):
                os.makedirs(os.path.join(d, 'mods', mod), exist_ok=True)
                plugin(os.path.join(d, 'mods', mod), name,
                       [record('GLOB', own, sub('EDID', name.encode() + b'\0'))], ['Starfield.esm'], flags)
            for profile, mod, mods in (('P', '+A', ('*a.esm', '*mid.esm')), ('Q', '+B', ('*other.esm',))):
                text(os.path.join(profiles, profile, 'modlist.txt'), mod)
                text(os.path.join(profiles, profile, 'plugins.txt'), *mods)
            path = os.path.join(profiles, 'P', 'saves', 's.sfs')
            save_file(path, ['Starfield.esm', 'a.esm*'], medium=['mid.esm*'])
            with mock.patch.dict(os.environ, {'GAMEDATA_PROFILE': os.path.join(profiles, 'Q')}):
                gd = GameData(data, os.path.join(d, 'cache'), save=path)
                self.assertEqual([p.name for p in gd.plugins], ['Starfield.esm', 'a.esm', 'mid.esm'])
                self.assertEqual(gd.get('01000800')['edid'], 'a.esm')

            # a save outside any profile: GAMEDATA_PROFILE says where the mods are, and nothing about the order
            loose = os.path.join(d, 'elsewhere', 's.sfs')
            save_file(loose, ['Starfield.esm', 'a.esm*'], medium=['mid.esm*'])
            text(os.path.join(profiles, 'R', 'modlist.txt'), '+A')
            text(os.path.join(profiles, 'R', 'plugins.txt'), '*mid.esm', '*a.esm')
            with mock.patch.dict(os.environ, {'GAMEDATA_PROFILE': os.path.join(profiles, 'R')}):
                gd = GameData(data, os.path.join(d, 'cache'), save=loose)
                self.assertEqual([p.name for p in gd.plugins], ['Starfield.esm', 'a.esm', 'mid.esm'])

    def test_the_fixed_official_plugins_load_first(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ('Starfield.esm', 'OldMars.esm', 'ShatteredSpace.esm'):
                plugin(d, name)
            text(os.path.join(d, 'loadorder.txt'), 'ShatteredSpace.esm', 'Starfield.esm', 'OldMars.esm')
            gd = GameData(d, os.path.join(d, 'cache'), profile=d)
            self.assertEqual([p.name for p in gd.plugins], ['Starfield.esm', 'OldMars.esm', 'ShatteredSpace.esm'])

    def test_fallback_order_refuses_load_order_ids(self):
        with tempfile.TemporaryDirectory() as d:
            plugin(d, 'Starfield.esm', [record('GLOB', 0x800, sub('EDID', b'base\0'))])
            plugin(d, 'ShatteredSpace.esm', [record('GLOB', 0x01000800, sub('EDID', b'dlc\0'))],
                   masters=['Starfield.esm'])
            names = ('PROFILE', 'PLUGINS', 'SAVE', 'ALLOW_FALLBACK_IDS')
            old = {k: os.environ.pop(k) for k in (p + n for p in ('GAMEDATA_', 'LS_') for n in names)
                   if k in os.environ}
            try:
                gd = GameData(d, os.path.join(d, 'cache'))
                self.assertEqual(gd.get('00000800')['edid'], 'base')
                with self.assertRaises(KeyError):
                    gd.get('01000800')
                self.assertIsNone(gd.load_order_id('shatteredspace.esm:000800'))
                gd = GameData(d, os.path.join(d, 'cache'), fallback_ids=True)
                self.assertEqual(gd.get('01000800')['edid'], 'dlc')
            finally:
                os.environ.update(old)

    def test_level_multiplier(self):
        acbs = struct.pack('<IhHHHhH', 0x80, 0, 1000, 1, 100, 0, 0)
        config = schema.decode('NPC_', [('ACBS', acbs)], context())['config']
        self.assertEqual((config.get('level_mult'), config.get('level')), (1.0, None))

    def test_condition_flags_and_form_parameters(self):
        ctda = struct.pack('<B3xfH2xIIIIi', 0x11, 1.0, 72, 0x800, 0, 0, 0, -1)
        out = schema.decode('INFO', [('CTDA', ctda)], context())['conditions'][0]
        self.assertTrue(out['or'])
        self.assertTrue(out.get('swap_subject_target'))
        self.assertEqual((out['param1'], out.get('param1_maybe_form')), (0x800, 'a.esm:000800'))
        self.assertNotIn('param2_maybe_form', out)
        aliased = struct.pack('<B3xfH2xIIIIi', 0x02, 1.0, 72, 5, 0, 0, 0, -1)
        out = schema.decode('INFO', [('CTDA', aliased)], context())['conditions'][0]
        self.assertTrue(out.get('use_aliases'))
        self.assertNotIn('param1_maybe_form', out)

    def test_printed_form_parameters_are_marked_as_guesses(self):
        with tempfile.TemporaryDirectory() as d:
            ctda = struct.pack('<B3xfH2xIIIIi', 0, 1.0, 72, 0x800, 0, 0, 0, -1)
            plugin(d, 'a.esm', [record('GLOB', 0x800, sub('EDID', b'Target\0')),
                                record('INFO', 0x801, sub('CTDA', ctda))])
            gd = GameData(d, os.path.join(d, 'cache'), ['a.esm'])
            out = cli.named(gd, gd.get('a.esm:000801'))['conditions'][0]
            self.assertEqual(out['param1_maybe_form'], 'a.esm:000800 (Target) (guess)')

    def test_localized_plugin_without_a_table_warns(self):
        with tempfile.TemporaryDirectory() as d:
            plugin(d, 'a.esm', flags=0x80)
            with warnings.catch_warnings(record=True) as seen:
                warnings.simplefilter('always')
                GameData(d, os.path.join(d, 'cache'), ['a.esm']).strings.get('a.esm', 'strings', 1)
            self.assertEqual(len(seen), 1)

    def test_placed_reference_editor_id(self):
        with tempfile.TemporaryDirectory() as d:
            plugin(d, 'a.esm', [record('REFR', 0x800, sub('EDID', b'TheDoor\0'))])
            gd = GameData(d, os.path.join(d, 'cache'), ['a.esm'])
            self.assertEqual(getattr(gd.find('thedoor'), 'fid', None), 0x800)

    def test_game_setting_override_is_shown_once(self):
        with tempfile.TemporaryDirectory() as d:
            plugin(d, 'a.esm', [record('GMST', 0x800, sub('EDID', b'iX\0') + sub('DATA', struct.pack('<i', 1)))])
            plugin(d, 'b.esm', [record('GMST', 0x01000801, sub('EDID', b'iX\0') + sub('DATA', struct.pack('<i', 2)))],
                   masters=['a.esm'])
            gd = GameData(d, os.path.join(d, 'cache'), ['a.esm', 'b.esm'])
            self.assertEqual(list(gd.gmst('^ix$')), [('iX', 2, 'b.esm')])
            self.assertEqual([v for _, v, _ in gd.gmst('^ix$', overrides=True)], [1, 2])

    def test_small_and_medium_plugins_number_their_own_records_like_full_ones(self):
        with tempfile.TemporaryDirectory() as d:
            def cell(sig, fid, name):
                return record(sig, fid, sub('EDID', name))

            def group(label, *records):
                body = b''.join(records)
                return b'GRUP' + struct.pack('<IIi8x', 24 + len(body), label, 6) + body

            plugin(d, 'base.esm', [cell('CELL', 0x800, b'Hall\0')])
            for name, flags, key in (('light.esm', 0x100, 'FE000'), ('mid.esm', 0x400, 'FD000')):
                stem = name[:-4].encode()
                # the file's own ids carry the index after its last full master: 01
                plugin(d, name, [cell('CELL', 0x01000800, stem + b'Room\0'),
                                 group(0x01000800, cell('REFR', 0x01000801, stem + b'Chair\0')),
                                 group(0x800, cell('REFR', 0x01000802, stem + b'Lamp\0'))],
                       masters=['base.esm'], flags=flags)
                gd = GameData(d, os.path.join(d, 'cache'), ['base.esm', name])
                for text_ in (f'{name}:000800', f'{key}800', stem.decode() + 'Room'):
                    self.assertEqual(gd.get(text_)['edid'], stem.decode() + 'Room', text_)
                self.assertEqual(gd.edid(f'{name}:000801'), stem.decode() + 'Chair')
                for parent, child in ((f'{name}:000800', 'Chair'), ('base.esm:000800', 'Lamp')):
                    self.assertEqual([r.edid for r in gd.refs('REFR', parent)], [stem.decode() + child])

    def test_a_master_that_changes_class_rebuilds_the_index(self):
        with tempfile.TemporaryDirectory() as d:
            def setting(fid, name):
                return record('GLOB', fid, sub('EDID', name))

            plugin(d, 'fw.esm', [setting(0x800, b'FwK\0')], flags=0x100)
            # while fw.esm is small, dep.esm's full index 1 is its own; once fw.esm is full it still is
            plugin(d, 'dep.esm', [setting(0x01000800, b'DepK\0')], masters=['fw.esm'])
            cache = os.path.join(d, 'cache')
            gd = GameData(d, cache, ['fw.esm', 'dep.esm'])
            self.assertEqual(gd.get('dep.esm:000800')['edid'], 'DepK')
            plugin(d, 'fw.esm', [setting(0x800, b'FwK\0')])           # now full; dep.esm is unchanged
            gd = GameData(d, cache, ['fw.esm', 'dep.esm'])
            self.assertEqual(gd.get('fw.esm:000800')['edid'], 'FwK')
            self.assertEqual(gd.get('dep.esm:000800')['edid'], 'DepK')

    def test_a_record_past_its_groups_end_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            long = b'GLOB' + struct.pack('<III8x', 10 ** 6, 0, 0x800)
            group = b'GRUP' + struct.pack('<IIi8x', 24 + len(long), 0, 0) + long
            for records in ([long], [group, record('GLOB', 0x801, b'')]):    # past the file, and past the group
                plugin(d, 'a.esm', records)
                with self.assertRaises(ValueError):
                    list(Plugin(os.path.join(d, 'a.esm')).walk())

    def test_compressed_record_over_the_limit(self):
        with tempfile.TemporaryDirectory() as d:
            size = (1 << 26) + 1
            body = struct.pack('<I', size) + zlib.compress(bytes(size))
            plugin(d, 'a.esm', [record('GLOB', 0x800, body, 0x40000)])
            p = Plugin(os.path.join(d, 'a.esm'))
            with self.assertRaisesRegex(ValueError, 'more than'):
                p.body(p.start)

    def test_compressed_record_shorter_than_declared(self):
        with tempfile.TemporaryDirectory() as d:
            plugin(d, 'a.esm', [record('GLOB', 0x800, struct.pack('<I', 9) + zlib.compress(bytes(8)), 0x40000)])
            p = Plugin(os.path.join(d, 'a.esm'))
            with self.assertRaisesRegex(ValueError, 'declared'):
                p.body(p.start)

    def test_bad_group_size_ends_the_walk(self):
        with tempfile.TemporaryDirectory() as d:
            def stop(*_):
                raise AssertionError('walk does not end')

            old = signal.signal(signal.SIGALRM, stop)
            try:
                for size in (0, 23, 1000):              # no header, and past the end of the file
                    plugin(d, 'a.esm', [b'GRUP' + struct.pack('<IIi8x', size, 0, 0)])
                    signal.setitimer(signal.ITIMER_REAL, 0.5)
                    with self.assertRaises(ValueError, msg=size):
                        list(Plugin(os.path.join(d, 'a.esm')).walk())
                    signal.setitimer(signal.ITIMER_REAL, 0)
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, old)

    def test_compressed_data_longer_than_declared(self):
        with tempfile.TemporaryDirectory() as d:
            packed = zlib.compress(bytes(1 << 20))
            plugin(d, 'a.esm', [record('GLOB', 0x800, struct.pack('<I', 8) + packed, 0x40000)])
            p = Plugin(os.path.join(d, 'a.esm'))
            with self.assertRaises(ValueError):
                p.body(p.start)

            path, name = os.path.join(d, 'a.ba2'), b'x.bin'
            head = struct.pack('<4sI4sIQ', b'BTDX', 1, b'GNRL', 1, 24 + 36 + len(packed))
            entry = struct.pack('<I4sIIQIII', 0, b'bin', 0, 0, 24 + 36, len(packed), 8, 0)
            with open(path, 'wb') as f:
                f.write(head + entry + packed + struct.pack('<H', len(name)) + name)
            with self.assertRaises(ValueError):
                ba2.Archive(path).read('x.bin')

            path = os.path.join(d, 's.sfs')
            save_file(path, ['a.esm'], chunk=16)
            with self.assertRaises(ValueError):
                save.read_plugins(path)

    def test_where_takes_what_is_printed_and_names_unknown_fields(self):
        with tempfile.TemporaryDirectory() as d:
            ctda = struct.pack('<B3xfH2xIIIIi', 0x01, 1.0, 72, 0, 0, 0, 0, -1)         # or
            plugin(d, 'a.esm', [record('RACE', 0x800, sub('EDID', b'HumanRace\0')),
                                record('NPC_', 0x801, sub('EDID', b'Bob\0') + sub('RNAM', struct.pack('<I', 0x800))),
                                record('INFO', 0x802, sub('CTDA', ctda))])

            def found(kind, *where, limit=50):
                out, err = io.StringIO(), io.StringIO()
                argv = ['gamedata', 'records', kind, '--cache', os.path.join(d, 'cache'), '--limit', str(limit)]
                argv += [x for w in where for x in ('--where', w)]
                env_ = {'GAMEDATA_DATA': d, 'GAMEDATA_PLUGINS': 'a.esm'}
                with mock.patch.object(sys, 'argv', argv), mock.patch.dict(os.environ, env_), \
                        redirect_stdout(out), redirect_stderr(err):
                    cli.main()
                return len(out.getvalue().splitlines()), err.getvalue()

            for where in ('conditions.or=true', 'conditions.or=1', 'conditions.or!=false'):
                self.assertEqual(found('INFO', where)[0], 1, where)
            self.assertEqual(found('INFO', 'conditions.or=false')[0], 0)
            for where in ('race~HumanRace', 'race=HumanRace', 'race=a.esm:000800 (HumanRace)', 'race~000800$'):
                self.assertEqual(found('NPC_', where)[0], 1, where)
            self.assertEqual(found('NPC_', 'race!=HumanRace')[0], 0)
            self.assertNotIn('warning', found('NPC_', 'race~Robot')[1])
            self.assertIn('warning: no NPC_ record has a field rase', found('NPC_', 'rase~HumanRace')[1])
            self.assertIn('warning: no NPCS record', found('NPCS')[1])
            # the only NPC_ with a race comes after the scan stops
            plugin(d, 'a.esm', [record('NPC_', 0x801, sub('EDID', b'Ann\0')),
                                record('NPC_', 0x802, sub('EDID', b'Cal\0')),
                                record('NPC_', 0x803, sub('EDID', b'Bob\0') + sub('RNAM', struct.pack('<I', 0x800)))])
            said = found('NPC_', 'race!=Robot', limit=1)[1]
            self.assertIn('stopped at --limit 1', said)
            self.assertNotIn('warning', said)

    def test_the_last_plugins_copy_wins_among_the_records_of_a_type(self):
        with tempfile.TemporaryDirectory() as d:
            def setting(fid, name, value):
                return record('GMST', fid, sub('EDID', name) + sub('DATA', struct.pack('<i', value)))

            plugin(d, 'base.esm', [setting(0x800, b'iX\0', 1)])
            plugin(d, 'one.esm', [setting(0x800, b'iX\0', 2)], masters=['base.esm'])
            plugin(d, 'two.esm', [setting(0x800, b'iX\0', 3)], masters=['base.esm'])
            gd = GameData(d, os.path.join(d, 'cache'), ['base.esm', 'one.esm', 'two.esm'])
            self.assertEqual([(r.plugin.name, gd.decode(r)['value']) for r in gd.refs('GMST')], [('two.esm', 3)])
            self.assertEqual(list(gd.gmst('^ix$')), [('iX', 3, 'two.esm')])

    def test_a_string_id_is_read_from_its_own_plugins_table(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'Strings'))
            for name, said in (('Starfield', b'theirs'), ('mod', b'ours')):     # the same id in both
                with open(os.path.join(d, 'Strings', f'{name}_en.strings'), 'wb') as f:
                    f.write(struct.pack('<4I', 1, len(said) + 1, 5, 0) + said + b'\0')

            def place(fid):
                return record('LCTN', fid, sub('FULL', struct.pack('<I', 5)))

            plugin(d, 'Starfield.esm', [place(0x800)], flags=0x80)
            plugin(d, 'mod.esm', [place(0x01000801)], masters=['Starfield.esm'], flags=0x80)
            gd = GameData(d, os.path.join(d, 'cache'), ['Starfield.esm', 'mod.esm'])
            self.assertEqual(gd.get('starfield.esm:000800')['name'], 'theirs')
            self.assertEqual(gd.get('mod.esm:000801')['name'], 'ours')

    def test_the_command_line_says_why_a_form_or_plugin_is_missing(self):
        with tempfile.TemporaryDirectory() as d:
            def run(*argv, **env_):
                clean = {k: v for k, v in os.environ.items() if not k.startswith(('GAMEDATA_', 'LS_'))}
                with mock.patch.object(sys, 'argv', ['gamedata', *argv, '--cache', os.path.join(d, 'cache')]), \
                        mock.patch.dict(os.environ, {**clean, 'GAMEDATA_DATA': d, **env_}, clear=True):
                    with self.assertRaises(SystemExit) as stop:
                        cli.main()
                return str(stop.exception)

            plugin(d, 'Starfield.esm')
            for argv in (('get', 'mod.esm:000800'), ('records', 'REFR', '--parent', 'mod.esm:000800')):
                self.assertIn('only the official plugins were read', run(*argv), argv)
                self.assertNotIn('official', run(*argv, GAMEDATA_PLUGINS='Starfield.esm'), argv)
            plugin(d, 'mod.esm', masters=['gone.esm'])
            said = run('get', 'mod.esm:000800', GAMEDATA_PLUGINS='Starfield.esm,mod.esm')
            self.assertEqual(said, 'mod.esm: master gone.esm not found beside it, in the Data folder or an enabled mod')

    def test_skill_frontmatter(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, '..', '..', '..', '..', 'SKILL.md')) as f:
            head = f.read().split('---\n')[1]
        try:
            import yaml
        except ImportError:         # a plain YAML scalar may not hold ': '
            for value in re.findall(r'^\w+: (.*)$', head, re.M):
                self.assertTrue(value[:1] in '"\'' or ': ' not in value, value[:60])
        else:
            self.assertEqual(yaml.safe_load(head)['name'], 'game-data')


@unittest.skipUnless(DATA, 'GAMEDATA_DATA not set')
class GameFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gd = GameData()

    def found(self, value, key):
        """`value`, the result of looking `key` up; skips the test when this game data has no such thing."""
        if value is None:
            self.skipTest(f'{key} not found in this game data')
        return value

    def get(self, key):
        return self.found(self.gd.get(key), key)

    def test_profile_order_matches_the_save(self):
        profiles = os.path.join(DATA, '..', '..', 'profiles')     # a Mod Organizer 2 instance around the game
        names = os.listdir(profiles) if os.path.isdir(profiles) else []
        compared = 0
        for name in names:
            saves = glob.glob(os.path.join(glob.escape(os.path.join(profiles, name)), 'saves', '*.sfs'))
            if not saves:
                continue
            compared += 1
            by_profile = GameData(profile=os.path.join(profiles, name))
            # the save's own profile: GAMEDATA_PROFILE must not stand in for it
            by_save = GameData(profile=os.path.join(profiles, name), save=max(saves, key=os.path.getmtime))
            for official in by_save.plugins:
                if official.name in OFFICIAL:
                    key = official.name.lower() + ':000800'
                    self.assertEqual(by_profile.load_order_id(key), by_save.load_order_id(key), (name, key))
            self.assertEqual(by_save.gid('01000800'), by_profile.gid('01000800'), name)
        if not compared:
            self.skipTest('no profile with a save')

    def test_game_setting(self):
        values = {e: v for e, v, _ in self.gd.gmst('^uPlanetContent(Min|Max)RequestsPerBlock$')}
        low, high = (self.found(values.get(k), k)
                     for k in (f'uPlanetContent{x}RequestsPerBlock' for x in ('Min', 'Max')))
        self.assertTrue(isinstance(low, int) and isinstance(high, int) and 0 < low <= high)

    def test_combat_style(self):
        r = self.get('DefaultCombatStyle')
        self.assertEqual((r['type'], r['formid']), ('CSTY', 'starfield.esm:00334d'))
        self.assertEqual(len(r['general']), 15)
        self.assertEqual(len(r['ranged']), 6)
        self.assertNotIn('_rest', r['close_range'])
        self.assertTrue(0 <= r['general']['offensive_mult'] <= 1)
        self.assertEqual(self.get('0000334D')['edid'], 'DefaultCombatStyle')

    def test_dialogue_text(self):
        info = self.get('starfield.esm:1ba057')
        self.assertEqual(info['type'], 'INFO')
        lines = self.gd.responses(info)
        self.assertTrue(lines and all(x and '<string ' not in x for x in lines))
        topic = self.get(info['parent'])
        self.assertEqual((topic['subtype_code'], self.gd.edid(topic['quest'])), ('NOTA', 'DialogueGenericSpacers'))
        self.assertIn(info['formid'], [r.gid for r in self.gd.refs('INFO', parent=info['parent'])])

    def test_shattered_space_text(self):
        info = self.found(next((r for r in self.gd.records('INFO') if r['plugin'] == 'ShatteredSpace.esm'
                                and any(x.get('text') for x in r.get('responses', []))), None),
                          'a ShatteredSpace.esm line')
        for line in self.gd.responses(info):
            self.assertNotIn('<string ', line)

    def test_partial_overrides_of_the_game(self):
        r = self.get('CityNeonLocation')
        self.assertTrue(r.get('partial_merged'))
        for key in ('name', 'keywords', 'parent_location'):
            self.assertIn(key, r)
        theirs = self.found(next((c for c in self.gd.copies(r['formid']) if c.plugin.name == 'SFBGS003.esm'), None),
                            'CityNeonLocation in SFBGS003.esm')
        entries = lambda x: {x[i:i + 20] for i in range(0, len(x), 20)}         # ACSR entries are 20 bytes
        merged = entries(b''.join(bytes.fromhex(x) for x in r['_other']['ACSR']))
        self.assertLessEqual(entries(dict(theirs.subrecords())['ACSR']), merged)
        cell = self.found(next((c for c in self.gd.records('CELL') if c['edid'] == 'CityNeonCore'), None),
                          'CityNeonCore')
        for key in ('flags', 'lighting_template'):
            self.assertIn(key, cell)

    def test_partial_world_keeps_its_own_fields(self):
        r = self.get('DR010World')
        self.assertTrue(r.get('partial_merged'))
        full = next(self.gd.copies(r['formid']))
        for sig in ('NAM2', 'NAM3', 'NAM4'):
            own = [d.hex() for s, d in full.subrecords() if s == sig][-1]      # the one outside any component
            self.assertEqual(r['_other'][sig], [own])

    def test_level_multiplier_of_an_actor(self):
        config = self.get('Crew_Elite_Lin')['config']
        self.assertIn('level_mult', config)
        self.assertNotIn('level', config)

    def test_archive_lists_a_mesh(self):
        arc = ba2.Archives(ba2.archive_paths(DATA, 'Starfield - Meshes*'))
        name = 'meshes/setdressing/pipekit/industrial/supports/pipeindspt_end01c.nif'
        self.found(name if name in arc else None, name)
        self.assertTrue(arc.read(name).startswith(b'Gamebryo File Format'))


if __name__ == '__main__':
    unittest.main()
