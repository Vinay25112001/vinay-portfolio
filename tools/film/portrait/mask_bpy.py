"""Run inside Blender: silhouette mask of the sitter by scanning each row in from both sides until the
picture leaves the plain wall (or a mask from sam_mask.py, given last), then a dark classical background
behind him. Writes the composite (still photographic, to be painted) and the mask.

    [GROUND=studio] blender -b -P mask_bpy.py -- photo.png comp.png mask.png [threshold] [sam_mask.png]
"""
import sys
import numpy as np
import bpy
args = sys.argv[sys.argv.index('--') + 1:]
src, dst, mpath = args[0], args[1], args[2]
im = bpy.data.images.load(src)
w, h = im.size
px = np.empty(w * h * 4, dtype=np.float32)
im.pixels.foreach_get(px)
raw = np.clip(px.reshape(h, w, 4)[..., :3].astype(np.float64), 0, 1)[::-1]   # an 8-bit PNG: display values; top-down
a = raw ** (1 / 2.2)             # lifted, which separates the light wall from the shirt better


def box(x, r):
    p = np.pad(x, ((r, r), (r, r)) + ((0, 0),) * (x.ndim - 2), mode='edge')
    I = np.cumsum(np.cumsum(p, 0), 1)
    I = np.pad(I, ((1, 0), (1, 0)) + ((0, 0),) * (x.ndim - 2))
    n = 2 * r + 1
    return (I[n:, n:] - I[:-n, n:] - I[n:, :-n] + I[:-n, :-n]) / (n * n)


ext = args[4] if len(args) > 4 else None
if ext:
    # a mask made elsewhere (sam_mask.py, for a busy background): solid inside, pulled in a few pixels so no
    # bright background fringes the sitter, then feathered
    mi_ = bpy.data.images.load(ext)
    assert tuple(mi_.size) == (w, h), 'the mask must match the photo'
    q = np.empty(w * h * 4, dtype=np.float32)
    mi_.pixels.foreach_get(q)
    v = q.reshape(h, w, 4)[..., 0].astype(np.float64)[::-1]
    m = (v > 0.5).astype(float)
    m = (box(m, 3) > 0.97).astype(float)
    m = box(box(m, 2), 2)
    rows = np.nonzero(m.max(1) > 0.5)[0]
    top = rows[0]
    head = m[top:top + int(0.08 * h)]
    gcx = float((head.sum(0) * np.arange(w)).sum() / head.sum())     # the glow sits behind the head
    gcy = top + 0.07 * h
    print('sitter from', ext, 'cover %.3f' % m.mean(), 'head at %.2f %.2f' % (gcx / w, gcy / h))
