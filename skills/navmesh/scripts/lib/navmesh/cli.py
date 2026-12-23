"""python3 <skill>/scripts/navmesh [options] <command>

cells [PATTERN]        places that have navmesh
tris PLACE             meshes with vertices, triangles and neighbors (JSON)
doors PLACE            navmesh door links; Starfield: inferred doorways too
islands PLACE          connected walkable parts
path PLACE A B         can one walk from A to B, and how far. A, B: x,y,z or navmesh/triangle
svg PLACE              top-down picture
selfcheck [PLUGIN..]   strict parse of every navmesh, link checks

PLACE: editor id or plugin:local of an interior cell or a worldspace; worldspace@x,y is one grid cell.
"""
import argparse
import json
import math
import os
import re
import sys

from . import inferred, selfcheck, svg
from .graph import Graph
from .nvnm import NavmeshError
from .world import World, outside_skill


NEGATIVE_POINT = re.compile(r'-(\.?\d|inf|nan)[^,]*,', re.I)


def emit(a, text):
    if a.out:
        with open(outside_skill(a.out), 'w', encoding='utf-8') as f:
            f.write(text + '\n')
        print(a.out)
    else:
        print(text)


def load(a, w):
    place = w.place(a.place)
    meshes = w.meshes(place)
    if not meshes:
        raise SystemExit(f'{place}: no navmesh')
    return place, meshes


def door_links(w, meshes):
    """The navmesh's own door rows with what the door ref says."""
    rows = [(m, t, ref) for m in meshes for t, ref in m.doors]
    refs = w.refs(ids={ref for _, _, ref in rows if ref}) if rows else {}
    bases = w.bases(r['base'] for r in refs.values() if r['base']) if refs else {}
    out = []
    for m, t, ref in rows:
        r = refs.get(ref, {})
        out.append({'navmesh': m.gid, 'triangle': t, 'door': ref,
                    'base': bases.get(r.get('base'), (None, None))[1], 'position': r.get('pos'),
                    'leads_to': r.get('teleport')})
    return out


def cmd_cells(a, w):
    try:
        pattern = re.compile(a.pattern, re.I) if a.pattern else None
    except re.error as e:
        raise SystemExit(f'navmesh: bad pattern {a.pattern!r}: {e}')
    names = w.names()
    rows = []
    for k, ids in w.mesh_places().items():
        kind, key, gx, gy = k
        edid = names.get(k) or (w.worlds.get(key, [''])[0] if kind == 'grid' else '')
        name = f'{key}@{gx},{gy}' if kind == 'grid' else key
        if not pattern or pattern.search(edid) or pattern.search(name):
            rows.append((edid, name, kind, len(ids)))
    emit(a, '\n'.join(f'{edid or "-"}\t{name}\t{kind}\t{n}' for edid, name, kind, n in sorted(rows)))


def cmd_tris(a, w):
    place, meshes = load(a, w)
    emit(a, json.dumps({'game': w.game, 'place': str(place), 'meshes': [
        {'navmesh': m.gid, 'vertices': [[round(x, 4) for x in v] for v in m.verts], 'triangles': m.tris,
         'edges': m.edges, 'flags': m.flags, 'links': m.links, 'doors': m.doors} for m in meshes]},
        separators=(',', ':')))


def cmd_doors(a, w):
    place, meshes = load(a, w)
    out = {'place': str(place), 'navmesh_door_links': door_links(w, meshes)}
    if w.game == 'starfield':
        out['inferred_doorways'] = inferred.doorways(w, place, Graph(meshes))
    emit(a, json.dumps(out, indent=1))


def cmd_islands(a, w):
    place, meshes = load(a, w)
    graph = Graph(meshes, a.drops)
    parts = graph.islands()
    out = [f'{place}: {len(meshes)} navmeshes, {len(graph.next)} triangles, {len(parts)} islands']
    for i, part in enumerate(parts[:a.limit]):
        c = [graph.center(n) for n in part]
        lo = ','.join(f'{min(p[k] for p in c):.1f}' for k in range(3))
        hi = ','.join(f'{max(p[k] for p in c):.1f}' for k in range(3))
        area = sum(graph.area(n) for n in part)
        out.append(f'{i}\ttriangles {len(part)}\tarea {area:.1f}\tfrom {lo}\tto {hi}\te.g. {part[0][0]}/{part[0][1]}')
    emit(a, '\n'.join(out))


