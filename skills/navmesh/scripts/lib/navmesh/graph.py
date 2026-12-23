"""Where one can walk: triangles as nodes, shared edges and portals between meshes as links.

A step needs both sides to agree: an internal neighbor that has an edge back, or a portal (link kind 0) whose
target triangle has a portal back. One-way neighbors and stale portals are walls. With `drops`, Skyrim's drop links
(kind 2) are steps downward only. Ledge-up and enable portals are never steps. A navmesh door triangle is walkable:
whether the door is locked or a ref blocks the way is not known here.
"""
import heapq
import math


class Graph:
    def __init__(self, meshes, drops=False):
        self.meshes = {m.gid: m for m in meshes}
        self.next = {}                      # (mesh gid, triangle) -> [(mesh gid, triangle)]
        portals = {}                        # (mesh gid, triangle) -> [(edge, link)]
        self.ignored = 0                    # neighbors and portals that only one side holds
        for m in meshes:
            for i, (e, f) in enumerate(zip(m.edges, m.flags)):
                self.next[m.gid, i] = []
                for k in range(3):
                    if f & (1 << k):
                        portals.setdefault((m.gid, i), []).append((k, m.links[e[k]]))
                    elif e[k] >= 0:
                        if any(m.edges[e[k]][x] == i and not m.flags[e[k]] & (1 << x) for x in range(3)):
                            self.next[m.gid, i].append((m.gid, e[k]))
                        else:
                            self.ignored += 1
        for here, links in portals.items():
            for edge, (kind, mesh, tri, far) in links:
                there = (mesh, tri)
                if there not in self.next:
                    continue
                if kind == 0:
                    if any(k2 == 0 and (g, t) == here and (far is None or (x == far and e2 == edge))
                           for x, (k2, g, t, e2) in portals.get(there, ())):
                        self.next[here].append(there)
                    else:
                        self.ignored += 1
                elif kind == 2 and drops:
                    self.next[here].append(there)

    def center(self, node):
        m = self.meshes[node[0]]
        return tuple(sum(m.verts[v][a] for v in m.tris[node[1]]) / 3 for a in range(3))

    def area(self, node):
        m = self.meshes[node[0]]
        a, b, c = (m.verts[v] for v in m.tris[node[1]])
        u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
        cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        return 0.5 * math.sqrt(sum(x * x for x in cross))

    def islands(self):
        """Connected sets of triangles (direction ignored), largest first."""
        both = {n: set(v) for n, v in self.next.items()}
        for n, v in self.next.items():
            for x in v:
                both[x].add(n)
        seen, out = set(), []
        for n in sorted(both):
            if n in seen:
                continue
            seen.add(n)
            stack, part = [n], []
            while stack:
                x = stack.pop()
                part.append(x)
                for y in both[x]:
                    if y not in seen:
                        seen.add(y)
                        stack.append(y)
            out.append(part)
        return sorted(out, key=len, reverse=True)

    def path(self, start, goal):
        """(length, [nodes]) of the shortest way from triangle to triangle through their centers, or None."""
        best, came = {start: 0.0}, {start: None}
        queue = [(0.0, start)]
        while queue:
            d, x = heapq.heappop(queue)
            if x == goal:
                way = []
                while x:
                    way.append(x)
                    x = came[x]
                return d, way[::-1]
            if d > best[x]:
                continue
            a = self.center(x)
            for y in self.next[x]:
                n = d + math.dist(a, self.center(y))
                if n < best.get(y, math.inf):
                    best[y], came[y] = n, x
                    heapq.heappush(queue, (n, y))

    def nearest(self, point, limit=math.inf):
        """The triangle under or nearest to a point: of those whose outline seen from above holds it and that are
        within `limit` in height, the nearest in height; else the one with the nearest point. Returns (node,
        horizontal offset, height of the point above the triangle, distance); the caller refuses a distance beyond
        its limit. ValueError when no triangle has a finite distance (none at all, or a point absurdly far)."""
        px, py, pz = point
        under, near = None, (math.inf, None, None)
        for n in self.next:
            m = self.meshes[n[0]]
            a, b, c = corners = [m.verts[v] for v in m.tris[n[1]]]
            (ax, ay, az), (bx, by, bz), (cx, cy, cz) = corners
            s = [(bx - ax) * (py - ay) - (by - ay) * (px - ax), (cx - bx) * (py - by) - (cy - by) * (px - bx),
                 (ax - cx) * (py - cy) - (ay - cy) * (px - cx)]
            flat = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)        # twice the area seen from above
            if (min(s) >= 0 or max(s) <= 0) and flat:
                dz = pz - (s[1] * az + s[2] * bz + s[0] * cz) / flat
                if abs(dz) <= limit and (under is None or abs(dz) < abs(under[2])):
                    under = (n, 0.0, dz, abs(dz))
            # no point of a triangle is nearer than its box
            box = math.hypot(*(max(min(a[i], b[i], c[i]) - point[i], 0, point[i] - max(a[i], b[i], c[i]))
                               for i in range(3)))
            if under is None and box < near[0]:
                q = closest_point(point, a, b, c)
                d = math.dist(q, point)
                if d < near[0]:
                    near = (d, n, q)
        if under:
            return under
        d, n, q = near
        if n is None:
            raise ValueError('no triangle near the point')
        return n, math.hypot(q[0] - px, q[1] - py), pz - q[2], d


def closest_point(p, a, b, c):
    """The point of triangle abc nearest to p."""
    def minus(u, v):
        return [u[i] - v[i] for i in range(3)]

    def dot(u, v):
        return sum(x * y for x, y in zip(u, v))

    found = []
    for u, v in ((a, b), (b, c), (c, a)):
        e = minus(v, u)
        t = min(max(dot(minus(p, u), e) / (dot(e, e) or 1), 0), 1)
        found.append([u[i] + t * e[i] for i in range(3)])
    e, f, w = minus(b, a), minus(c, a), minus(p, a)
    ee, ef, ff, we, wf = dot(e, e), dot(e, f), dot(f, f), dot(w, e), dot(w, f)
    det = ee * ff - ef * ef
    if det > 0:                             # the foot on the triangle's plane, when it falls inside
        s, t = (ff * we - ef * wf) / det, (ee * wf - ef * we) / det
        if s >= 0 and t >= 0 and s + t <= 1:
            found.append([a[i] + s * e[i] + t * f[i] for i in range(3)])
    return min(found, key=lambda q: math.dist(p, q))
