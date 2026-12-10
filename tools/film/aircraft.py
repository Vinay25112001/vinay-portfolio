"""Builds an eVTOL in Blender from eVTOL Sizer's parametric geometry (tools/film/export-geometry.mjs).

Every dimension comes from the sizing run: fuselage stations, wing and tail panels, booms, motor stacks,
rotors, gear. This file only decides how finely to tessellate them and what they are made of. It mirrors
eVTOL Sizer's src/engine/mesh.js (same section shape, same panel placement, same tilt convention), drawn
at film resolution: smooth lofts, real aerofoil sections, twisted blades.

Aircraft axes, as in eVTOL Sizer: +x aft, +y right, +z up (right-handed, so they map onto Blender as is).
"""
import math
import bpy
import bmesh

TAU = 2 * math.pi


# ---------------------------------------------------------------- the same shapes as mesh.js
def ring(x, y, z, w, h, n, r=0.0):
    """Cross-section at station x: superellipse with corner radius r (0 = ellipse), as in mesh.js ring()."""
    pts = []
    if not (r > 0.001):
        for i in range(n):
            a = TAU * i / n
            pts.append((x, y + w * math.cos(a), z + h * math.sin(a)))
        return pts
    rr = max(0.02, min(0.5, r))
    nexp = 2 + 6 * (1 - rr / 0.5)
    for i in range(n):
        a = TAU * i / n
        ca, sa = math.cos(a), math.sin(a)
        fy = math.copysign(abs(ca) ** (2 / nexp), ca)
        fz = math.copysign(abs(sa) ** (2 / nexp), sa)
        pts.append((x, y + w * fy, z + h * fz))
    return pts


def tilt_pt(px, py, pz, cx, cy, cz, ang):
    c, s = math.cos(ang), math.sin(ang)
    return (cx + px * c - pz * s, cy + py, cz + px * s + pz * c)


def tilt_angle(b, tilt_deg):
    if not b or not b.get('tilting'):
        return 0.0
    return math.radians(tilt_deg - 90 if b['kind'] == 'nacelle' else tilt_deg)


# ---------------------------------------------------------------- smooth interpolation of station tables
def pchip(xs, ys):
    """Monotone cubic (Fritsch-Carlson): no overshoot between stations, so a fuselage never bulges."""
    n = len(xs)
    if n < 3:
        return lambda x: ys[0] + (ys[-1] - ys[0]) * (x - xs[0]) / ((xs[-1] - xs[0]) or 1)
    h = [xs[i + 1] - xs[i] for i in range(n - 1)]
    d = [(ys[i + 1] - ys[i]) / h[i] if h[i] > 1e-12 else 0.0 for i in range(n - 1)]
    m = [0.0] * n
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, n - 1):
        if d[i - 1] * d[i] <= 0:
            m[i] = 0.0
        else:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])

    def f(x):
        if x <= xs[0]:
            return ys[0]
        if x >= xs[-1]:
            return ys[-1]
        k = 0
        while k < n - 2 and x > xs[k + 1]:
            k += 1
        hk = h[k] or 1e-12
        t = (x - xs[k]) / hk
        t2, t3 = t * t, t * t * t
        return ((2 * t3 - 3 * t2 + 1) * ys[k] + (t3 - 2 * t2 + t) * hk * m[k]
                + (-2 * t3 + 3 * t2) * ys[k + 1] + (t3 - t2) * hk * m[k + 1])
    return f


def refine_stations(st, per_span=6):
    ts = [s['t'] for s in st]
    if any(ts[i + 1] - ts[i] < 1e-6 for i in range(len(ts) - 1)):
        return st  # stepped table (a boom's end caps): keep it as drawn
    fw = pchip(ts, [s['w'] for s in st])
    fh = pchip(ts, [s['h'] for s in st])
    fdz = pchip(ts, [s.get('dz', 0) for s in st])
    fr = pchip(ts, [s.get('r', 0) for s in st])
    out = []
    for i in range(len(ts) - 1):
        for k in range(per_span):
            t = ts[i] + (ts[i + 1] - ts[i]) * k / per_span
            out.append({'t': t, 'w': fw(t), 'h': fh(t), 'dz': fdz(t), 'r': fr(t)})
    out.append(dict(st[-1]))
    return out


# ---------------------------------------------------------------- mesh helpers
def make_obj(name, verts, faces, mat_index=None, materials=(), smooth=True, angle=35, col=None, attrs=None):
    """attrs: {name: [one float per vertex]}, read by the skin shaders (stations, chord and span fractions)."""
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.validate(clean_customdata=False)
    for m in materials:
        me.materials.append(m)
    if mat_index is not None:
        me.polygons.foreach_set('material_index', mat_index)
    me.update()
    ob = bpy.data.objects.new(name, me)
    (col or bpy.context.scene.collection).objects.link(ob)
    if smooth:
        me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
        smooth_by_angle(ob, angle)
    for k, vals in (attrs or {}).items():
        at = me.attributes.new(k, 'FLOAT', 'POINT')
        at.data.foreach_set('value', vals)
    return ob