else:
    s = box(a, 2)
    B = 50
    bgL = np.median(s[:, 8:B], axis=1)              # (h, 3) wall colour at the left border, per row
    bgR = np.median(s[:, w - B:w - 8], axis=1)
    t = np.linspace(0, 1, w)[None, :, None]
    bg = bgL[:, None, :] * (1 - t) + bgR[:, None, :] * t
    d = np.sqrt(((s - bg) ** 2).sum(-1))
    T = float(args[3]) if len(args) > 3 else 0.075
    # the wall's own shadow beside the sitter is the wall colour, only darker: not the sitter
    lum = s.sum(-1) + 1e-6
    lumbg = bg.sum(-1) + 1e-6
    cos = (s * bg).sum(-1) / (np.linalg.norm(s, axis=-1) * np.linalg.norm(bg, axis=-1) + 1e-9)
    shadow = (cos > 0.9985) & (lum / lumbg > 0.55) & (lum / lumbg < 0.985)
    fg = (d > T) & ~shadow
    run = 5
    L = np.full(h, -1)
    R = np.full(h, -1)
    for y in range(h):
        row = fg[y]
        c = np.convolve(row.astype(int), np.ones(run, int), 'valid') >= run
        idx = np.nonzero(c)[0]
        if len(idx):
            L[y], R[y] = idx[0], idx[-1] + run - 1
    # smooth the outline over rows (median of 15) to drop single-row spikes
    def med(v, k=15):
        out = v.copy()
        for y in range(h):
            win = v[max(0, y - k // 2):y + k // 2 + 1]
            win = win[win >= 0]
            out[y] = int(np.median(win)) if len(win) and v[y] >= 0 else -1
        return out
    L, R = med(L), med(R)
    # below the shoulders the outline changes slowly: a long window that leans inwards drops the jags where
    # the wall's shading reads as the sitter for a few dozen rows
    def lean(v, q, k=61, y0=int(0.30 * h)):
        out = v.copy()
        for y in range(y0, h):
            if v[y] < 0:
                continue
            win = v[max(y0, y - k // 2):y + k // 2 + 1]
            win = win[win >= 0]
            out[y] = int(np.percentile(win, q))
        return out
    L, R = lean(L, 70), lean(R, 30)
    # and a moving average, so the outline runs as a smooth line instead of steps
    def ease(v, k=41, y0=int(0.30 * h)):
        out = v.copy()
        for y in range(y0, h):
            if v[y] < 0:
                continue
            win = v[max(y0, y - k // 2):y + k // 2 + 1]
            win = win[win >= 0]
            out[y] = int(round(win.mean()))
        return out
    L, R = ease(L), ease(R)
    m = np.zeros((h, w))
    xs = np.arange(w)
    for y in range(h):
        if L[y] >= 0:
            m[y] = (xs >= L[y]) & (xs <= R[y])
    # gaps inside the outline that are plainly wall (between arm and body): open them, but only large ones
    m = (box(m, 4) > 0.97).astype(float)            # pull the edge in a few pixels: no wall fringe
    m = box(box(m, 2), 2)                           # feather
    print('rows with the sitter', int((L >= 0).sum()), 'of', h)
    gcx, gcy = 0.42 * w, 0.24 * h
# a dark classical ground: warm umber, a soft glow behind the head and the light side, darker corners
yy, xx = np.mgrid[0:h, 0:w]
cx, cy = gcx, gcy
r = np.sqrt(((xx - cx) / (0.75 * w)) ** 2 + ((yy - cy) / (0.85 * h)) ** 2)
glow = np.clip(1 - r, 0, 1) ** 1.6
rng = np.random.default_rng(7)
noise = np.zeros((h, w))
for sc, amp in ((96, 0.55), (40, 0.3), (14, 0.15)):
    n = rng.standard_normal((h // sc + 3, w // sc + 3))
    n = np.kron(n, np.ones((sc, sc)))[:h, :w]
    noise += amp * box(n, sc // 2)
noise = noise / (np.abs(noise).max() + 1e-9)
import os
if os.environ.get('GROUND') == 'studio':
    # a modern studio backdrop: cool grey-blue at the edges, warm light behind the head
    dark = np.array([0.26, 0.29, 0.34])
    warm = np.array([0.64, 0.60, 0.54])
else:
    dark = np.array([0.075, 0.058, 0.045])      # the classical umber ground
    warm = np.array([0.33, 0.25, 0.17])
ground = dark + (warm - dark) * glow[..., None]
ground *= (1 + 0.16 * noise)[..., None]
ground = np.clip(ground, 0, 1)
out = raw * m[..., None] + ground * (1 - m[..., None])
# write (display values, bottom-up)
o = np.ones((h, w, 4))
o[..., :3] = np.clip(out, 0, 1)
img = bpy.data.images.new('comp', w, h, alpha=False)
img.pixels.foreach_set(o[::-1].astype(np.float32).ravel())
img.filepath_raw = dst
img.file_format = 'PNG'
img.save()
mm = np.ones((h, w, 4))
mm[..., :3] = m[..., None]
mi = bpy.data.images.new('mask', w, h, alpha=False)
mi.pixels.foreach_set(mm[::-1].astype(np.float32).ravel())
mi.filepath_raw = mpath
mi.file_format = 'PNG'
mi.save()
