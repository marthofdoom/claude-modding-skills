"""Top-down SVG of a place's meshes (after envextract's svg.py): grey by height (lighter is lower), blue water,
red door triangles, magenta external edges; red squares navmesh door links, orange dashed circles inferred
doorways. North is up."""


def render(meshes, rules, title, doors=(), inferred=(), px=1200):
    verts = [v for m in meshes for v in m.verts]
    if not verts:
        raise SystemExit('no navmesh to draw')
    xs, ys, zs = zip(*verts)
    x0, y1, z0 = min(xs), max(ys), min(zs)
    w, h = max(max(xs) - x0, 1.0), max(y1 - min(ys), 1.0)
    zr = max(max(zs) - z0, 1.0)
    s = (px - 40) / max(w, h)

    def at(p):
        return 20 + (p[0] - x0) * s, 20 + (y1 - p[1]) * s

    tris = []
    for m in meshes:
        for t, f in zip(m.tris, m.flags):
            a, b, c = (m.verts[v] for v in t)
            tris.append(((a[2] + b[2] + c[2]) / 3, a, b, c, f))
    tris.sort(key=lambda t: t[0])
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" style="background:#fff">'
           % (w * s + 40, h * s + 40)]
    for z, a, b, c, f in tris:
        g = int(235 - 140 * (z - z0) / zr)
        color = 'rgb(%d,%d,%d)' % (g, g, g)
        if f & rules.FLAG_WATER:
            color = 'rgb(%d,%d,255)' % (g // 2, g // 2 + 40)
        if f & rules.FLAG_DOOR:
            color = '#f55'
        out.append('<polygon points="%.1f,%.1f %.1f,%.1f %.1f,%.1f" fill="%s" stroke="#fff" stroke-width="0.3"/>'
                   % (*at(a), *at(b), *at(c), color))
    for m in meshes:
        for t, f in zip(m.tris, m.flags):
            for k in range(3):
                if f & (1 << k):
                    out.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#c0c" stroke-width="2"/>'
                               % (*at(m.verts[t[k]]), *at(m.verts[t[(k + 1) % 3]])))
    for p in doors:
        x, y = at(p)
        out.append('<rect x="%.1f" y="%.1f" width="7" height="7" fill="#d33"/>' % (x - 3.5, y - 3.5))
    for p in inferred:
        out.append('<circle cx="%.1f" cy="%.1f" r="6" fill="none" stroke="#e80" stroke-width="1.5" '
                   'stroke-dasharray="3 2"/>' % at(p))
    text = title.replace('&', '&amp;').replace('<', '&lt;')
    out.append('<text x="24" y="14" font-size="12" font-family="monospace">%s</text></svg>' % text)
    return '\n'.join(out)