def smooth_by_angle(ob, angle_deg):
    """Sharp creases stay sharp (trailing edges, caps), curved skin shades smooth."""
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    lim = math.radians(angle_deg)
    for e in bm.edges:
        if len(e.link_faces) == 2:
            e.smooth = e.calc_face_angle(0) < lim
        else:
            e.smooth = False
    bm.to_mesh(me)
    bm.free()


def loft(st_rings, cap=True):
    """Quads between consecutive rings; n-gon caps at the ends."""
    verts, faces = [], []
    n = len(st_rings[0])
    for rg in st_rings:
        verts.extend(rg)
    for k in range(len(st_rings) - 1):
        a, b = k * n, (k + 1) * n
        for i in range(n):
            j = (i + 1) % n
            faces.append((a + i, b + i, b + j, a + j))
    if cap:
        faces.append(tuple(reversed(range(0, n))))
        last = (len(st_rings) - 1) * n
        faces.append(tuple(range(last, last + n)))
    return verts, faces


def naca_section(chord, t_ratio, n=26):
    """Symmetric NACA 00xx section, closed trailing edge: list of (x along chord, z) from TE over the top to LE and back."""
    xs = [0.5 * (1 - math.cos(math.pi * i / n)) for i in range(n + 1)]  # LE=0 .. TE=1, cosine spaced

    def yt(x):
        return 5 * t_ratio * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4)
    upper = [(x * chord, yt(x) * chord) for x in reversed(xs)]        # TE -> LE
    lower = [(x * chord, -yt(x) * chord) for x in xs[1:-1]]           # LE -> TE (no duplicates)
    return upper + lower


# ---------------------------------------------------------------- the body kinds
def fuselage_mesh(b, seg, refine=True):
    L = b['x1'] - b['x0']
    st = refine_stations(b['stations']) if refine else b['stations']
    rings = [ring(b['x0'] + s['t'] * L, b.get('y', 0), b.get('z', 0) + s.get('dz', 0), s['w'] / 2, s['h'] / 2, seg, s.get('r', 0)) for s in st]
    attrs = {'t': [], 'ca': [], 'sa': []}
    for s in st:
        for i in range(seg):
            a = TAU * i / seg
            attrs['t'].append(s['t'])
            attrs['ca'].append(math.cos(a))
            attrs['sa'].append(math.sin(a))
    return loft(rings), st, attrs


def station_fn(b):
    """t -> (x, width, height, z of the section centre, corner r), smooth between the sizing stations."""
    st = b['stations']
    ts = [q['t'] for q in st]
    fw, fh = pchip(ts, [q['w'] for q in st]), pchip(ts, [q['h'] for q in st])
    fdz, fr = pchip(ts, [q.get('dz', 0) for q in st]), pchip(ts, [q.get('r', 0) for q in st])
    L = b['x1'] - b['x0']
    return lambda t: (b['x0'] + t * L, fw(t), fh(t), b.get('z', 0) + fdz(t), fr(t))


def surface_point(b, t, a, out=0.0):
    """Point on the fuselage skin at station t and angle a (0 = right side, pi/2 = top), pushed out by `out`."""
    x, w, h, zc, r = station_fn(b)(t)
    rr = max(0.02, min(0.5, r)) if r > 0.001 else None
    ca, sa = math.cos(a), math.sin(a)
    if rr is None:
        fy, fz = ca, sa
    else:
        nexp = 2 + 6 * (1 - rr / 0.5)
        fy = math.copysign(abs(ca) ** (2 / nexp), ca)
        fz = math.copysign(abs(sa) ** (2 / nexp), sa)
    return (x, b.get('y', 0) + (w / 2 + out) * fy, zc + (h / 2 + out) * fz)


def window_faces(st, seg, x0, L):
    """Which fuselage quads are glazing: a windscreen and a side window band. Livery, not sizing: the
    sizing geometry has no canopy, and an unglazed white loft reads as a capsule rather than an aircraft."""
    flags = []
    for k in range(len(st) - 1):
        t = 0.5 * (st[k]['t'] + st[k + 1]['t'])
        for i in range(seg):
            a = TAU * (i + 0.5) / seg
            s, c = math.sin(a), math.cos(a)
            wind = 0.075 < t < 0.165 and s > 0.05 and abs(c) < 0.97
            side = 0.165 <= t < 0.43 and 0.22 < s < 0.80
            flags.append(1 if (wind or side) else 0)
    return flags + [0, 0]


ATTR = {'cf': [], 'sf': []}