def node_of(graph, text, name, limit):
    """(triangle, where the point lies from it, or None) from 'navmesh/triangle' or 'x,y,z'."""
    text = text.strip()
    if '/' in text:
        mesh, _, tri = text.rpartition('/')
        node = (mesh.lower(), int(tri))
        if node not in graph.next:
            raise SystemExit(f'{text}: no such triangle in this place')
        return node, None
    point = tuple(float(v) for v in text.split(','))
    if len(point) != 3:
        raise SystemExit(f'{text}: want x,y,z or navmesh/triangle')
    if not all(map(math.isfinite, point)):
        raise SystemExit(f'{text}: coordinates must be finite numbers')
    node, across, up, away = graph.nearest(point, limit)
    lies = f'lies {across:.2f} beside and {abs(up):.2f} {"below" if up < 0 else "above"} triangle {node[0]}/{node[1]}'
    if away > limit:
        raise SystemExit(f'{name} {text}: not on this navmesh; it {lies}, the nearest one, {away:.2f} away, past '
                         f'the limit of {limit:g}')
    return node, f'{name} {text} {lies} (used instead)'


def cmd_path(a, w):
    place, meshes = load(a, w)
    graph = Graph(meshes, a.drops)
    start, start_note = node_of(graph, a.start, 'start', w.rules.SNAP_LIMIT)
    goal, goal_note = node_of(graph, a.goal, 'goal', w.rules.SNAP_LIMIT)
    notes = [n for n in (start_note, goal_note) if n]
    found = graph.path(start, goal)
    if not found:
        answer = 'no: not connected on this navmesh' + (' (one grid cell only)' if place.kind == 'grid' else '')
        if graph.ignored:
            what = 'link or portal was' if graph.ignored == 1 else 'links or portals were'
            answer += f'; {graph.ignored} one-way {what} ignored in this place (a step needs both sides)'
    else:
        length, way = found
        answer = f'yes: about {length:.1f} units of game length over {len(way)} triangles'
    emit(a, '\n'.join([answer, *notes]))


def cmd_svg(a, w):
    place, meshes = load(a, w)
    links = [d['position'] for d in door_links(w, meshes) if d['position']]
    guessed = []
    if w.game == 'starfield' and not a.no_inferred:
        guessed = [d['position'] for d in inferred.doorways(w, place, Graph(meshes))]
    title = f'{place}: {sum(len(m.tris) for m in meshes)} triangles, inferred doorways {len(guessed)}'
    emit(a, svg.render(meshes, w.rules, title, links, guessed))


def cmd_selfcheck(a, w):
    st = selfcheck.run(w, a.plugin)
    emit(a, json.dumps(st, indent=1))
    if st['failed']:
        raise SystemExit(1)


def plugin_list(text):
    """The --plugins value: names or paths, comma-separated, or @file with one per line."""
    if not text:
        return None
    if text.startswith('@'):
        with open(text[1:], encoding='utf-8') as f:
            return [x.strip() for x in f if x.strip() and not x.startswith('#')]
    return text.split(',')


def main(argv=None):
    ap = argparse.ArgumentParser(prog='navmesh', description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--data', default=os.environ.get('NAVMESH_DATA'), help="the game's Data folder (NAVMESH_DATA)")
    ap.add_argument('--game', choices=('skyrim', 'starfield'), help='default: told by the master in --data')
    ap.add_argument('--plugins', help='load order: names or paths, comma-separated, or @file with one per line; '
                                      'default: the installed official plugins')
    ap.add_argument('--mod-dir', action='append', default=[], help='a folder with plugins, searched before Data')
    ap.add_argument('--cache', help='index cache (NAVMESH_CACHE; default ~/.cache/navmesh)')
    ap.add_argument('--out', help='write the result to this file')
    sub = ap.add_subparsers(dest='command', required=True)
    for name, fn in (('cells', cmd_cells), ('tris', cmd_tris), ('doors', cmd_doors), ('islands', cmd_islands),
                     ('path', cmd_path), ('svg', cmd_svg), ('selfcheck', cmd_selfcheck)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        if name == 'cells':
            s.add_argument('pattern', nargs='?')
        elif name == 'selfcheck':
            s.add_argument('plugin', nargs='*')
        else:
            s.add_argument('place')
        if name == 'path':
            s.add_argument('start')
            s.add_argument('goal')
        if name in ('path', 'islands'):
            s.add_argument('--drops', action='store_true', help='Skyrim: also step down drop links')
        if name == 'islands':
            s.add_argument('--limit', type=int, default=20)
        if name == 'svg':
            s.add_argument('--no-inferred', action='store_true')
    # argparse takes a point that starts with a minus for an option; a leading space keeps it a value
    argv = sys.argv[1:] if argv is None else argv
    a = ap.parse_args([f' {x}' if NEGATIVE_POINT.match(x) else x for x in argv])
    try:
        w = World(a.data, a.game, plugin_list(a.plugins), a.mod_dir, a.cache)
        a.fn(a, w)
    except (ValueError, OSError) as e:
        raise SystemExit(f'navmesh: {e}')
