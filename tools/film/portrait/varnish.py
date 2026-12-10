"""The last step of the painted portrait: an aged-varnish grade (a touch warmer), a soft dark vignette
centred a little above the middle, and a hair more contrast. PIL only.

    python3 varnish.py painted.png portrait_painted.png [vignette strength, default 0.6]
"""
import sys

from PIL import Image, ImageEnhance, ImageFilter

p = Image.open(sys.argv[1]).convert('RGB')
w, h = p.size
r, g, b = p.split()
r = r.point(lambda v: min(255, int(v * 1.03 + 3)))
b = b.point(lambda v: int(v * 0.90))
p = Image.merge('RGB', (r, g, b))
grad = Image.radial_gradient('L').resize((int(w * 1.3), int(h * 1.2)), Image.BICUBIC)
canvas = Image.new('L', (w, h), 255)
canvas.paste(grad, ((w - grad.width) // 2, int(h * 0.42) - grad.height // 2))
v = canvas.point(lambda t: int(255 * max(0.0, min(1.0, (t / 255 - 0.5) / 0.5)) ** 1.4)).filter(ImageFilter.GaussianBlur(50))
k = float(sys.argv[3]) if len(sys.argv) > 3 else 0.6
p = Image.composite(Image.new('RGB', (w, h), (20, 15, 11)), p, v.point(lambda t: int(t * k)))
p = ImageEnhance.Contrast(p).enhance(1.04)
p.save(sys.argv[2])