def panel_mesh(o, vertical=False, both=True, span=None, n=24):
    """Tapered lifting panel with real aerofoil sections. Same root/tip placement as mesh.js panelFaces().
    Chord and span fractions of every vertex are left in ATTR for the control-surface seams."""
    ATTR['cf'], ATTR['sf'] = [], []
    x, y, z = o['x'], o.get('y', 0), o['z']
    span = o['span'] if span is None else span
    rc, tc = o['rootChord'], o['tipChord']
    sw = math.tan(math.radians(o.get('sweepDeg', 0)))
    dh = math.tan(math.radians(o.get('dihedralDeg', 0))) if not vertical else 0
    tr = o.get('thickRatio', 0.12)
    sides = [-1, 1] if both else [1]
    verts, faces = [], []
    for sgn in sides:
        half = span / 2
        yT = y if vertical else y + sgn * half
        zT = z + span if vertical else z + abs(half) * dh
        xT = x + abs(span if vertical else half) * sw
        # thickness direction = normal of the panel plane (spanwise x chordwise)
        sy, sz = yT - y, zT - z
        L = math.hypot(sy, sz) or 1
        sy, sz = sy / L, sz / L
        ny, nz = -sz, sy           # (0,sy,sz) rotated 90 deg about x
        if nz < 0 or (abs(nz) < 1e-6 and ny < 0):
            ny, nz = -ny, -nz
        base = len(verts)
        for sfrac, (cx, cy, cz, ch) in ((0.0, (x, y, z, rc)), (1.0, (xT, yT, zT, tc))):
            for (u, w) in naca_section(ch, tr, n // 2):
                verts.append((cx + u, cy + w * ny, cz + w * nz))
                ATTR['cf'].append(u / ch)
                ATTR['sf'].append(sfrac)
        m = len(verts) - base
        m //= 2
        for i in range(m):
            j = (i + 1) % m
            a, b2 = base + i, base + m + i
            f = (a, a + (j - i), b2 + (j - i), b2)
            faces.append(f if sgn > 0 or vertical else tuple(reversed(f)))
        root = tuple(range(base, base + m))
        tip = tuple(range(base + m, base + 2 * m))
        faces.append(tuple(reversed(tip)) if sgn > 0 or vertical else tip)
        faces.append(root if sgn > 0 or vertical else tuple(reversed(root)))
    return verts, faces


def cylinder_between(p0, p1, R, seg=32, chord=0.0):
    d = [p1[i] - p0[i] for i in range(3)]
    L = math.sqrt(sum(c * c for c in d)) or 1e-6
    u = [c / L for c in d]
    ref = (0, 0, 1) if abs(u[2]) < 0.9 else (1, 0, 0)

    def cross(a, b):
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

    def norm(v):
        l = math.sqrt(sum(c * c for c in v)) or 1
        return tuple(c / l for c in v)
    e1 = norm(cross(u, ref))
    e2 = norm(cross(u, e1))
    A = Bx = R
    if chord > 0:
        A = R + (chord / 2 - R) * abs(e1[0])
        Bx = R + (chord / 2 - R) * abs(e2[0])
    rings = []
    for t in (0, 1):
        rg = []
        for i in range(seg):
            a = TAU * i / seg
            c, s = math.cos(a), math.sin(a)
            rg.append(tuple(p0[k] + d[k] * t + A * e1[k] * c + Bx * e2[k] * s for k in range(3)))
        rings.append(rg)
    return loft(rings)


def blade_mesh(R, r0, c0, c1, nB_index, nB, twist_root=16, twist_tip=4, ns=14):
    """One proprotor blade in the disc plane, radial along +x before it is turned to its azimuth."""
    verts, faces = [], []
    th0 = TAU * nB_index / nB
    for k in range(ns + 1):
        f = k / ns
        r = r0 + (R - r0) * f
        ch = c0 + (c1 - c0) * f
        tw = math.radians(twist_root + (twist_tip - twist_root) * f)
        tr = 0.14 + (0.08 - 0.14) * f
        sec = naca_section(ch, tr, 10)
        for (u, w) in sec:
            # chord along -y (leading edge first), centred on the quarter chord
            cy = -(u - 0.3 * ch)
            cz = w
            # twist about the radial axis
            yy = cy * math.cos(tw) - cz * math.sin(tw)
            zz = cy * math.sin(tw) + cz * math.cos(tw)
            # turn to the blade's azimuth
            verts.append((r * math.cos(th0) - yy * math.sin(th0), r * math.sin(th0) + yy * math.cos(th0), zz))
    m = len(naca_section(1, 0.1, 10))
    for k in range(ns):
        a, b = k * m, (k + 1) * m
        for i in range(m):
            j = (i + 1) % m
            faces.append((a + i, a + j, b + j, b + i))
    faces.append(tuple(reversed(range(0, m))))
    faces.append(tuple(range(ns * m, ns * m + m)))
    return verts, faces


def dome(R, height, seg=32, rings=8, z0=0.0):
    verts, faces = [], []
    for k in range(rings):
        phi = (math.pi / 2) * k / rings
        rr = R * math.cos(phi)
        zz = z0 + height * math.sin(phi)
        for i in range(seg):
            a = TAU * i / seg
            verts.append((rr * math.cos(a), rr * math.sin(a), zz))
    verts.append((0, 0, z0 + height))
    for k in range(rings - 1):
        for i in range(seg):
            j = (i + 1) % seg
            faces.append((k * seg + i, k * seg + j, (k + 1) * seg + j, (k + 1) * seg + i))
    top = len(verts) - 1
    for i in range(seg):
        j = (i + 1) % seg
        faces.append(((rings - 1) * seg + i, (rings - 1) * seg + j, top))
    faces.append(tuple(reversed(range(seg))))
    return verts, faces


def tyre_mesh(R, width, seg=48, rseg=12):
    """Tyre as a fat torus about the lateral (y) axis."""
    minor = width / 2
    major = R - minor
    verts, faces = [], []
    for i in range(seg):
        a = TAU * i / seg
        for k in range(rseg):
            b = TAU * k / rseg
            rr = major + minor * math.cos(b)
            verts.append((rr * math.cos(a), minor * 1.0 * math.sin(b), rr * math.sin(a)))
    for i in range(seg):
        i2 = (i + 1) % seg
        for k in range(rseg):
            k2 = (k + 1) % rseg
            faces.append((i * rseg + k, i2 * rseg + k, i2 * rseg + k2, i * rseg + k2))
    return verts, faces


# ---------------------------------------------------------------- the whole aircraft
def build(geo, M, name='aircraft', nacelle_tilt_deg=90, seg=64, col=None, spin=None, glazing=True, detail=False, lights=False):
    """M: dict of materials: paint, paint2, glass, carbon, motor, metal, rubber, hubcap; with detail also
    skin (fuselage: windows, door, panel lines, livery), wingskin and tailskin (control-surface seams), and
    the small parts (lens_red, lens_green, lens_white, seat, dash, display, chrome).
    lights: the full-size aircraft at night: nav, beacon and landing lights on, cabin lit, interior built.
    Returns (root empty, list of rotor spin objects)."""
    tilt_deg = 90 - nacelle_tilt_deg
    root = bpy.data.objects.new(name, None)
    (col or bpy.context.scene.collection).objects.link(root)
    parts, spinners = [], []
    bodies = geo['bodies']
    D = detail and 'skin' in M

    def add(ob):
        ob.parent = root
        parts.append(ob)
        return ob

    for idx, b in enumerate(bodies):
        k = b['kind']
        nm = f"{name}:{b.get('label', k)}"
        if k == 'fuselage':
            (v, f), st, fa = fuselage_mesh(b, seg)
            if D:
                add(make_obj(nm, v, f, None, [M['skin']], angle=40, col=col, attrs=fa))
            else:
                mi = window_faces(st, seg, b['x0'], b['x1'] - b['x0']) if glazing else None
                add(make_obj(nm, v, f, mi, [M['paint'], M['glass']], angle=40, col=col))
        elif k == 'sponson' or (k == 'boom' and b.get('stations')):
            L = b['x1'] - b['x0']
            st = b['stations']
            rings = [ring(b['x0'] + s['t'] * L, b.get('y', 0), b.get('z', 0) + s.get('dz', 0), s['w'] / 2, s['h'] / 2, 32, s.get('r', 0)) for s in st]
            v, f = loft(rings)
            add(make_obj(nm, v, f, None, [M['paint']], angle=50, col=col))
        elif k == 'nacelle':
            L = b['x1'] - b['x0']
            st = b.get('stations') or [{'t': 0, 'w': 0.05, 'h': 0.05}, {'t': 0.2, 'w': 0.5, 'h': 0.5}, {'t': 1, 'w': 0.3, 'h': 0.3}]
            st = refine_stations(st, 4)
            rings = [ring(b['x0'] + s['t'] * L, b.get('y', 0), b.get('z', 0) + s.get('dz', 0), s['w'] / 2, s['h'] / 2, 40, s.get('r', 0)) for s in st]
            v, f = loft(rings)
            mate = None
            if b.get('tilting'):
                lab = str(b.get('label', '')).replace(' nacelle', '')
                mate = next((o for o in bodies if o['kind'] == 'rotor' and o.get('label', '') == lab), None)
            pivot = (mate.get('hinge') or mate) if mate else None
            if pivot:
                ang = tilt_angle(b, tilt_deg)
                v = [tilt_pt(px - pivot['x'], py - pivot['y'], pz - pivot['z'], pivot['x'], pivot['y'], pivot['z'], ang) for (px, py, pz) in v]
            add(make_obj(nm, v, f, None, [M['paint2']], angle=45, col=col))
        elif k in ('wing', 'htail'):
            v, f = panel_mesh(b)
            mat = M.get('wingskin') if (D and k == 'wing' and M.get('wingskin')) else M.get('tailskin') if (D and M.get('tailskin')) else M['paint']
            add(make_obj(nm, v, f, None, [mat], angle=32, col=col, attrs=dict(ATTR) if D else None))
        elif k == 'vtail':
            v, f = panel_mesh(b, span=b['span'] * 2 * math.cos(math.radians(b.get('dihedralDeg', 45))))
            add(make_obj(nm, v, f, None, [M['tailskin'] if D else M['paint']], angle=32, col=col, attrs=dict(ATTR) if D else None))
        elif k == 'vfin':
            v, f = panel_mesh(b, vertical=True, both=False)
            add(make_obj(nm, v, f, None, [M['tailskin'] if D else M['paint']], angle=32, col=col, attrs=dict(ATTR) if D else None))
        elif k == 'boom':
            p0 = (b['x0'], b.get('y0', b.get('y', 0)), b.get('z0', b.get('z', 0)))
            p1 = (b['x1'], b.get('y', 0), b.get('z', 0))
            lab = b.get('label', '')
            v, f = cylinder_between(p0, p1, b.get('radius', 0.1), 40, float(b.get('chord') or 0))
            if (b.get('motorPart') or b.get('nacelleMember')) and b.get('hinge'):
                h = b['hinge']
                ang = tilt_angle(b, tilt_deg)
                v = [tilt_pt(px - h['x'], py - h['y'], pz - h['z'], h['x'], h['y'], h['z'], ang) for (px, py, pz) in v]
            if b.get('motorPart'):
                mat = M['hubcap'] if lab.endswith('hub') else M['motor'] if lab.endswith('motor') else M['metal']
            elif lab.endswith('strut'):
                mat = M['metal']
            else:
                mat = M['paint']
            add(make_obj(nm, v, f, None, [mat], angle=50, col=col))
            if D and lab.endswith('motor'):
                # cooling fins round the motor can
                z0 = b.get('z0', b.get('z', 0))
                z1 = b.get('z', 0)
                for q in range(1, 6):
                    zz = z0 + (z1 - z0) * q / 6
                    v, f = cylinder_between((p0[0], p0[1], zz - 0.006), (p0[0], p0[1], zz + 0.006), b.get('radius', 0.1) * 1.06, 40)
                    add(make_obj(nm + ' fin', v, f, None, [M['motor']], angle=50, col=col))
        elif k == 'wheel':
            v, f = tyre_mesh(b.get('radius', 0.25), b.get('width', 0.15))
            ob = add(make_obj(nm, v, f, None, [M['rubber']], angle=60, col=col))
            ob.location = (b['x'], b['y'], b['z'])
            W = b.get('width', 0.15)
            Rw = b.get('radius', 0.25)
            hv, hf = cylinder_between((0, -W * 0.42, 0), (0, W * 0.42, 0), Rw * 0.55, 32)
            hub = make_obj(nm + ' hub', hv, hf, None, [M['metal']], angle=40, col=col)
            hub.parent = ob
            if D:
                # wheel nuts on both faces and a brake disc inboard
                for side in (-1, 1):
                    for q in range(5):
                        a = TAU * q / 5
                        c = (Rw * 0.3 * math.cos(a), side * W * 0.43, Rw * 0.3 * math.sin(a))
                        nv, nf = cylinder_between(c, (c[0], c[1] + side * W * 0.05, c[2]), Rw * 0.045, 8)
                        nut = make_obj(nm + ' nut', nv, nf, None, [M.get('chrome', M['metal'])], angle=40, col=col)
                        nut.parent = ob
                    cv, cf = cylinder_between((0, side * W * 0.42, 0), (0, side * W * 0.46, 0), Rw * 0.18, 24)
                    cap = make_obj(nm + ' cap', cv, cf, None, [M['hubcap']], angle=40, col=col)
                    cap.parent = ob
        elif k in ('rotor', 'pusher'):
            r = dict(b)
            if k == 'pusher':
                r.update(tilting=True, solidity=0.12)
                ang = math.radians(90)
            else:
                a2 = tilt_angle(b, tilt_deg)
                if b.get('tilting') and b.get('hinge'):
                    h = b['hinge']
                    hx, hy, hz = tilt_pt(b['x'] - h['x'], b['y'] - h['y'], b['z'] - h['z'], h['x'], h['y'], h['z'], a2)
                    r.update(x=hx, y=hy, z=hz)
                ang = math.radians(tilt_deg) if b.get('tilting') else 0.0
            R = r['radius']
            nB = max(2, int(r.get('blades') or 3))
            chord = max(0.04 * R, (r.get('solidity') or 0.1) * math.pi * R / nB)
            hubR = max(0.06 * R, chord * 0.7)
            hub = bpy.data.objects.new(nm + ' axis', None)
            (col or bpy.context.scene.collection).objects.link(hub)
            hub.location = (r['x'], r['y'], r['z'])
            hub.rotation_euler = (0, -ang, 0)
            hub.parent = root
            spinner = bpy.data.objects.new(nm + ' spin', None)
            (col or bpy.context.scene.collection).objects.link(spinner)
            spinner.parent = hub
            spinner['spin_dir'] = 1 if (idx % 2 == 0) else -1
            spinners.append(spinner)
            bv, bf = [], []
            for bi in range(nB):
                v, f = blade_mesh(R, hubR * 1.05, chord * 1.15, chord * 0.6, bi, nB)
                off = len(bv)
                bv.extend(v)
                bf.extend(tuple(i + off for i in face) for face in f)
            blades = make_obj(nm + ' blades', bv, bf, None, [M['carbon']], angle=40, col=col)
            blades.parent = spinner
            dv, df = dome(hubR * 0.85, hubR * 0.7, 32, 8, 0.0)
            cap = make_obj(nm + ' spinner', dv, df, None, [M['hubcap']], angle=60, col=col)
            cap.parent = spinner
            if D:
                # blade root cuffs and hub bolts
                for bi in range(nB):
                    a = TAU * bi / nB
                    c0 = (hubR * 0.9 * math.cos(a), hubR * 0.9 * math.sin(a), 0)
                    c1 = (hubR * 1.6 * math.cos(a), hubR * 1.6 * math.sin(a), 0)
                    cv, cf = cylinder_between(c0, c1, chord * 0.26, 20)
                    cuff = make_obj(nm + ' cuff', cv, cf, None, [M['hubcap']], angle=50, col=col)
                    cuff.parent = spinner
                for q in range(6):
                    a = TAU * (q + 0.5) / 6
                    bvv, bff = cylinder_between((hubR * 0.55 * math.cos(a), hubR * 0.55 * math.sin(a), hubR * 0.08),
                                                (hubR * 0.55 * math.cos(a), hubR * 0.55 * math.sin(a), hubR * 0.2), hubR * 0.06, 6)
                    bolt = make_obj(nm + ' bolt', bvv, bff, None, [M.get('chrome', M['metal'])], angle=40, col=col)
                    bolt.parent = spinner
            if not r.get('hasStack'):
                hv, hf = cylinder_between((0, 0, -hubR * 0.6), (0, 0, 0.0), hubR * 0.85, 32)
                hb = make_obj(nm + ' hub', hv, hf, None, [M['motor']], angle=40, col=col)
                hb.parent = spinner
        # 'control' surfaces are drawn by the wing skin as hinge seams (see build_scene.wing_skin)
    if D:
        fus = next((o for o in bodies if o['kind'] == 'fuselage'), None)
        if fus:
            fob = next((o for o in parts if o.name.startswith(f"{name}:{fus.get('label', 'fuselage')}")), None)
            add_details(geo, fus, M, root, name, col, lights, fob)
    return root, spinners


def _sphere(name, loc, r, mat, col, root, scale=(1, 1, 1)):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=12, radius=r)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    (col or bpy.context.scene.collection).objects.link(ob)
    me.materials.append(mat)
    me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
    ob.location = loc
    ob.scale = scale
    ob.parent = root
    return ob


