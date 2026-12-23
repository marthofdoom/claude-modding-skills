"""python3 -I <skill>/scripts/gamedata <command>   (GAMEDATA_DATA names the Data folder)

records TYPE [--where field~regex] [--parent FORM] [--full]   get FORMID|EDID [--raw]   gmst PATTERN [--all]
strings ID [--plugin P]                       ba2 ls|x PATTERN [--archive GLOB] [--out DIR]
All but ba2 take --save FILE or --profile DIR (the load order), --fallback-ids and --cache DIR (the index).
"""
import argparse
import json
import os
import re
import sys

from . import ba2
from .db import GameData, LoadOrderError, data_dir
from .strings import TABLES


def _values(rec, path):
    """The values at a dotted path, lists flattened."""
    found = [rec]
    for key in path.split('.'):
        found = [x[key] for x in found if isinstance(x, dict) and key in x]
        found = [y for x in found for y in (x if isinstance(x, list) else [x])]
    return found


def condition(text, shown=str):
    """A --where test: field~regex, field=value, field!=value, field<number, field>number.
    true and false match flags. `shown`: how a value is printed, so that a form id also matches by what is beside it."""
    m = re.fullmatch(r'([\w.]+)(!=|=|~|<|>)(.*)', text)
    if not m:
        raise SystemExit(f'--where {text}: want field~regex, field=value, field!=value, field<n or field>n')
    path, op, want = m.groups()

    def texts(v):
        """The value as stored and, for a form id with an editor id, as printed and that editor id."""
        label = str(shown(v)) if isinstance(v, str) else str(v)
        if label.startswith(f'{v} (') and label.endswith(')'):
            return str(v), label, label[len(v) + 2:-1]
        return str(v),

    def one(v):
        if op == '~':
            return any(re.search(want, x, re.I) for x in texts(v))
        if op in ('<', '>'):
            return isinstance(v, (int, float)) and (v < float(want) if op == '<' else v > float(want))
        if isinstance(v, bool) and want.lower() in ('true', 'false'):
            return v == (want.lower() == 'true')
        if isinstance(v, (int, float)):
            try:
                return v == float(want)
            except ValueError:
                return False
        return any(x.lower() == want.lower() for x in texts(v))

    def test(rec):
        values = _values(rec, path)
        return not any(one(v) for v in values) if op == '!=' else any(one(v) for v in values)

    return path, test


def named(gd, value):
    """Form ids with their editor ids beside them, for reading."""
    if isinstance(value, dict):
        undecoded = ('formid', '_other', '_repeated', '_components')
        out = {k: v if k in undecoded else named(gd, v) for k, v in value.items()}
        for k in out:
            if k.endswith('_maybe_form'):
                out[k] += ' (guess)'
        return out
    if isinstance(value, list):
        return [named(gd, v) for v in value]
    if isinstance(value, str) and re.fullmatch(r'[^:/\\]+\.es[mpl]:[0-9a-f]{6}', value):
        edid = gd.edid(value)
        return f'{value} ({edid})' if edid else value
    return value


def brief(value):
    """Undecoded subrecords as their signatures only."""
    if isinstance(value, dict):
        if '_components' in value:
            value = {**value, '_components': {k: ' '.join(v) for k, v in value['_components'].items()}}
        return {k: ' '.join(v) if k == '_other' else v if k == '_components' else brief(v) for k, v in value.items()}
    if isinstance(value, list):
        return [brief(v) for v in value]
    return value


def show(gd, rec, raw=False):
    if not raw:
        rec = brief(rec)
    order = gd.load_order_id(rec['formid'])
    if order is not None:
        rec = {'formid': rec['formid'], 'load_order': f'{order:08X}', **{k: v for k, v in rec.items()
                                                                          if k != 'formid'}}
    print(json.dumps(named(gd, rec), indent=1, ensure_ascii=False))


def _game(a):
    return GameData(cache=a.cache, profile=a.profile, save=a.save,
                    fallback_ids=a.fallback_ids or None)


def _no_form(gd, name):
    """What to say when `name` is not there."""
    mods = ' (only the official plugins were read: for mods give --profile or --save)' if gd.fallback else ''
    return f'no form {name}{mods}'


def cmd_records(a):
    gd = _game(a)
    tests = [condition(w, lambda v: named(gd, v)) for w in a.where]
    n = seen = 0
    cut = False
    unknown = {p for p, _ in tests}
    parent = None
    if a.parent:
        r = gd.find(a.parent)
        if r is None:
            raise SystemExit(_no_form(gd, a.parent))
        parent = r.gid
    for r in gd.refs(a.type.upper(), parent):
        rec = None
        if a.full or any(p.split('.')[0] not in ('edid', 'formid') for p, _ in tests):
            rec = gd.decode(r)
        head = rec or {'formid': r.gid, 'edid': r.edid}
        seen += 1
        unknown = {p for p in unknown if not _values(head, p)}
        if not all(t(head) for _, t in tests):
            continue
        if n == a.limit:
            print(f'... stopped at --limit {a.limit}', file=sys.stderr)
            cut = True
            break
        n += 1
        if a.full:
            show(gd, rec, a.raw)
        else:
            name = (rec or gd.decode(r)).get('name', '')
            print(f"{r.gid}  {head['edid']}  {name if isinstance(name, str) else ''}".rstrip())
    if not seen:
        where = f' inside {a.parent}' if a.parent else ''
        print(f'warning: no {a.type.upper()} record{where} (is the type right?)', file=sys.stderr)
    for p in sorted(unknown if seen and not cut else ()):
        print(f'warning: no {a.type.upper()} record has a field {p} (--full shows the fields)', file=sys.stderr)
    print(f'{n} records', file=sys.stderr)


