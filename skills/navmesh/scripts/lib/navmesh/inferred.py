"""Starfield's navmesh marks almost no doorways, so they are inferred from the placed refs. Everything here is a
guess from names and positions and is marked `inferred`.

- a kit opening: a placed wall plug piece (..Wall.._PlugA..D); the doorway lies 2 m from the piece's origin along
  its own -x axis;
- a load door: a placed DOOR with a teleport destination;
- a wall door: a placed DOOR whose editor id names a wall or lift door (lockers and fridges are DOORs too and are
  left out).

Doorways closer than 1 m are one. Threshold triangles are those whose center is within 1.1 m horizontally and
1.3 m in height of the doorway. Pieces inside pack-ins are not seen, and enable parents are not followed.
"""
import math
import re

PLUG = re.compile(r'(Rm|Hall|Seg)\w*Wall\w*_Plug[A-D]')
WALL_DOOR = re.compile(r'Wall\w*_(Door|SecurityDoor)|^ElvGen|LoadElevator|Airlock')
MERGE, REACH, HEIGHT = 1.0, 1.1, 1.3
MARGIN = 2.0                    # refs farther than this outside the meshes' box belong to another place


def classify(sig, edid, ref):
    """(kind, position) of the doorway a placed ref makes, or None."""
    x, y, z = ref['pos']
    if PLUG.search(edid) and 'NoTraversal' not in edid:
        a = ref['rot'][2]
        return 'opening', (x - 2 * math.cos(a), y + 2 * math.sin(a), z)
    if sig == 'DOOR' and ref['teleport']:
        return 'load door', (x, y, z)
    if sig == 'DOOR' and WALL_DOOR.search(edid):
        return 'door', (x, y, z)


def merge(found):
    """One entry for doorways closer than MERGE; a load door wins over a door, a door over an opening."""
    rank = {'load door': 0, 'door': 1, 'opening': 2}
    out = []
    for kind, pos, gid in sorted(found, key=lambda f: (rank[f[0]], f[2])):
        near = next((d for d in out if math.dist(d['position'], pos) <= MERGE), None)
        if near:
            near['refs'].append(gid)
        else:
            out.append({'inferred': True, 'kind': kind, 'position': pos, 'refs': [gid]})
    return out


def thresholds(doorways, graph):
    centers = [(f'{g}/{t}', graph.center((g, t))) for g, t in graph.next]
    for d in doorways:
        x, y, z = d['position']
        d['triangles'] = [name for name, c in centers
                          if math.hypot(c[0] - x, c[1] - y) <= REACH and abs(c[2] - z) < HEIGHT]
    return doorways


def doorways(world, place, graph):
    """[{inferred, kind, position, refs, triangles}] of a place."""
    verts = [v for m in graph.meshes.values() for v in m.verts]
    if not verts:
        return []
    low = [min(v[a] for v in verts) - MARGIN for a in range(3)]
    high = [max(v[a] for v in verts) + MARGIN for a in range(3)]
    refs = {g: r for g, r in world.refs(cells=world.cells_of(place)).items()
            if r['pos'] and not r['disabled'] and all(low[a] <= r['pos'][a] <= high[a] for a in range(3))}
    bases = world.bases(r['base'] for r in refs.values() if r['base'])
    found = []
    for gid, r in refs.items():
        hit = classify(*bases.get(r['base'], ('', '')), r)
        if hit:
            found.append((*hit, gid))
    return thresholds(merge(found), graph)
