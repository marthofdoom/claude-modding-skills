"""Every NAVM record of the named plugins through the strict parser, then the links between the winning meshes."""
import collections

from . import nvnm
from .esm import DELETED, PluginError

COUNTS = ('records', 'passed', 'failed', 'deleted', 'without_nvnm', 'triangles', 'vertices', 'door_links',
          'internal_edges', 'one_way_neighbors', 'neighbors_not_on_the_same_edge', 'unknown_link_kind', 'links',
          'portals_with_a_way_back', 'portals_without_a_way_back', 'link_target_not_loaded',
          'link_target_triangle_stale', 'stale_waypoints')


def check_mesh(m, rules, st):
    st['passed'] += 1
    st['triangles'] += len(m.tris)
    st['vertices'] += len(m.verts)
    st['door_links'] += len(m.doors)
    st['internal_edges'] += sum(e[k] >= 0 and not f & (1 << k) for e, f in zip(m.edges, m.flags) for k in range(3))
    st['stale_waypoints'] += m.stale_waypoints
    one_way, moved = nvnm.neighbor_faults(m, rules.EPS)
    st['one_way_neighbors'] += one_way
    st['neighbors_not_on_the_same_edge'] += moved
    st['unknown_link_kind'] += sum(link[0] not in rules.LINK_KINDS for link in m.links)


def check_links(portals, size, st):
    """`portals`: {(mesh, triangle, edge): link}; `size`: mesh -> triangle count, of the winning meshes."""
    by_triangle = collections.defaultdict(list)
    for (g, t, k), link in portals.items():
        by_triangle[g, t].append((k, link))
    for (gid, tri, edge), (kind, mesh, far_tri, far_edge) in portals.items():
        st['links'] += 1
        if mesh not in size:
            st['link_target_not_loaded'] += 1
        elif far_tri >= size[mesh]:
            st['link_target_triangle_stale'] += 1
        elif kind == 0:
            back = any(k2 == 0 and g2 == gid and t2 == tri and (far_edge is None or (x == far_edge and e2 == edge))
                       for x, (k2, g2, t2, e2) in by_triangle[mesh, far_tri])
            st['portals_with_a_way_back' if back else 'portals_without_a_way_back'] += 1


def run(world, names=(), limit=20):
    """A dict of counts over `names` (default: every loaded plugin); `failures` lists up to `limit`."""
    st = collections.Counter(dict.fromkeys(COUNTS, 0))
    failures = []
    wanted = {n.lower() for n in names}
    missing = wanted - {p.name.lower() for p in world.plugins}
    if missing:
        raise SystemExit(f'not in the load order: {", ".join(sorted(missing))}')
    portals, size = {}, {}
    for pi, p in enumerate(world.plugins):
        checked = not wanted or p.name.lower() in wanted
        for off, *_ in p.walk((b'CELL', b'WRLD')):
            sig, _, flags, fid = p.header(off)
            if sig != b'NAVM':
                continue
            gid = p.gid(fid)
            wins = world.navm.get(gid, [None, None])[0:2] == [pi, off]
            if not checked and not wins:
                continue
            st['records'] += checked
            if flags & DELETED:
                st['deleted'] += checked
                continue
            try:
                m = world.read_mesh(p, off, gid)
            except (nvnm.NavmeshError, PluginError) as e:
                st['failed'] += checked
                if checked and len(failures) < limit:
                    failures.append(f'{p.name} {gid}: {e}')
                continue
            if m is None:
                st['without_nvnm'] += checked
                continue
            if wins:                        # only the link table and the size are kept
                size[gid] = len(m.tris)
                for i, (edges, f) in enumerate(zip(m.edges, m.flags)):
                    for k in range(3):
                        if f & (1 << k):
                            portals[gid, i, k] = m.links[edges[k]]
            if checked:
                check_mesh(m, world.rules, st)
        p.release()
    check_links(portals, size, st)
    return {**st, 'failures': failures}