def _light(name, kind, loc, energy, color, root, col, size=0.05, aim=None, spot=None):
    from mathutils import Vector
    li = bpy.data.lights.new(name, kind)
    li.energy = energy
    li.color = color
    li.shadow_soft_size = size
    if spot:
        li.spot_size = spot
        li.spot_blend = 0.5
    ob = bpy.data.objects.new(name, li)
    (col or bpy.context.scene.collection).objects.link(ob)
    ob.location = loc
    if aim:
        ob.rotation_euler = Vector(aim).to_track_quat('-Z', 'Y').to_euler()
    ob.parent = root
    return ob


def _blade_antenna(name, base, up, h, c0, c1, mat, col, root):
    """A swept blade antenna standing on the skin at `base`, pointing `up` (+1 top, -1 belly)."""
    x, y, z = base
    t = 0.006 * (h / 0.13)
    v = [(x - c0 / 2, y - t, z), (x + c0 / 2, y - t, z), (x + c0 / 2 + 0.6 * h, y - t * 0.6, z + up * h), (x + c0 / 2 + 0.6 * h - c1, y - t * 0.6, z + up * h)]
    v += [(px, -py + 2 * y, pz) for (px, py, pz) in v]
    f = [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    ob = make_obj(name, v, f, None, [mat], angle=30, col=col)
    ob.parent = root
    return ob


def add_details(geo, fus, M, root, name, col, lights, fus_ob=None):
    """The small parts a sizing model leaves out: pitot probe, antennas, position and anti-collision
    lights, landing lights, a wordmark, and (full size only) a lit cabin with seats and an instrument panel."""
    L = fus['x1'] - fus['x0']
    S = station_fn(fus)
    bodies = geo['bodies']
    # pitot probe under the nose, right side, pointing forward
    p0 = surface_point(fus, 0.045, math.radians(-30))
    v, f = cylinder_between(p0, (p0[0] - 0.05 * L / 10.9, p0[1] + 0.02 * L / 10.9, p0[2] - 0.04 * L / 10.9), 0.012 * L / 10.9, 12)
    make_obj(name + ':pitot mast', v, f, None, [M['paint']], angle=40, col=col).parent = root
    q0 = (p0[0] - 0.05 * L / 10.9, p0[1] + 0.02 * L / 10.9, p0[2] - 0.04 * L / 10.9)
    v, f = cylinder_between(q0, (q0[0] - 0.24 * L / 10.9, q0[1], q0[2]), 0.006 * L / 10.9, 12)
    make_obj(name + ':pitot', v, f, None, [M.get('chrome', M['metal'])], angle=40, col=col).parent = root
    # antennas: two on top, one under the belly
    k = L / 10.9
    for t, a, h in ((0.50, 90, 0.13), (0.60, 90, 0.09), (0.44, -90, 0.10)):
        bp = surface_point(fus, t, math.radians(a), -0.004 * k)
        _blade_antenna(name + ':antenna', bp, 1 if a > 0 else -1, h * k, 0.12 * k, 0.05 * k, M['paint2'], col, root)
    # lights: red left wing tip, green right, white on the tail, red beacons top and bottom
    wing = next((o for o in bodies if o['kind'] == 'wing'), None)
    lens = []
    if wing:
        half = wing['span'] / 2
        xt = wing['x'] + half * math.tan(math.radians(wing.get('sweepDeg', 0))) + wing['tipChord'] * 0.35
        zt = wing['z'] + half * math.tan(math.radians(wing.get('dihedralDeg', 0)))
        tr = wing.get('thickRatio', 0.12) * wing['tipChord']
        lens.append(('nav left', (xt, -half - 0.01 * k, zt), M['lens_red'], (1.0, 0.05, 0.03)))
        lens.append(('nav right', (xt, half + 0.01 * k, zt), M['lens_green'], (0.05, 1.0, 0.25)))
        for sgn in (-1, 1):
            _sphere(name + ':tip fairing', (xt, sgn * (half + 0.004 * k), zt), 1.0, M['paint'], col, root, (0.16 * k, 0.03 * k, tr * 0.45))
    tail = next((o for o in bodies if o['kind'] in ('vtail', 'vfin', 'htail')), None)
    if tail:
        if tail['kind'] == 'vfin':
            tp = (tail['x'] + tail['span'] * math.tan(math.radians(tail.get('sweepDeg', 0))) + tail['tipChord'] * 0.8, tail.get('y', 0), tail['z'] + tail['span'] + 0.02 * k)
            lens.append(('tail light', tp, M['lens_white'], (1, 1, 1)))
        else:
            sp = tail['span'] * (2 * math.cos(math.radians(tail.get('dihedralDeg', 45))) if tail['kind'] == 'vtail' else 1) / 2
            dh = math.tan(math.radians(tail.get('dihedralDeg', 0)))
            for sgn in (-1, 1):
                tp = (tail['x'] + sp * math.tan(math.radians(tail.get('sweepDeg', 0))) + tail['tipChord'] * 0.8, sgn * (sp + 0.01 * k), tail['z'] + sp * dh)
                lens.append(('tail light', tp, M['lens_white'], (1, 1, 1)))
    lens.append(('beacon top', surface_point(fus, 0.56, math.radians(90), 0.012 * k), M['lens_red'], (1.0, 0.04, 0.02)))
    lens.append(('beacon belly', surface_point(fus, 0.52, math.radians(-90), 0.012 * k), M['lens_red'], (1.0, 0.04, 0.02)))
    for nm, loc, mat, colr in lens:
        _sphere(name + ':' + nm, loc, 0.032 * k, mat, col, root, (1.6, 1, 0.8))
        if lights:
            _light(name + ':' + nm + ' glow', 'POINT', loc, 6.0 if 'beacon' in nm else 3.0, colr, root, col, size=0.03)
    # landing lights: two lenses low on the nose, aimed ahead and down
    for a in (-55, -125):
        loc = surface_point(fus, 0.06, math.radians(a), 0.004 * k)
        _sphere(name + ':landing lens', loc, 0.05 * k, M['lens_white'], col, root, (0.5, 1, 1))
        if lights:
            _light(name + ':landing light', 'SPOT', (loc[0] - 0.05, loc[1], loc[2]), 380.0, (0.86, 0.92, 1.0), root, col, size=0.04,
                   aim=(-1.0, 0.0, -0.28), spot=math.radians(34))
    # wordmark on both sides of the rear fuselage, wrapped onto the tapering skin like a painted decal
    t = 0.60
    x, w, h, zc, r = S(t)
    for sgn in (-1, 1):
        cu = bpy.data.curves.new(name + ':wordmark', 'FONT')
        cu.body = 'eVTOL Sizer'
        cu.size = 0.15 * k
        cu.align_x = 'CENTER'
        cu.align_y = 'CENTER'
        cu.resolution_u = 6
        ob = bpy.data.objects.new(name + ':wordmark', cu)
        (col or bpy.context.scene.collection).objects.link(ob)
        cu.materials.append(M['lettering'])
        ob.location = (x, sgn * (w / 2 + 0.05 * k), zc + 0.02 * k)
        ob.rotation_euler = (math.radians(90), 0, 0) if sgn < 0 else (math.radians(90), 0, math.radians(180))
        ob.parent = root
        if fus_ob is not None:
            # text -> mesh, subdivided so it can bend, then projected onto the skin 1.5 mm proud of it
            me = bpy.data.meshes.new_from_object(ob)
            bm = bmesh.new()
            bm.from_mesh(me)
            bmesh.ops.triangulate(bm, faces=bm.faces[:])
            bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=2, use_grid_fill=True)
            bm.to_mesh(me)
            bm.free()
            if not me.materials:
                me.materials.append(M['lettering'])
            mo = bpy.data.objects.new(name + ':wordmark', me)
            (col or bpy.context.scene.collection).objects.link(mo)
            mo.parent = root
            mo.location, mo.rotation_euler = ob.location, ob.rotation_euler
            bpy.data.objects.remove(ob)
            sw = mo.modifiers.new('onto skin', 'SHRINKWRAP')
            sw.target = fus_ob
            sw.wrap_method = 'PROJECT'
            sw.use_project_z = True
            sw.use_negative_direction = True
            sw.use_positive_direction = True
            sw.wrap_mode = 'OUTSIDE_SURFACE'
            sw.offset = 0.0015 * k
    if not lights:
        return
    # cabin: floor, instrument panel with two displays, four seats, a warm cabin light
    def seat(xs, ys, zf):
        for (sx, sy, sz, px, py, pz) in ((0.46, 0.46, 0.11, xs, ys, zf + 0.42), (0.10, 0.44, 0.66, xs + 0.24, ys, zf + 0.80), (0.12, 0.26, 0.12, xs + 0.24, ys, zf + 1.20)):
            bm = bmesh.new()
            bmesh.ops.create_cube(bm, size=1.0)
            for vv in bm.verts:
                vv.co.x *= sx
                vv.co.y *= sy
                vv.co.z *= sz
            me = bpy.data.meshes.new('seat')
            bm.to_mesh(me)
            bm.free()
            ob = bpy.data.objects.new(name + ':seat', me)
            (col or bpy.context.scene.collection).objects.link(ob)
            me.materials.append(M['seat'])
            ob.location = (px, py, pz)
            ob.parent = root
            md = ob.modifiers.new('round', 'BEVEL')
            md.width = 0.03
            md.segments = 3
        v, f = cylinder_between((xs + 0.02, ys, zf), (xs + 0.02, ys, zf + 0.36), 0.035, 12)
        make_obj(name + ':seat post', v, f, None, [M['metal']], angle=40, col=col).parent = root
    x1, w1, h1, zc1, _ = S(0.30)
    zf = zc1 - h1 / 2 + 0.16
    floor = make_obj(name + ':cabin floor', [(S(0.12)[0], -w1 * 0.42, zf), (S(0.47)[0], -w1 * 0.42, zf), (S(0.47)[0], w1 * 0.42, zf), (S(0.12)[0], w1 * 0.42, zf)], [(0, 1, 2, 3)], None, [M['dash']], col=col)
    floor.parent = root
    for xs in (S(0.215)[0], S(0.35)[0]):
        for ys in (-0.26 * w1 / 1.12, 0.26 * w1 / 1.12):
            seat(xs, ys, zf)
    xd, wd, hd, zd, _ = S(0.15)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for vv in bm.verts:
        vv.co.x *= 0.30
        vv.co.y *= wd * 0.8
        vv.co.z *= 0.22
    me = bpy.data.meshes.new('dash')
    bm.to_mesh(me)
    bm.free()
    dash = bpy.data.objects.new(name + ':instrument panel', me)
    (col or bpy.context.scene.collection).objects.link(dash)
    me.materials.append(M['dash'])
    dash.location = (xd + 0.1, 0, zf + 0.78)
    dash.rotation_euler = (0, math.radians(-25), 0)
    dash.parent = root
    for ys in (-0.2 * wd, 0.2 * wd):
        dv = [(0, -0.13, -0.08), (0, 0.13, -0.08), (0, 0.13, 0.08), (0, -0.13, 0.08)]
        disp = make_obj(name + ':display', dv, [(0, 1, 2, 3)], None, [M['display']], col=col, smooth=False)
        disp.location = (xd - 0.055, ys, zf + 0.84)
        disp.rotation_euler = (0, math.radians(-25), 0)
        disp.parent = root
    _light(name + ':cabin light', 'POINT', (S(0.3)[0], 0, zc1 + h1 * 0.3), 9.0, (1.0, 0.78, 0.55), root, col, size=0.25)


def ground_offset(geo):
    """z of the lowest tyre contact point, so the aircraft can be stood on the floor."""
    lows = [b['z'] - b.get('radius', 0.25) for b in geo['bodies'] if b['kind'] == 'wheel']
    return min(lows) if lows else min(b.get('z', 0) for b in geo['bodies'])
