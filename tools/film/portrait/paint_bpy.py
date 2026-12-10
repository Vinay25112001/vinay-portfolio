"""Run inside Blender (its Python has numpy): painterly portrait via two Kuwahara passes."""
import sys
import numpy as np
import bpy
args = sys.argv[sys.argv.index('--') + 1:]
src, dst = args[0], args[1]
im = bpy.data.images.load(src)
w, h = im.size
px = np.empty(w * h * 4, dtype=np.float32)
im.pixels.foreach_get(px)
a = px.reshape(h, w, 4)[..., :3].astype(np.float64)   # linear? Blender gives scene-linear for 8-bit sRGB images
a = np.clip(a, 0, 1) ** (1 / 2.2)                       # back to display values for the filter

def box_mean(a, r):
    p = np.pad(a, ((r, r), (r, r)) + ((0, 0),) * (a.ndim - 2), mode='edge')
    I = np.cumsum(np.cumsum(p, 0), 1)
    I = np.pad(I, ((1, 0), (1, 0)) + ((0, 0),) * (a.ndim - 2))
    n = r + 1
    return (I[n:, n:] - I[:-n, n:] - I[n:, :-n] + I[:-n, :-n]) / (n * n)

def kuwahara(a, r):
    L = a @ np.array([0.299, 0.587, 0.114])
    h, w = L.shape
    mL, mL2, mC = box_mean(L, r), box_mean(L * L, r), box_mean(a, r)
    var = mL2 - mL * mL
    vs, outs = [], []
    for dy, dx in ((0, 0), (0, r), (r, 0), (r, r)):
        vs.append(var[dy:dy + h, dx:dx + w])
        outs.append(mC[dy:dy + h, dx:dx + w])
    k = np.argmin(np.stack(vs), axis=0)
    return np.take_along_axis(np.stack(outs), k[None, ..., None], axis=0)[0]

out = kuwahara(a, 6)
out = kuwahara(out, 3)
# a touch more colour, as oil does
g = out @ np.array([0.299, 0.587, 0.114])
out = np.clip(g[..., None] + (out - g[..., None]) * 1.15, 0, 1)
lin = out ** 2.2
o = bpy.data.images.new('painted', w, h)
rgba = np.concatenate([lin, np.ones((h, w, 1))], axis=2).astype(np.float32).ravel()
o.pixels.foreach_set(rgba)
o.filepath_raw = dst
o.file_format = 'PNG'
o.save()
print('saved', dst, w, h)