def cmd_get(a):
    gd = _game(a)
    rec = gd.get(a.name)
    if rec is None:
        raise SystemExit(_no_form(gd, a.name))
    show(gd, rec, a.raw)
    if rec['type'] == 'INFO':
        for text in gd.responses(rec):
            print('response:', text)


def cmd_gmst(a):
    for edid, value, plugin in _game(a).gmst(a.pattern, a.all):
        print(f'{edid} = {value!r}  [{plugin}]')


def cmd_strings(a):
    gd = _game(a)
    i = int(a.id, 0)
    found = False
    for kind in TABLES:
        s = gd.strings.get(a.plugin, kind, i)
        if s is not None:
            print(f'{kind}: {s}')
            found = True
    if not found:
        raise SystemExit(f'no string {i:#x} in {a.plugin}')


def _inside_repo(path):
    """Whether `path` lies in a git work tree."""
    d = os.path.abspath(path)
    while True:
        if os.path.exists(os.path.join(d, '.git')):
            return True
        if d == os.path.dirname(d):
            return False
        d = os.path.dirname(d)


def cmd_ba2(a):
    want = re.compile(a.pattern, re.I)
    data = data_dir()
    paths = ba2.archive_paths(data, a.archive)
    if not paths:
        raise SystemExit(f'no archive matches {a.archive}')
    hits = {}
    for p in paths:                 # one archive's names in memory at a time; the last one wins
        for name in ba2.Archive(p).entries:
            if want.search(name):
                hits[name] = p
    if a.action == 'ls':
        for name in sorted(hits)[:a.limit or None]:
            print(f'{name}  [{os.path.basename(hits[name])}]')
        print(f'{len(hits)} entries' + (f', first {a.limit} shown' if 0 < a.limit < len(hits) else ''),
              file=sys.stderr)
        return
    if not a.out:
        raise SystemExit('ba2 x needs --out DIR')
    if _inside_repo(a.out):
        raise SystemExit(f'{a.out} is in a git work tree: extract into a folder outside every repository')
    if a.limit and len(hits) > a.limit:
        raise SystemExit(f'{len(hits)} entries match: narrow the pattern or raise --limit (0: all)')
    by_archive = {}
    for name, p in hits.items():
        by_archive.setdefault(p, []).append(name)
    for p, names in by_archive.items():
        arc = ba2.Archive(p)
        for name in names:
            print(ba2.extract(arc, name, a.out))


def main():
    ap = argparse.ArgumentParser(prog='gamedata', description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest='command', required=True)
    order = argparse.ArgumentParser(add_help=False)
    order.add_argument('--profile', help='folder with loadorder.txt/plugins.txt, e.g. an MO2 profile (GAMEDATA_PROFILE)')
    order.add_argument('--save', help="a .sfs save: exactly the load order that game had (GAMEDATA_SAVE)")
    order.add_argument('--cache', help='index cache folder (GAMEDATA_CACHE; default ~/.cache/gamedata)')
    order.add_argument('--fallback-ids', action='store_true',
                       help='accept load order form ids outside 00xxxxxx without a profile or save')
    p = sub.add_parser('records', parents=[order], help='winning records of one type')
    p.add_argument('type')
    p.add_argument('--where', action='append', default=[])
    p.add_argument('--parent', help='only those inside this cell, world, topic or quest')
    p.add_argument('--full', action='store_true', help='print the decoded records')
    p.add_argument('--limit', type=int, default=50)
    p.add_argument('--raw', action='store_true', help='with --full: undecoded subrecords as hex')
    p.set_defaults(run=cmd_records)
    p = sub.add_parser('get', parents=[order], help='one record by editor id, plugin:local or load order form id')
    p.add_argument('name')
    p.add_argument('--raw', action='store_true', help='undecoded subrecords as hex')
    p.set_defaults(run=cmd_get)
    p = sub.add_parser('gmst', parents=[order], help='game settings that plugins set')
    p.add_argument('pattern')
    p.add_argument('--all', action='store_true', help="every plugin's value, not only the winner")
    p.set_defaults(run=cmd_gmst)
    p = sub.add_parser('strings', parents=[order], help='a localized string by id')
    p.add_argument('id')
    p.add_argument('--plugin', default='Starfield.esm')
    p.set_defaults(run=cmd_strings)
    p = sub.add_parser('ba2', help='list or extract archive entries')
    p.add_argument('action', choices=('ls', 'x'))
    p.add_argument('pattern', help='regex on the entry path')
    p.add_argument('--archive', default='*', help="archive file name glob, e.g. 'Starfield - Meshes*'")
    p.add_argument('--out')
    p.add_argument('--limit', type=int, default=200)
    p.set_defaults(run=cmd_ba2)
    a = ap.parse_args()
    try:
        a.run(a)
    except (LoadOrderError, FileNotFoundError) as e:      # also a missing master, plugin or profile
        raise SystemExit(str(e))
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
