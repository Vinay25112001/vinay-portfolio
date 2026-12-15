"""The hangar film for vinayreddy.me: one camera move through a hangar at night, stopping at each project.

Run headless (Blender 5.3):
  blender -b --factory-startup -P tools/film/build_scene.py -- --work <film dir> --geo <geometry dir> [--save scene.blend]
          [--still FRAME --res 960 --samples 48 --out look.png] [--device CPU|OPTIX]

<film dir> holds tex/ (Poly Haven CC0 textures) and img/ (paper pages and screenshots that appear on the props).
<geometry dir> holds the JSON written by tools/film/export-geometry.mjs (eVTOL Sizer's own geometry).
Stations and their frames are in STATIONS below; the web page reads the same numbers from film.json.
"""
import json
import math
import os
import sys

import bpy
import bmesh
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aircraft  # noqa: E402

ARGS = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []


def arg(name, default=None):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else default


WORK = arg('--work')
GEO = arg('--geo')
LIGHT = arg('--light', 'night')    # 'morning': the light-mode film (sunrise through glass doors and high windows)
assert LIGHT in ('night', 'morning'), LIGHT
SUN_ELEV = float(os.environ.get('SUN_ELEV', '28.0'))   # streams in through the doors over the camera and through the skylights onto the table
SUN_AZ = float(os.environ.get('SUN_AZ', '75.0'))      # degrees from +x towards +y (the doors are at +y)
# the portrait side of the wall: 'modern' = navy wall, a clean gilt frame, a light studio ground in the
# painting, a soft wash, no plaque (reads as a living sitter); 'classic' = the first version (oxblood,
# carved frame, brass plaque: it read as a memorial)
PORTRAIT_STYLE = os.environ.get('PORTRAIT_STYLE', 'modern')
# the title over the certificates: halo-lit brushed-gold letters in the site's heading face ('' = none)
WALL_TITLE = os.environ.get('WALL_TITLE', '')
DAY_TITLE_RGB, DAY_TITLE_ROUGH = '0.86,0.32,0.0', '0.40'      # the morning film's gold (chosen by a look test)
TEX = os.path.join(WORK, 'tex')
IMG = os.path.join(WORK, 'img')

FPS = 24
BENCH_Z = 0.92          # top of the bench
SCREEN_GLOW = float(os.environ.get('SCREEN_GLOW', '0.85'))  # emission of the laptop, monitor and tablet screens
# The work stands on one round walnut table. A free-standing gallery wall runs across its middle: the
# front face holds the certificates and papers, the back face the portrait. The seven project stations
# stand on the front half, around the rim, so the back face stays hidden until the last move.
TABLE_C = (7.0, -3.0)      # centre of the table on the floor (x, y)
TABLE_R = 3.1              # radius of the table top
STATION_R = 2.45           # stations stand on this circle
STATION_ANG = [math.radians(-160 + i * 140 / 6) for i in range(7)]   # left end of the front half to the right end
STATION_OX = -0.20         # each station's props are laid out from x = -0.2 to +0.7: centre them on the radius
WALL_W, WALL_T, WALL_TOP = 4.2, 0.16, 3.15
LIGHT_RING_Z = 3.45
# frame at which the camera rests at each stop: hero, seven stations, the certificate wall, the portrait
STOPS = [0, 192, 300, 408, 516, 624, 732, 840, 960, 1110]
AIRCRAFT_AT = (3.2, 10.8)  # nose position on the floor (x, y)
CERT_FRAMES = []           # (id, centre (x, y, z), width, height) of every frame on the wall, for the page's hotspots
DWELL = set()              # extra frames held still next to a stop (see build_camera)

bpy.ops.wm.read_factory_settings(use_empty=True)
SC = bpy.context.scene


# =============================================================== materials
def principled(name, base=(0.8, 0.8, 0.8), rough=0.5, metal=0.0, coat=0.0, coat_rough=0.03,
               sss=0.0, spec=0.5, aniso=0.0, emit=None, emit_strength=0.0, sheen=0.0, alpha=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = (*base, 1)
    b.inputs['Roughness'].default_value = rough
    b.inputs['Metallic'].default_value = metal
    b.inputs['Coat Weight'].default_value = coat
    b.inputs['Coat Roughness'].default_value = coat_rough
    b.inputs['Subsurface Weight'].default_value = sss
    b.inputs['Specular IOR Level'].default_value = spec
    b.inputs['Anisotropic'].default_value = aniso
    b.inputs['Sheen Weight'].default_value = sheen
    b.inputs['Alpha'].default_value = alpha
    if emit:
        b.inputs['Emission Color'].default_value = (*emit, 1)
        b.inputs['Emission Strength'].default_value = emit_strength
    return m


def node(nt, kind, loc=(0, 0), **inputs):
    n = nt.nodes.new(kind)
    n.location = loc
    for k, v in inputs.items():
        n.inputs[k].default_value = v
    return n


def textured(name, stem, scale=1.0, rough_mul=1.0, rough_add=0.0, normal=1.0, tint=(1, 1, 1), coords='Object', metal=0.0, coat=0.0):
    """Poly Haven PBR set (diff, rough, nor_gl) mapped in object space (metres), no UVs needed."""
    m = principled(name, metal=metal, coat=coat)
    nt = m.node_tree
    b = nt.nodes['Principled BSDF']
    tc = node(nt, 'ShaderNodeTexCoord', (-1200, 0))
    mp = node(nt, 'ShaderNodeMapping', (-1000, 0))
    mp.inputs['Scale'].default_value = (1 / scale, 1 / scale, 1 / scale)
    nt.links.new(tc.outputs[coords], mp.inputs['Vector'])

    def img(suffix, colour, y):
        t = nt.nodes.new('ShaderNodeTexImage')
        t.location = (-750, y)
        t.image = bpy.data.images.load(os.path.join(TEX, f'{stem}_{suffix}_2k.jpg'), check_existing=True)
        t.image.colorspace_settings.name = 'sRGB' if colour else 'Non-Color'
        t.projection = 'BOX'
        t.projection_blend = 0.2
        nt.links.new(mp.outputs['Vector'], t.inputs['Vector'])
        return t
    d = img('diff', True, 300)
    mix = node(nt, 'ShaderNodeMix', (-400, 300))
    mix.data_type = 'RGBA'
    mix.blend_type = 'MULTIPLY'
    mix.inputs['Factor'].default_value = 1.0
    nt.links.new(d.outputs['Color'], mix.inputs[6])
    mix.inputs[7].default_value = (*tint, 1)
    nt.links.new(mix.outputs[2], b.inputs['Base Color'])
    r = img('rough', False, 0)
    mr = node(nt, 'ShaderNodeMath', (-400, 0))
    mr.operation = 'MULTIPLY_ADD'
    mr.inputs[1].default_value = rough_mul
    mr.inputs[2].default_value = rough_add
    nt.links.new(r.outputs['Color'], mr.inputs[0])
    nt.links.new(mr.outputs[0], b.inputs['Roughness'])
    n = img('nor_gl', False, -300)
    nm = node(nt, 'ShaderNodeNormalMap', (-400, -300))
    nm.inputs['Strength'].default_value = normal
    nt.links.new(n.outputs['Color'], nm.inputs['Color'])
    nt.links.new(nm.outputs['Normal'], b.inputs['Normal'])
    return m


def image_material(name, path, emission=0.0, rough=0.6, sss=0.0, gloss_over=False, dim=1.0):
    """Paper print (emission 0) or a lit screen (emission > 0) carrying a real image."""
    m = principled(name, rough=rough, sss=sss)
    nt = m.node_tree
    b = nt.nodes['Principled BSDF']
    t = nt.nodes.new('ShaderNodeTexImage')
    t.location = (-500, 0)
    t.image = bpy.data.images.load(path, check_existing=True)
    t.interpolation = 'Linear' if emission > 0 else 'Cubic'
    t.extension = 'CLIP'
    if emission > 0:
        # a lit panel: the picture glows at about paper-white under the bench lamps, under a thin
        # anti-glare glass (low specular, slightly rough) so lamp reflections never wash the text out
        b.inputs['Base Color'].default_value = (0.0, 0.0, 0.0, 1)
        nt.links.new(t.outputs['Color'], b.inputs['Emission Color'])
        b.inputs['Emission Strength'].default_value = emission
        b.inputs['Roughness'].default_value = 0.22 if gloss_over else rough
        b.inputs['Specular IOR Level'].default_value = 0.18 if gloss_over else 0.5
        b.inputs['Coat Weight'].default_value = 0.12 if gloss_over else 0.0
        b.inputs['Coat Roughness'].default_value = 0.12
    else:
        if dim != 1.0:
            mul = node(nt, 'ShaderNodeMix', (-250, 0))
            mul.data_type = 'RGBA'
            mul.blend_type = 'MULTIPLY'
            mul.inputs['Factor'].default_value = 1.0
            nt.links.new(t.outputs['Color'], mul.inputs[6])
            mul.inputs[7].default_value = (dim, dim, dim, 1)
            nt.links.new(mul.outputs[2], b.inputs['Base Color'])
        else:
            nt.links.new(t.outputs['Color'], b.inputs['Base Color'])
    return m


def corrugated(name, base, period=0.16, depth=0.35):
    m = principled(name, base=base, rough=0.48, metal=0.65)
    nt = m.node_tree
    b = nt.nodes['Principled BSDF']
    tc = node(nt, 'ShaderNodeTexCoord', (-900, 0))
    w = nt.nodes.new('ShaderNodeTexWave')
    w.location = (-650, 0)
    w.wave_type = 'BANDS'
    w.bands_direction = 'X'
    w.wave_profile = 'SIN'
    w.inputs['Scale'].default_value = 1 / period
    nt.links.new(tc.outputs['Object'], w.inputs['Vector'])
    bump = node(nt, 'ShaderNodeBump', (-300, 0))
    bump.inputs['Strength'].default_value = depth
    nt.links.new(w.outputs['Fac'], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], b.inputs['Normal'])
    return m


def felt(name, base):
    m = principled(name, base=base, rough=0.95, sheen=0.4)
    nt = m.node_tree
    b = nt.nodes['Principled BSDF']
    nz = nt.nodes.new('ShaderNodeTexNoise')
    nz.inputs['Scale'].default_value = 900.0
    bump = node(nt, 'ShaderNodeBump', (-300, 0))
    bump.inputs['Strength'].default_value = 0.15
    nt.links.new(nz.outputs['Fac'], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], b.inputs['Normal'])
    return m


def gilt(name):
    """Water gilding: warm gold, a little uneven, darker and browner down in the recesses (ambient
    occlusion), brightest on the raised edges where it has been burnished."""
    m = principled(name, (1.0, 0.77, 0.38), 0.26, metal=1.0)
    nt = m.node_tree
    b = nt.nodes['Principled BSDF']
    ao = node(nt, 'ShaderNodeAmbientOcclusion', (-900, 200))
    ao.inputs['Distance'].default_value = 0.02
    ramp = node(nt, 'ShaderNodeValToRGB', (-650, 200))
    ramp.color_ramp.elements[0].position = 0.25
    ramp.color_ramp.elements[0].color = (0.42, 0.26, 0.10, 1)
    ramp.color_ramp.elements[1].position = 0.95
    ramp.color_ramp.elements[1].color = (1.0, 0.78, 0.40, 1)
    nt.links.new(ao.outputs['AO'], ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], b.inputs['Base Color'])
    nz = node(nt, 'ShaderNodeTexNoise', (-900, -150))
    nz.inputs['Scale'].default_value = 60.0
    mr = node(nt, 'ShaderNodeMapRange', (-650, -150))
    mr.inputs['To Min'].default_value = 0.18
    mr.inputs['To Max'].default_value = 0.36
    nt.links.new(nz.outputs['Fac'], mr.inputs['Value'])
    nt.links.new(mr.outputs['Result'], b.inputs['Roughness'])
    return m


def painting_material(path):
    """Oil on canvas under varnish: the picture, a faint canvas weave, impasto bump from its own
    brightness, a thin glossy coat."""
    m = principled('painting', rough=0.5, coat=0.4, coat_rough=0.22)
    nt = m.node_tree
    b = nt.nodes['Principled BSDF']
    t = nt.nodes.new('ShaderNodeTexImage')
    t.location = (-700, 200)
    t.image = bpy.data.images.load(path, check_existing=True)
    t.interpolation = 'Cubic'
    t.extension = 'CLIP'
    nt.links.new(t.outputs['Color'], b.inputs['Base Color'])
    tc = node(nt, 'ShaderNodeTexCoord', (-1100, -200))
    weaves = []
    for k, d in enumerate(('X', 'Y')):
        w = nt.nodes.new('ShaderNodeTexWave')
        w.location = (-850, -150 - 200 * k)
        w.wave_type, w.bands_direction = 'BANDS', d
        w.inputs['Scale'].default_value = 900.0
        nt.links.new(tc.outputs['Object'], w.inputs['Vector'])
        weaves.append(w)
    add = node(nt, 'ShaderNodeMath', (-600, -250))
    add.operation = 'ADD'
    nt.links.new(weaves[0].outputs['Fac'], add.inputs[0])
    nt.links.new(weaves[1].outputs['Fac'], add.inputs[1])
    weave = node(nt, 'ShaderNodeBump', (-400, -250))
    weave.inputs['Strength'].default_value = 0.05
    nt.links.new(add.outputs[0], weave.inputs['Height'])
    imp = node(nt, 'ShaderNodeBump', (-200, -100))
    imp.inputs['Strength'].default_value = 0.08
    imp.inputs['Distance'].default_value = 0.002
    nt.links.new(t.outputs['Color'], imp.inputs['Height'])
    nt.links.new(weave.outputs['Normal'], imp.inputs['Normal'])
    nt.links.new(imp.outputs['Normal'], b.inputs['Normal'])
    return m


MAT = {}


def make_morning_materials():
    MAT['door_glass'] = thin_glass('door glass')
    MAT['steel_frame'] = principled('steel frame', (0.06, 0.065, 0.07), 0.38, metal=0.9)


def make_materials():
    M = MAT
    M['concrete'] = textured('concrete', 'concrete_floor_02', scale=2.6, rough_mul=0.6, rough_add=0.22, normal=0.6, tint=(0.30, 0.32, 0.35))
    M['wood'] = textured('wood', 'wood_table_001', scale=1.3, rough_mul=0.5, rough_add=0.3, normal=0.5, tint=(0.80, 0.74, 0.70), coat=0.0)
    M['paint'] = principled('paint white', (0.80, 0.81, 0.82), 0.28, coat=1.0, coat_rough=0.02)
    M['paint2'] = principled('paint grey', (0.42, 0.44, 0.47), 0.32, coat=1.0, coat_rough=0.02)
    M['glass'] = principled('canopy', (0.006, 0.008, 0.011), 0.04, coat=1.0, spec=0.7)
    M['carbon'] = principled('carbon', (0.018, 0.018, 0.02), 0.32, coat=0.6, coat_rough=0.05, aniso=0.4)
    M['motor'] = principled('motor', (0.06, 0.06, 0.065), 0.38, metal=0.85)
    M['metal'] = principled('steel', (0.55, 0.56, 0.58), 0.3, metal=1.0)
    M['rubber'] = principled('rubber', (0.018, 0.018, 0.018), 0.78)
    M['hubcap'] = principled('hubcap', (0.74, 0.75, 0.77), 0.22, coat=1.0)
    M['resin'] = principled('resin', (0.86, 0.86, 0.84), 0.48, sss=0.12)
    M['resin_dark'] = principled('resin grey', (0.30, 0.31, 0.33), 0.5)
    M['acrylic'] = principled('black acrylic', (0.004, 0.004, 0.005), 0.05, coat=1.0)
    M['chrome'] = principled('chrome', (0.9, 0.9, 0.9), 0.08, metal=1.0)
    M['powder'] = principled('powder coat', (0.02, 0.021, 0.023), 0.5)
    M['beam'] = principled('hangar steel', (0.10, 0.12, 0.14), 0.55, metal=0.3)
    M['wall'] = corrugated('hangar wall', (0.12, 0.14, 0.17))
    M['door'] = corrugated('hangar door', (0.20, 0.22, 0.25), period=0.3, depth=0.25)
    M['shade_out'] = principled('lamp enamel', (0.015, 0.045, 0.038), 0.22, coat=1.0)
    M['shade_in'] = principled('lamp inside', (0.85, 0.84, 0.8), 0.35)
    M['bulb'] = principled('bulb', (1, 1, 1), 0.2, emit=(1.0, 0.72, 0.42), emit_strength=12)
    M['cable'] = principled('cable', (0.01, 0.01, 0.01), 0.5)
    M['yellow'] = principled('floor paint', (0.62, 0.45, 0.04), 0.5)
    M['alu'] = principled('aluminium', (0.72, 0.73, 0.75), 0.3, metal=1.0, aniso=0.5)
    M['alu_dark'] = principled('space grey', (0.16, 0.165, 0.175), 0.32, metal=1.0)
    M['keys'] = principled('keys', (0.012, 0.012, 0.013), 0.55)
    M['bezel'] = principled('bezel', (0.004, 0.004, 0.005), 0.08, coat=1.0)
    M['plastic_black'] = principled('plastic black', (0.015, 0.015, 0.016), 0.45)
    M['nickel'] = principled('nickel strip', (0.72, 0.7, 0.66), 0.22, metal=1.0)
    M['cell'] = principled('cell wrap', (0.02, 0.10, 0.13), 0.25, coat=0.8)
    M['red_wire'] = principled('silicone red', (0.42, 0.015, 0.012), 0.42)
    M['black_wire'] = principled('silicone black', (0.012, 0.012, 0.013), 0.45)
    M['xt'] = principled('connector yellow', (0.75, 0.52, 0.03), 0.45)
    M['pcb'] = principled('pcb', (0.015, 0.16, 0.07), 0.3, coat=0.6)
    M['chip'] = principled('ic', (0.02, 0.02, 0.022), 0.4)
    M['shrink_blue'] = principled('heat shrink', (0.02, 0.08, 0.32), 0.38)
    M['lipo'] = principled('lipo wrap', (0.03, 0.03, 0.035), 0.3, coat=0.5)
    M['duct_red'] = principled('duct red', (0.48, 0.02, 0.02), 0.25, coat=1.0)
    M['plastic_white'] = principled('plastic white', (0.82, 0.82, 0.8), 0.3, coat=0.5)
    M['foam'] = principled('mic foam', (0.02, 0.02, 0.02), 0.95, sheen=0.5)
    M['leather'] = principled('leather', (0.02, 0.02, 0.022), 0.5, sheen=0.2)
    M['mug'] = principled('mug', (0.07, 0.11, 0.2), 0.2, coat=1.0)
    M['white_lettering'] = principled('lettering', (0.9, 0.9, 0.9), 0.4)
    M['pencil'] = principled('pencil', (0.6, 0.42, 0.04), 0.4, coat=0.5)
    M['sky_glow'] = principled('runway light', (0, 0, 0), 0.5, emit=(0.25, 0.45, 1.0), emit_strength=60)
    M['amber_glow'] = principled('apron light', (0, 0, 0), 0.5, emit=(1.0, 0.55, 0.2), emit_strength=40)
    M['highbay'] = principled('high bay', (0, 0, 0), 0.5, emit=(0.95, 0.88, 0.8), emit_strength=18)
    M['paper'] = principled('paper', (0.82, 0.82, 0.8), 0.7, sss=0.05)
    M['felt'] = felt('felt panel', (0.030, 0.034, 0.040))
    M['royal_felt'] = (felt('royal felt', (0.012, 0.020, 0.046)) if PORTRAIT_STYLE == 'modern'      # deep navy
                       else felt('royal felt', (0.070, 0.009, 0.013)))                               # deep oxblood
    if PORTRAIT_STYLE == 'modern':
        # a white sheen turned the navy pale at grazing angles on the way in: a navy sheen, and less of it
        fb = M['royal_felt'].node_tree.nodes['Principled BSDF']
        fb.inputs['Sheen Weight'].default_value = 0.2
        fb.inputs['Sheen Tint'].default_value = (0.10, 0.16, 0.34, 1)
    M['mat_board'] = principled('mat board', (0.86, 0.85, 0.81), 0.9)
    M['frame_black'] = principled('frame black', (0.018, 0.018, 0.020), 0.35, coat=0.35, coat_rough=0.12)
    M['gold'] = gilt('gilt')
    M['brass'] = principled('brass', (0.86, 0.64, 0.33), 0.22, metal=1.0)
    M['bronze'] = principled('bronze', (0.34, 0.22, 0.13), 0.34, metal=1.0)
    M['engraved'] = principled('enamel black', (0.025, 0.020, 0.016), 0.45)
    M['pin'] = principled('pin', (0.55, 0.04, 0.03), 0.25, coat=1.0)
    M['book_blue'] = principled('book blue', (0.03, 0.06, 0.13), 0.55)
    M['book_grey'] = principled('book grey', (0.12, 0.12, 0.12), 0.6)
    M['book_red'] = principled('book red', (0.22, 0.03, 0.03), 0.55)
    M['pages'] = principled('page edges', (0.75, 0.72, 0.64), 0.8)
    M['meter'] = principled('meter holster', (0.75, 0.50, 0.03), 0.6)
    M['handle'] = principled('screwdriver handle', (0.45, 0.03, 0.02), 0.2, coat=1.0)



# =============================================================== aircraft skins
class Graph:
    """Shader maths on the mesh attributes written by aircraft.py (t, ca, sa on the fuselage; cf, sf on the
    lifting surfaces), so windows, seams and livery follow each sized aircraft, at full size or 1:90."""

    def __init__(self, m):
        self.nt = m.node_tree

    def attr(self, name):
        n = self.nt.nodes.new('ShaderNodeAttribute')
        n.attribute_name = name
        n.attribute_type = 'GEOMETRY'
        return n.outputs['Fac']

    def m(self, op, a, b=None, clamp=False):
        n = self.nt.nodes.new('ShaderNodeMath')
        n.operation = op
        n.use_clamp = clamp
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                self.nt.links.new(v, n.inputs[i])
        return n.outputs[0]

    def ss(self, x, lo, hi):
        n = self.nt.nodes.new('ShaderNodeMapRange')
        n.interpolation_type = 'SMOOTHSTEP'
        n.inputs['From Min'].default_value = lo
        n.inputs['From Max'].default_value = hi
        self.nt.links.new(x, n.inputs['Value'])
        return n.outputs['Result']

    def inv(self, x):
        return self.m('SUBTRACT', 1.0, x)

    def mul(self, a, b):
        return self.m('MULTIPLY', a, b)

    def line(self, x, c, w):
        """1 on x == c, fading to 0 at |x - c| = w: a panel seam."""
        return self.inv(self.ss(self.m('ABSOLUTE', self.m('SUBTRACT', x, c)), w * 0.35, w))

    def band(self, x, lo, hi, soft):
        return self.mul(self.ss(x, lo - soft, lo + soft), self.inv(self.ss(x, hi - soft, hi + soft)))

    def rrect(self, u, v, uc, vc, hu, hv, p=4.0):
        """Superellipse distance: < 1 inside a rounded rectangle centred on (uc, vc)."""
        du = self.m('POWER', self.m('DIVIDE', self.m('ABSOLUTE', self.m('SUBTRACT', u, uc)), hu), p)
        dv = self.m('POWER', self.m('DIVIDE', self.m('ABSOLUTE', self.m('SUBTRACT', v, vc)), hv), p)
        return self.m('ADD', du, dv)

    def mx(self, items):
        out = items[0]
        for it in items[1:]:
            out = self.m('MAXIMUM', out, it)
        return out

    def rgb_mix(self, fac, a, b):
        n = self.nt.nodes.new('ShaderNodeMix')
        n.data_type = 'RGBA'
        self.nt.links.new(fac, n.inputs['Factor'])
        for idx, c in ((6, a), (7, b)):
            if isinstance(c, tuple):
                n.inputs[idx].default_value = (*c, 1)
            else:
                self.nt.links.new(c, n.inputs[idx])
        return n.outputs[2]

    def seams_to(self, bsdf, base_rgb, seams, depth=0.6):
        dark = self.rgb_mix(self.mul(seams, 0.6), base_rgb, (0.03, 0.03, 0.035))
        self.nt.links.new(dark, bsdf.inputs['Base Color'])
        bump = self.nt.nodes.new('ShaderNodeBump')
        bump.invert = True
        bump.inputs['Strength'].default_value = depth
        bump.inputs['Distance'].default_value = 0.002
        self.nt.links.new(seams, bump.inputs['Height'])
        self.nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])


def fuselage_skin(name, paint, see_through, navy=(0.030, 0.050, 0.115), amber=(0.80, 0.46, 0.08)):
    """Paint with a windscreen, three cabin windows a side, a door, frame seams, a belly seam and a navy
    band with an amber pinstripe. see_through: real glass into a lit cabin (full size); else smoked resin."""
    m = principled(name, paint, 0.28, coat=1.0, coat_rough=0.02)
    nt = m.node_tree
    b = nt.nodes['Principled BSDF']
    out = nt.nodes['Material Output']
    G = Graph(m)
    t, ca, sa = G.attr('t'), G.attr('ca'), G.attr('sa')
    aca = G.m('ABSOLUTE', ca)
    ws = G.mul(G.band(t, 0.080, 0.160, 0.003), G.mul(G.ss(sa, 0.07, 0.12), G.inv(G.ss(aca, 0.93, 0.96))))
    wins = [G.inv(G.ss(G.rrect(t, sa, tc, 0.40, 0.030, 0.24), 0.82, 1.0)) for tc in (0.215, 0.300, 0.385)]
    glass = G.mx([ws] + wins)
    frames = [G.line(t, c, 0.0010) for c in (0.07, 0.172, 0.47, 0.56, 0.70, 0.84)]
    door = G.line(G.rrect(t, sa, 0.300, 0.10, 0.052, 0.66), 1.0, 0.07)
    belly = G.mul(G.line(sa, -0.62, 0.012), G.band(t, 0.12, 0.88, 0.01))
    surround = G.mx([G.line(G.rrect(t, sa, tc, 0.40, 0.030, 0.24), 1.0, 0.10) for tc in (0.215, 0.385)])
    seams = G.mul(G.mx(frames + [door, belly, surround]), G.inv(glass))
    stripe = G.mul(G.band(sa, -0.27, -0.13, 0.006), G.band(t, 0.13, 0.985, 0.003))
    pin = G.mul(G.band(sa, -0.335, -0.305, 0.004), G.band(t, 0.16, 0.97, 0.003))
    livery = G.rgb_mix(pin, G.rgb_mix(stripe, paint, navy), amber)
    G.seams_to(b, livery, seams)
    if see_through:
        lw = nt.nodes.new('ShaderNodeLayerWeight')
        lw.inputs['Blend'].default_value = 0.12
        tr = nt.nodes.new('ShaderNodeBsdfTransparent')
        tr.inputs['Color'].default_value = (0.30, 0.34, 0.38, 1)
        gl = nt.nodes.new('ShaderNodeBsdfGlossy')
        gl.inputs['Roughness'].default_value = 0.015
        gs = nt.nodes.new('ShaderNodeMixShader')
        nt.links.new(lw.outputs['Fresnel'], gs.inputs[0])
        nt.links.new(tr.outputs[0], gs.inputs[1])
        nt.links.new(gl.outputs[0], gs.inputs[2])
        glass_out = gs.outputs[0]
    else:
        gp = nt.nodes.new('ShaderNodeBsdfPrincipled')
        gp.inputs['Base Color'].default_value = (0.006, 0.008, 0.011, 1)
        gp.inputs['Roughness'].default_value = 0.05
        gp.inputs['Coat Weight'].default_value = 1.0
        glass_out = gp.outputs[0]
    mix = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(glass, mix.inputs[0])
    nt.links.new(b.outputs[0], mix.inputs[1])
    nt.links.new(glass_out, mix.inputs[2])
    # seen from inside the cabin the skin is a dark trim, except where it is glass
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    inner = nt.nodes.new('ShaderNodeBsdfPrincipled')
    inner.inputs['Base Color'].default_value = (0.045, 0.045, 0.05, 1)
    inner.inputs['Roughness'].default_value = 0.7
    mix2 = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(G.mul(geo.outputs['Backfacing'], G.inv(glass)), mix2.inputs[0])
    nt.links.new(mix.outputs[0], mix2.inputs[1])
    nt.links.new(inner.outputs[0], mix2.inputs[2])
    nt.links.new(mix2.outputs[0], out.inputs['Surface'])
    return m


def surface_skin(name, paint, controls, spar=0.14):
    """Lifting-surface paint with the hinge seams of its flaps, ailerons or ruddervators:
    controls = [(span fraction from, to, hinge chord fraction)]."""
    m = principled(name, paint, 0.28, coat=1.0, coat_rough=0.02)
    b = m.node_tree.nodes['Principled BSDF']
    G = Graph(m)
    cf, sf = G.attr('cf'), G.attr('sf')
    items = [G.mul(G.line(cf, spar, 0.003), 0.5)]
    for e0, e1, hc in controls:
        items.append(G.mul(G.line(cf, hc, 0.004), G.band(sf, e0, e1, 0.001)))
        for e in (e0, e1):
            items.append(G.mul(G.line(sf, e, 0.0014), G.ss(cf, hc - 0.004, hc)))
    G.seams_to(b, paint, G.mx(items))
    return m


def aircraft_materials(base, geo, key, full_size):
    """Materials for one sized aircraft: base dict + skins cut to its own controls, lenses, cabin."""
    M = dict(base)
    paint = (0.80, 0.81, 0.82) if full_size else (0.86, 0.86, 0.84)
    ctr = sorted({(round(b['eta0'], 4), round(b['eta1'], 4), round(1 - b['chordFrac'], 4))
                  for b in geo['bodies'] if b['kind'] == 'control' and b.get('surface') == 'wing'})
    M['skin'] = fuselage_skin(f'{key} skin', paint, see_through=full_size)
    M['wingskin'] = surface_skin(f'{key} wing', paint, ctr or [(0.55, 0.95, 0.72)])
    M['tailskin'] = surface_skin(f'{key} tail', paint, [(0.08, 0.92, 0.70)])
    lit = 1.0 if full_size else 0.0
    M['lens_red'] = principled(f'{key} lens red', (0.5, 0.02, 0.02), 0.1, coat=1.0, emit=(1.0, 0.05, 0.03), emit_strength=30 * lit)
    M['lens_green'] = principled(f'{key} lens green', (0.02, 0.4, 0.1), 0.1, coat=1.0, emit=(0.1, 1.0, 0.3), emit_strength=30 * lit)
    M['lens_white'] = principled(f'{key} lens white', (0.8, 0.8, 0.8), 0.05, coat=1.0, emit=(0.9, 0.95, 1.0), emit_strength=12 * lit)
    M['seat'] = principled('seat leather', (0.035, 0.035, 0.04), 0.55, sheen=0.3)
    M['dash'] = principled('cabin trim', (0.02, 0.02, 0.022), 0.6)
    M['display'] = principled('cockpit display', (0, 0, 0), 0.2, emit=(0.35, 0.62, 1.0), emit_strength=2.5)
    M['lettering'] = principled('wordmark', (0.035, 0.055, 0.12), 0.35, coat=1.0)
    M['chrome'] = MAT['chrome']
    return M


# =============================================================== geometry helpers
def link(ob, parent=None):
    if ob.name not in SC.collection.objects:
        SC.collection.objects.link(ob)
    if parent:
        ob.parent = parent
    return ob


def empty(name, loc=(0, 0, 0), rot=(0, 0, 0), parent=None):
    e = bpy.data.objects.new(name, None)
    e.location = loc
    e.rotation_euler = rot
    return link(e, parent)


def finish(ob, mat=None, bevel=0.0, segs=3, smooth=True, angle=40, parent=None):
    if mat:
        ob.data.materials.clear()
        ob.data.materials.append(mat)
    if smooth:
        ob.data.polygons.foreach_set('use_smooth', [True] * len(ob.data.polygons))
        aircraft.smooth_by_angle(ob, angle)
    if bevel > 0:
        md = ob.modifiers.new('bevel', 'BEVEL')
        md.width = bevel
        md.segments = segs
        md.limit_method = 'ANGLE'
        md.harden_normals = False
    if parent:
        ob.parent = parent
    return ob


def box(name, size, loc, mat, bevel=0.0, segs=3, rot=(0, 0, 0), parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot)
    ob = bpy.context.object
    ob.name = name
    ob.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return finish(ob, mat, bevel, segs, smooth=bevel > 0, parent=parent)


def cyl(name, r, h, loc, mat, seg=48, rot=(0, 0, 0), bevel=0.0, parent=None, r2=None):
    if r2 is None:
        bpy.ops.mesh.primitive_cylinder_add(vertices=seg, radius=r, depth=h, location=loc, rotation=rot)
    else:
        bpy.ops.mesh.primitive_cone_add(vertices=seg, radius1=r, radius2=r2, depth=h, location=loc, rotation=rot)
    ob = bpy.context.object
    ob.name = name
    return finish(ob, mat, bevel, 2, smooth=True, angle=50, parent=parent)


def plane(name, w, h, loc, mat, rot=(0, 0, 0), parent=None, subdiv=0):
    bpy.ops.mesh.primitive_plane_add(size=1, location=loc, rotation=rot)
    ob = bpy.context.object
    ob.name = name
    ob.scale = (w, h, 1)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if subdiv:
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.subdivide(number_cuts=subdiv)
        bpy.ops.object.mode_set(mode='OBJECT')
    return finish(ob, mat, smooth=False, parent=parent)


def lathe(name, profile, mat, seg=64, loc=(0, 0, 0), parent=None):
    """Surface of revolution about z from a list of (radius, z)."""
    verts, faces = [], []
    n = len(profile)
    for i in range(seg):
        a = 2 * math.pi * i / seg
        for (r, z) in profile:
            verts.append((r * math.cos(a), r * math.sin(a), z))
    for i in range(seg):
        i2 = (i + 1) % seg
        for k in range(n - 1):
            faces.append((i * n + k, i2 * n + k, i2 * n + k + 1, i * n + k + 1))
    ob = aircraft.make_obj(name, verts, faces, None, [mat], angle=60)
    ob.location = loc
    if parent:
        ob.parent = parent
    return ob


def wire(name, pts, radius, mat, parent=None):
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    cu.bevel_depth = radius
    cu.bevel_resolution = 4
    cu.use_fill_caps = True
    sp = cu.splines.new('BEZIER')
    sp.bezier_points.add(len(pts) - 1)
    for p, c in zip(sp.bezier_points, pts):
        p.co = c
        p.handle_left_type = p.handle_right_type = 'AUTO'
    ob = bpy.data.objects.new(name, cu)
    ob.data.materials.append(mat)
    return link(ob, parent)


def text(name, body, size, loc, mat, rot=(0, 0, 0), extrude=0.0, parent=None, align='CENTER'):
    cu = bpy.data.curves.new(name, 'FONT')
    cu.body = body
    cu.size = size
    cu.extrude = extrude
    cu.align_x = align
    cu.align_y = 'CENTER'
    ob = bpy.data.objects.new(name, cu)
    ob.location = loc
    ob.rotation_euler = rot
    ob.data.materials.append(mat)
    return link(ob, parent)


def sheet(name, path, w, loc, rot_z=0.0, curl=0.004, parent=None, dim=1.0):
    """A printed page lying on the bench with a slight curl; w = width in metres, height from the image."""
    img = bpy.data.images.load(path, check_existing=True)
    h = w * img.size[1] / img.size[0]
    ob = plane(name, w, h, loc, image_material(name + ' print', path, rough=0.72, sss=0.04, dim=dim), rot=(0, 0, rot_z), parent=parent, subdiv=12)
    for v in ob.data.vertices:
        u = v.co.x / w
        v.co.z += curl * (4 * u * u) + curl * 0.5 * (2 * v.co.y / h) ** 2
    return ob


# =============================================================== the hangar
def build_hangar():
    # floor: one big slab, extends out of the door onto the apron
    plane('floor', 120, 90, (10, 14, 0), MAT['concrete'])
    # painted parking box around the aircraft and a lead-in line
    ax, ay = AIRCRAFT_AT
    for (cx, cy, w, h) in [(ax + 5.5, ay - 8.2, 15.5, 0.12), (ax + 5.5, ay + 8.2, 15.5, 0.12),
                           (ax - 2.2, ay, 0.12, 16.5), (ax + 13.2, ay, 0.12, 16.5), (ax + 5.5, ay + 14.0, 0.12, 9.0)]:
        plane('floor line', w, h, (cx, cy, 0.002), MAT['yellow'])
    # walls: corrugated, dark; the y = +24 side is mostly an open door
    X0, X1, Y0, Y1, H = -16.0, 36.0, -9.0, 24.0, 11.5
    if LIGHT == 'morning':
        build_high_windows(X0, X1, Y0, Y1, H)
    else:
        plane('wall back', X1 - X0, H, ((X0 + X1) / 2, Y0, H / 2), MAT['wall'], rot=(math.pi / 2, 0, 0))
        plane('wall left', Y1 - Y0, H, (X0, (Y0 + Y1) / 2, H / 2), MAT['wall'], rot=(math.pi / 2, 0, math.pi / 2))
        plane('wall right', Y1 - Y0, H, (X1, (Y0 + Y1) / 2, H / 2), MAT['wall'], rot=(math.pi / 2, 0, math.pi / 2))
    door_x0, door_x1, door_h = -6.0, 30.0, 9.0
    plane('front wall left', door_x0 - X0, H, ((X0 + door_x0) / 2, Y1, H / 2), MAT['wall'], rot=(math.pi / 2, 0, 0))
    plane('front wall right', X1 - door_x1, H, ((X1 + door_x1) / 2, Y1, H / 2), MAT['wall'], rot=(math.pi / 2, 0, 0))
    plane('front wall top', door_x1 - door_x0, H - door_h, ((door_x0 + door_x1) / 2, Y1, (H + door_h) / 2), MAT['wall'], rot=(math.pi / 2, 0, 0))
    if LIGHT == 'morning':
        build_glass_doors(door_x0, door_x1, door_h, Y1)
    else:
        # two door leaves pushed aside, so the opening reads as a door
        box('door leaf L', (6.0, 0.25, door_h), (door_x0 + 3.0, Y1 + 0.5, door_h / 2), MAT['door'])
        box('door leaf R', (6.0, 0.25, door_h), (door_x1 - 3.0, Y1 + 0.5, door_h / 2), MAT['door'])
    if LIGHT == 'morning':
        build_skylit_roof(X0, X1, Y0, Y1, H)
    else:
        plane('roof', X1 - X0, Y1 - Y0, ((X0 + X1) / 2, (Y0 + Y1) / 2, H), MAT['wall'], rot=(math.pi, 0, 0))
    # portal frames every 6 m: columns on both long walls and a rafter
    x = X0 + 4
    while x < X1:
        for y in (Y0 + 0.25, Y1 - 0.25):
            box('column', (0.36, 0.36, H), (x, y, H / 2), MAT['beam'])
        box('rafter', (0.3, Y1 - Y0, 0.55), (x, (Y0 + Y1) / 2, H - 0.4), MAT['beam'])
        # high-bay fittings on the rafter: dim, far away, they only need to read as lights
        for y in (Y0 + 7, (Y0 + Y1) / 2 + 4, Y1 - 7):
            cyl('high bay', 0.32, 0.12, (x, y, H - 0.75), MAT['beam'], seg=32)
            cyl('high bay lens', 0.27, 0.01, (x, y, H - 0.815), MAT['highbay'], seg=32)
        x += 6.0
    # apron lights and a distant taxiway outside the door (bokeh in the background)
    for i in range(14):
        px = -4 + i * 2.6
        cyl('taxi light', 0.05, 0.12, (px, 40.0 + 0.6 * math.sin(i), 0.06), MAT['sky_glow'], seg=12)
    for i in range(5):
        cyl('apron light', 0.08, 0.1, (-2 + i * 8.0, 62.0, 4.0), MAT['amber_glow'], seg=12)


def thin_glass(name, tint=(0.93, 0.97, 0.96), rough=0.015):
    """Architectural glass as a single sheet: see-through with a Fresnel reflection, and transparent to
    shadow rays so the sun comes through (a real glass slab would need caustics)."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = node(nt, 'ShaderNodeOutputMaterial', (600, 0))
    tr = node(nt, 'ShaderNodeBsdfTransparent', (0, 120))
    tr.inputs['Color'].default_value = (*tint, 1)
    gl = node(nt, 'ShaderNodeBsdfGlossy', (0, -60))
    gl.inputs['Roughness'].default_value = rough
    fr = node(nt, 'ShaderNodeFresnel', (0, 260))
    fr.inputs['IOR'].default_value = 1.52
    mix = node(nt, 'ShaderNodeMixShader', (300, 0))
    nt.links.new(fr.outputs[0], mix.inputs[0])
    nt.links.new(tr.outputs[0], mix.inputs[1])
    nt.links.new(gl.outputs[0], mix.inputs[2])
    lp = node(nt, 'ShaderNodeLightPath', (300, 300))
    mix2 = node(nt, 'ShaderNodeMixShader', (450, 0))
    nt.links.new(lp.outputs['Is Shadow Ray'], mix2.inputs[0])
    nt.links.new(mix.outputs[0], mix2.inputs[1])
    tr2 = node(nt, 'ShaderNodeBsdfTransparent', (300, -200))
    tr2.inputs['Color'].default_value = (*tint, 1)
    nt.links.new(tr2.outputs[0], mix2.inputs[2])
    nt.links.new(mix2.outputs[0], out.inputs['Surface'])
    return m


def glazed_panel(name, x0, x1, z0, z1, y, along='x', bars_v=1, bars_h=2, prof=0.14):
    """A steel-framed glass panel in a vertical plane: x0..x1 along the wall, z0..z1 up, at depth y."""
    w, h = x1 - x0, z1 - z0
    cx, cz = (x0 + x1) / 2, (z0 + z1) / 2

    def at(u, z):
        return (u, y, z) if along == 'x' else (y, u, z)

    def sz(a, b, c):
        return (a, b, c) if along == 'x' else (b, a, c)
    rot = (math.pi / 2, 0, 0) if along == 'x' else (math.pi / 2, 0, math.pi / 2)
    plane(name + ' glass', w, h, at(cx, cz), MAT['door_glass'], rot=rot)
    for u in (x0 + prof / 2, x1 - prof / 2):
        box(name + ' stile', sz(prof, prof * 0.8, h), at(u, cz), MAT['steel_frame'])
    for z in (z0 + prof / 2, z1 - prof / 2):
        box(name + ' rail', sz(w, prof * 0.8, prof), at(cx, z), MAT['steel_frame'])
    for k in range(1, bars_v + 1):
        box(name + ' mullion', sz(prof * 0.6, prof * 0.7, h), at(x0 + w * k / (bars_v + 1), cz), MAT['steel_frame'])
    for k in range(1, bars_h + 1):
        box(name + ' transom', sz(w, prof * 0.7, prof * 0.6), at(cx, z0 + h * k / (bars_h + 1)), MAT['steel_frame'])


def build_glass_doors(x0, x1, h, y_wall):
    """Six tall glass sliding doors on two tracks across the door opening; the third is slid behind the
    fourth, so one bay stands open to the apron."""
    n = 6
    w = (x1 - x0) / n
    for i in range(n):
        a = x0 + i * w
        y = y_wall + (0.18 if i % 2 == 0 else 0.46)
        if i == 2:
            a += w * 0.96              # slid open, behind its neighbour on the other track
        glazed_panel(f'door panel {i}', a, a + w, 0.0, h, y, bars_v=1, bars_h=3, prof=0.16)
    box('door track', (x1 - x0 + 1.0, 0.8, 0.22), ((x0 + x1) / 2, y_wall + 0.32, h + 0.11), MAT['steel_frame'])


def build_high_windows(X0, X1, Y0, Y1, H):
    """Corrugated walls with a continuous band of high windows from 7.4 to 9.6 m on the side walls, and a
    tall glazed back wall (2.4 to 9.6 m) behind the table: with the sun at the doors, the centre wall shades
    the stations, so the morning reaches them as soft daylight from the glass behind the camera."""
    zb1 = 9.6
    for name, length, centre, rot, along, at, zb0 in (
            ('wall back', X1 - X0, (X0 + X1) / 2, (math.pi / 2, 0, 0), 'x', Y0, 2.4),
            ('wall left', Y1 - Y0, (Y0 + Y1) / 2, (math.pi / 2, 0, math.pi / 2), 'y', X0, 7.4),
            ('wall right', Y1 - Y0, (Y0 + Y1) / 2, (math.pi / 2, 0, math.pi / 2), 'y', X1, 7.4)):
        loc = (lambda u, z: (u, at, z)) if along == 'x' else (lambda u, z: (at, u, z))
        plane(name + ' low', length, zb0, loc(centre, zb0 / 2), MAT['wall'], rot=rot)
        plane(name + ' high', length, H - zb1, loc(centre, (H + zb1) / 2), MAT['wall'], rot=rot)
        u0, u1 = centre - length / 2, centre + length / 2
        k = max(1, round(length / 3.0))
        for i in range(k):
            a, b = u0 + (u1 - u0) * i / k, u0 + (u1 - u0) * (i + 1) / k
            glazed_panel(f'{name} window {i}', a, b, zb0, zb1, at, along=along, bars_v=1,
                         bars_h=0 if zb1 - zb0 < 3 else 2, prof=0.12)


def build_skylit_roof(X0, X1, Y0, Y1, H, w=2.6):
    """The roof with a glazed strip down the middle of every bay (between the rafters, which stand every
    6 m from X0 + 4): daylight from above, so the hangar reads as morning far from the doors too."""
    mids = []
    x = X0 + 7.0
    while x < X1 - 1.0:
        mids.append(x)
        x += 6.0
    edges = [X0] + [e for m in mids for e in (m - w / 2, m + w / 2)] + [X1]
    yc, yl = (Y0 + Y1) / 2, Y1 - Y0
    for a, b in zip(edges[0::2], edges[1::2]):
        plane('roof', b - a, yl, ((a + b) / 2, yc, H), MAT['wall'], rot=(math.pi, 0, 0))
    for i, m in enumerate(mids):
        plane(f'skylight {i}', w, yl - 2.0, (m, yc, H - 0.02), MAT['door_glass'], rot=(math.pi, 0, 0))
        plane(f'skylight {i} end a', w, 1.0, (m, Y0 + 0.5, H), MAT['wall'], rot=(math.pi, 0, 0))
        plane(f'skylight {i} end b', w, 1.0, (m, Y1 - 0.5, H), MAT['wall'], rot=(math.pi, 0, 0))
        for k in range(1, int(yl // 3)):
            box(f'skylight {i} bar', (w, 0.08, 0.1), (m, Y0 + 3.0 * k, H - 0.06), MAT['steel_frame'])


def build_morning():
    """The light-mode film: a low orange sun from the door side, the sky through the glass, and a faint
    haze in the hangar so the shafts show."""
    sd = bpy.data.lights.new('sun', 'SUN')
    sd.energy = float(os.environ.get('SUN_STRENGTH', '10.0'))
    sd.color = tuple(float(c) for c in os.environ.get('SUN_COLOR', '1.0,0.42,0.15').split(','))
    sd.angle = math.radians(0.6)
    sun = bpy.data.objects.new('sun', sd)
    link(sun)
    e, a = math.radians(SUN_ELEV), math.radians(SUN_AZ)
    s = Vector((math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)))
    sun.rotation_mode = 'QUATERNION'
    sun.rotation_quaternion = s.to_track_quat('Z', 'Y')
    dens = float(os.environ.get('HAZE', '0.002'))
    if dens > 0:
        m = bpy.data.materials.new('haze')
        m.use_nodes = True
        nt = m.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        out = node(nt, 'ShaderNodeOutputMaterial', (300, 0))
        v = node(nt, 'ShaderNodeVolumePrincipled', (0, 0))
        v.inputs['Density'].default_value = dens
        v.inputs['Anisotropy'].default_value = 0.5
        v.inputs['Color'].default_value = tuple(float(c) for c in os.environ.get('HAZE_COLOR', '1.0,0.72,0.45').split(',')) + (1,)
        nt.links.new(v.outputs[0], out.inputs['Volume'])
        box('haze', (52.0, 33.4, 11.4), (10.0, 7.5, 5.72), m)


def build_world():
    w = bpy.data.worlds.new('sky')
    SC.world = w
    w.use_nodes = True
    nt = w.node_tree
    bg = nt.nodes['Background']
    sky = nt.nodes.new('ShaderNodeTexSky')
    sky.location = (-400, 0)
    kinds = [i.identifier for i in sky.bl_rna.properties['sky_type'].enum_items]
    for k in ('MULTIPLE_SCATTERING', 'NISHITA', 'SINGLE_SCATTERING', 'HOSEK_WILKIE'):
        if k in kinds:
            sky.sky_type = k
            break
    try:
        sky.sun_disc = False
        sky.altitude = 120
        sky.air_density = 1.0
        sky.aerosol_density = 1.6
    except Exception:
        pass
    sky.sun_rotation = math.radians(70)
    nt.links.new(sky.outputs['Color'], bg.inputs['Color'])
    if LIGHT == 'morning':
        # a clear sunrise sky (its own disc off: the sun lamp is the sun)
        sky.sun_elevation = math.radians(SUN_ELEV)
        bg.inputs['Strength'].default_value = float(os.environ.get('SKY_STRENGTH', '0.5'))
        w.cycles_visibility.diffuse = True
        return
    # night at the start, the first light of dawn by the end: the film is a night of work
    for fr, elev, strength in ((0, -6.5, 0.28), (STOPS[-2], -4.0, 0.3), (STOPS[-1], -1.5, 0.45)):
        sky.sun_elevation = math.radians(elev)
        sky.keyframe_insert('sun_elevation', frame=fr)
        bg.inputs['Strength'].default_value = strength
        bg.inputs['Strength'].keyframe_insert('default_value', frame=fr)
    w.cycles_visibility.diffuse = True


# =============================================================== the bench and its lamps
# =============================================================== the round table
def frame_at(theta, ox=STATION_OX):
    """Origin and heading of a station frame on the table rim at angle theta: local +x runs along the rim
    (counter-clockwise seen from above), local +y points at the table centre, z is world z."""
    cx, cy = TABLE_C
    phi = theta + math.pi / 2
    px, py = cx + STATION_R * math.cos(theta), cy + STATION_R * math.sin(theta)
    return px + ox * math.cos(phi), py + ox * math.sin(phi), phi


def local_to_world(theta, p, ox=STATION_OX):
    px, py, phi = frame_at(theta, ox)
    x, y, z = p
    c, s = math.cos(phi), math.sin(phi)
    return (px + c * x - s * y, py + s * x + c * y, z)


def in_frame(name, theta, build, ox=STATION_OX):
    """Run build() as if the table were a straight bench at the origin (x along it, y towards the wall),
    then hang everything it made on an empty at the station's place on the rim."""
    before = set(bpy.data.objects)
    build()
    px, py, phi = frame_at(theta, ox)
    E = empty(name, (px, py, 0.0), (0, 0, phi))
    for ob in set(bpy.data.objects) - before:
        if ob is not E and ob.parent is None:
            ob.parent = E
    return E


def build_table():
    cx, cy = TABLE_C
    R = TABLE_R
    # walnut top with a rounded edge, a dark apron ring below it
    cyl('table top', R, 0.06, (cx, cy, BENCH_Z - 0.03), MAT['wood'], seg=256, bevel=0.012)
    bpy.ops.mesh.primitive_torus_add(major_radius=R - 0.25, minor_radius=0.03, major_segments=192, minor_segments=12, location=(cx, cy, BENCH_Z - 0.10))
    finish(bpy.context.object, MAT['powder'])
    # a central drum under the wall and a ring of slim legs near the rim
    cyl('table drum', 0.95, BENCH_Z - 0.12, (cx, cy, (BENCH_Z - 0.12) / 2), MAT['powder'], seg=96, bevel=0.01)
    cyl('table foot', 1.15, 0.05, (cx, cy, 0.025), MAT['powder'], seg=96, bevel=0.01)
    for k in range(10):
        a = 2 * math.pi * (k + 0.5) / 10
        lx, ly = cx + (R - 0.35) * math.cos(a), cy + (R - 0.35) * math.sin(a)
        cyl('table leg', 0.035, BENCH_Z - 0.06, (lx, ly, (BENCH_Z - 0.06) / 2), MAT['powder'], seg=24)
        cyl('leg foot', 0.05, 0.015, (lx, ly, 0.0075), MAT['rubber'], seg=24)


def rect_sweep(name, w, h, profile, mat, loc, rot, parent=None):
    """A picture-frame moulding: profile [(d, z)] (d = distance out from the sight edge, z = depth towards
    the viewer) swept round a w x h opening with mitred corners. Built lying in xy (viewer on +z)."""
    a, b = w / 2, h / 2
    verts, faces = [], []
    for (d, z) in profile:
        for (sx, sy) in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            verts.append((sx * (a + d), sy * (b + d), z))
    n = len(profile)
    for k in range(n - 1):
        for c in range(4):
            c2 = (c + 1) % 4
            faces.append((k * 4 + c, k * 4 + c2, (k + 1) * 4 + c2, (k + 1) * 4 + c))
    ob = aircraft.make_obj(name, verts, faces, None, [mat], angle=30)
    ob.location = loc
    ob.rotation_euler = rot
    if parent:
        ob.parent = parent
    return ob


def wall_rot(facing):
    """Rotation that stands a piece built in xy (viewer on +z) on a wall face looking towards y = facing * inf."""
    return (math.radians(90), 0, math.pi) if facing > 0 else (math.radians(90), 0, 0)


def framed_print(cid, path, img_w, centre, mat_border=0.035, moulding=0.022, facing=-1):
    """A certificate or paper in a slim black frame with a white mat, on the wall face looking towards
    y = facing * inf. Records its outer rectangle for the page's click targets."""
    img = bpy.data.images.load(path, check_existing=True)
    img_h = img_w * img.size[1] / img.size[0]
    x, y, z = centre
    g = empty('frame ' + cid, (x, y, z), wall_rot(facing))
    ow, oh = img_w + 2 * mat_border, img_h + 2 * mat_border
    plane('mat', ow, oh, (0, 0, 0.004), MAT['mat_board'], parent=g)
    plane('print ' + cid, img_w, img_h, (0, 0, 0.0055), image_material('cert ' + cid, path, rough=0.55, sss=0.02), parent=g)
    prof = [(0.0, 0.004), (0.0, 0.016), (0.004, 0.020), (moulding - 0.004, 0.020), (moulding, 0.016), (moulding, 0.0)]
    rect_sweep('moulding', ow, oh, prof, MAT['frame_black'], (0, 0, 0), (0, 0, 0), g)
    box('backing', (ow, oh, 0.004), (0, 0, 0.002), MAT['powder'], parent=g)
    CERT_FRAMES.append((cid, (x, y, z), ow + 2 * moulding, oh + 2 * moulding))
    return g


def gilded_frame(w, h, centre, facing=1, ornate=True):
    """A gilt frame: stepped moulding, a cove and a raised torus; ornate adds a bead row on the sight edge
    and cartouches at the corners and in the middle of each side."""
    x, y, z = centre
    g = empty('gilt frame', (x, y, z), wall_rot(facing))
    prof = [(-0.008, 0.0), (-0.008, 0.014), (-0.004, 0.020), (0.006, 0.026), (0.016, 0.030), (0.026, 0.022), (0.040, 0.020),
            (0.056, 0.032), (0.072, 0.050), (0.090, 0.062), (0.106, 0.060), (0.118, 0.048), (0.128, 0.040),
            (0.136, 0.042), (0.142, 0.036), (0.146, 0.0)]
    rect_sweep('gilt moulding', w, h, prof, MAT['gold'], (0, 0, 0), (0, 0, 0), g)
    if not ornate:
        return g
    # bead row on the sight edge
    me = bpy.data.meshes.new('beads')
    bm = bmesh.new()
    a, b = w / 2 + 0.011, h / 2 + 0.011
    per = 4 * a + 4 * b
    n = int(per / 0.016)
    for k in range(n):
        t = k / n * per
        if t < 2 * a:
            px, py = -a + t, -b
        elif t < 2 * a + 2 * b:
            px, py = a, -b + (t - 2 * a)
        elif t < 4 * a + 2 * b:
            px, py = a - (t - 2 * a - 2 * b), b
        else:
            px, py = -a, b - (t - 4 * a - 2 * b)
        bmesh.ops.create_uvsphere(bm, u_segments=10, v_segments=6, radius=0.0055, matrix=Matrix.Translation((px, py, 0.030)))
    bm.to_mesh(me)
    bm.free()
    beads = bpy.data.objects.new('gilt beads', me)
    link(beads, g)
    me.materials.append(MAT['gold'])
    me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))

    def cartouche(px, py, ang, s):
        # a shell of graded lobes
        ca, sa = math.cos(ang), math.sin(ang)
        for (dx, r) in ((0.0, 0.030), (-0.034, 0.020), (0.034, 0.020), (-0.058, 0.012), (0.058, 0.012)):
            bpy.ops.mesh.primitive_uv_sphere_add(segments=20, ring_count=10, radius=1, location=(px + ca * dx * s, py + sa * dx * s, 0.058))
            o = bpy.context.object
            o.scale = (r * s * 1.2, r * s * 0.85, r * s * 0.55)
            o.rotation_euler = (0, 0, ang)
            finish(o, MAT['gold'], parent=g)
    m = 0.09
    for (px, py, ang) in ((-(w / 2 + m * 0.8), -(h / 2 + m * 0.8), math.radians(-45)), ((w / 2 + m * 0.8), -(h / 2 + m * 0.8), math.radians(45)),
                          ((w / 2 + m * 0.8), (h / 2 + m * 0.8), math.radians(-45)), (-(w / 2 + m * 0.8), (h / 2 + m * 0.8), math.radians(45))):
        cartouche(px, py, ang, 1.15)
    for (px, py, ang, sc) in ((0, h / 2 + m, 0, 1.5), (0, -(h / 2 + m), 0, 1.0), (w / 2 + m, 0, math.pi / 2, 1.0), (-(w / 2 + m), 0, math.pi / 2, 1.0)):
        cartouche(px, py, ang, sc)
    return g


def float_frame(w, h, centre, facing=1):
    """A contemporary gold float frame: the canvas floats in a slim gilt box with a dark shadow gap round it,
    the way a living sitter's painted portrait is framed today."""
    x, y, z = centre
    g = empty('float frame', (x, y, z), wall_rot(facing))
    # the shadow gap's dark back, just behind the stretcher
    box('float gap', (w + 0.034, h + 0.034, 0.003), (0, 0, -0.0015), MAT['powder'], parent=g)
    # a rounded satin-gold lip (a flat metal face would only mirror the navy wall and read as silver)
    prof = [(0.017, 0.0), (0.017, 0.030)]
    for k in range(9):
        t = math.pi * k / 8
        prof.append((0.0275 - 0.0105 * math.cos(t), 0.030 + 0.009 * math.sin(t)))
    prof.append((0.038, 0.0))
    if 'satin_gold' not in MAT:
        MAT['satin_gold'] = principled('satin gold', (0.95, 0.68, 0.30), 0.32, metal=1.0)
    rect_sweep('float moulding', w, h, prof, MAT['satin_gold'], (0, 0, 0), (0, 0, 0), g)
    return g


def wall_title(body, cx, face_y, z):
    """Halo-lit letters: brushed gold, standing 15 mm off the felt, with a warm light on their backs that the
    camera never sees directly, so it shows only as a glow on the felt round each letter."""
    font = bpy.data.fonts.load(os.path.join(TEX, 'fonts', 'Archivo-Cond640.ttf'), check_existing=True)
    size = float(os.environ.get('WALL_TITLE_SIZE', '0.12'))
    off = float(os.environ.get('WALL_TITLE_OFF', '0.03'))          # how far the letters stand off the felt
    if 'title_gold' not in MAT:
        # in the morning the sky and the white roof light the letters so brightly that the 0.86 gold reads as
        # cream: the day film takes a deeper gold (WALL_TITLE_RGB / WALL_TITLE_ROUGH override either film's)
        rgb = os.environ.get('WALL_TITLE_RGB') or ('0.86,0.52,0.16' if LIGHT == 'night' else DAY_TITLE_RGB)
        rough = os.environ.get('WALL_TITLE_ROUGH') or ('0.34' if LIGHT == 'night' else DAY_TITLE_ROUGH)
        MAT['title_gold'] = principled('title gold', tuple(float(v) for v in rgb.split(',')), float(rough), metal=1.0)
        hm = bpy.data.materials.new('title halo')
        hm.use_nodes = True
        hb = hm.node_tree.nodes['Principled BSDF']
        hb.inputs['Base Color'].default_value = (0, 0, 0, 1)
        hb.inputs['Emission Color'].default_value = (1.0, 0.66, 0.30, 1)
        hb.inputs['Emission Strength'].default_value = float(os.environ.get('WALL_TITLE_GLOW', '40' if LIGHT == 'night' else '20'))
        MAT['title_halo'] = hm
    letters = text('wall title', body, size, (cx, face_y - off - 0.004, z), MAT['title_gold'], rot=(math.radians(90), 0, 0), extrude=0.004)
    letters.data.font = font
    letters.data.bevel_depth = 0.0008
    halo = text('wall title halo', body, size * 0.985, (cx, face_y - 0.0045, z), MAT['title_halo'], rot=(math.radians(90), 0, 0), extrude=0.001)
    halo.data.font = font
    halo.visible_camera = False
    halo.visible_glossy = False
    halo.visible_transmission = False
    return letters


def medallion(cid, path, d, centre, facing=-1):
    """A course badge as a struck medal: an enamel face carrying the issued badge art, in a satin-gold
    rim on a short stand-off, so it reads as a badge and not as another framed certificate. Records its
    square for the page's click targets."""
    x, y, z = centre
    r = d / 2
    g = empty('badge ' + cid, (x, y, z), wall_rot(facing))
    if 'satin_gold' not in MAT:
        MAT['satin_gold'] = principled('satin gold', (0.95, 0.68, 0.30), 0.32, metal=1.0)
    # body: a short gold drum standing off the felt (its shadow lifts the medal off the wall)
    bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=r + 0.010, depth=0.012, location=(0, 0, 0.006))
    bpy.context.object.name = 'badge body ' + cid
    finish(bpy.context.object, MAT['satin_gold'], bevel=0.002, parent=g)
    # rim: a rounded gold bead round the face
    bpy.ops.mesh.primitive_torus_add(major_segments=96, minor_segments=12, major_radius=r + 0.004, minor_radius=0.0055,
                                     location=(0, 0, 0.0125))
    bpy.context.object.name = 'badge rim ' + cid
    finish(bpy.context.object, MAT['satin_gold'], parent=g)
    # face: a disc whose UVs take the inscribed circle of the square badge picture
    me = bpy.data.meshes.new('badge face ' + cid)
    bm = bmesh.new()
    bmesh.ops.create_circle(bm, cap_ends=True, cap_tris=False, segments=96, radius=r)
    uv = bm.loops.layers.uv.new()
    for f in bm.faces:
        for lp in f.loops:
            co = lp.vert.co
            lp[uv].uv = (0.5 + co.x / d, 0.5 + co.y / d)
    bm.to_mesh(me)
    bm.free()
    face = bpy.data.objects.new('badge face ' + cid, me)
    face.location = (0, 0, 0.0122)
    link(face, g)
    me.materials.append(image_material('badge ' + cid, path, rough=0.45, sss=0.0, dim=0.75))   # the wash would bleach the enamel's colour
    CERT_FRAMES.append((cid, (x, y, z), d + 0.02, d + 0.02))
    return g


PORTRAIT = {}


def build_gallery_wall():
    """The wall across the table: certificates and papers on the front face (towards -y), the portrait on
    the back face, a walnut plinth and cap, a lighting bar over the frames and a picture light."""
    cx, cy = TABLE_C
    H = WALL_TOP - BENCH_Z
    box('wall plinth', (WALL_W + 0.06, WALL_T + 0.06, 0.08), (cx, cy, BENCH_Z + 0.04), MAT['wood'], bevel=0.006)
    box('wall core', (WALL_W, WALL_T - 0.02, H), (cx, cy, BENCH_Z + H / 2), MAT['powder'], bevel=0.004)
    box('wall face front', (WALL_W - 0.004, 0.01, H - 0.10), (cx, cy - WALL_T / 2 + 0.006, BENCH_Z + 0.08 + (H - 0.10) / 2), MAT['felt'], bevel=0.002)
    box('wall face back', (WALL_W - 0.004, 0.01, H - 0.10), (cx, cy + WALL_T / 2 - 0.006, BENCH_Z + 0.08 + (H - 0.10) / 2), MAT['royal_felt'], bevel=0.002)
    box('wall cap', (WALL_W + 0.04, WALL_T + 0.04, 0.035), (cx, cy, WALL_TOP + 0.0175), MAT['wood'], bevel=0.006)
    for sx in (-1, 1):
        box('wall end', (0.03, WALL_T + 0.02, H), (cx + sx * (WALL_W / 2 + 0.005), cy, BENCH_Z + H / 2), MAT['wood'], bevel=0.004)
    # ---- front face: 15 certificates, the two papers and two course badges. Seven columns 0.48 apart: the
    # top two rows hold two columns a side (the four SOLIDWORKS certificates top left), the papers stand in
    # the middle between the badges, and the bottom row runs all seven across. The outer frames stay inside
    # a 16:10 screen's crop of the film.
    I = IMG
    fy = cy - WALL_T / 2 - 0.002
    rows = [2.66, 2.26, 1.86]
    cols = [-1.44, -0.96, -0.48, 0.0, 0.48, 0.96, 1.44]
    layout = [('solidworks-pro', -1.44, rows[0]), ('solidworks-draw', -0.96, rows[0]),
              ('stk-cert', 0.96, rows[0]), ('product-dev', 1.44, rows[0]),
              ('solidworks-assoc', -1.44, rows[1]), ('solidworks-sustain', -0.96, rows[1]),
              ('aircraft-perf', 0.96, rows[1]), ('mfg-process', 1.44, rows[1])]
    layout += list(zip(['additive-mfg', '3d-swym', 'abyom-rocket', 'ncrtat-conf', 'mars-propulsion', 'autocad-cert', 'python-ibm'],
                       cols, [rows[2]] * 7))
    for cid, x, z in layout:
        framed_print(cid, os.path.join(I, 'certs', cid + '.png'), 0.31, (cx + x, fy, z))
    for cid, path, x in (('ssrn-preprint', os.path.join(I, 'ssrn_p-01.png'), -0.245), ('ijisrt-hoverbike', os.path.join(I, 'hov_p-01.png'), 0.245)):
        framed_print(cid, path, 0.30, (cx + x, fy, 2.46), mat_border=0.04, moulding=0.025)
    for cid, x in (('claude-code-101', -0.605), ('claude-code-action', 0.605)):
        medallion(cid, os.path.join(I, 'badges', cid + '.png'), 0.19, (cx + x, fy, 2.46))
    # lighting bar: a slim bronze bar on two arms above the frames, washing down the face
    by = cy - WALL_T / 2 - 0.34
    box('light bar', (3.6, 0.05, 0.03), (cx, by, WALL_TOP - 0.06), MAT['bronze'], bevel=0.006)
    for sx in (-1.2, 1.2):
        box('light bar arm', (0.02, 0.34, 0.02), (cx + sx, by + 0.17, WALL_TOP - 0.04), MAT['bronze'], bevel=0.004)
    wash = bpy.data.lights.new('wall wash', 'AREA')
    wash.shape = 'RECTANGLE'
    wash.size, wash.size_y = 3.5, 0.04
    wash.energy = float(os.environ.get('WALL_WASH', '110' if LIGHT == 'night' else '60'))
    wash.color = (1.0, 0.88, 0.74)
    wo = bpy.data.objects.new('wall wash', wash)
    link(wo)
    wo.location = (cx, by, WALL_TOP - 0.08)
    wo.rotation_euler = (math.radians(38), 0, 0)      # down and towards +y, onto the frames
    if WALL_TITLE:
        tl = wall_title(WALL_TITLE, cx, cy - WALL_T / 2 + 0.001, float(os.environ.get('WALL_TITLE_Z', '2.935')))
        # the wash over the frames would flood the letter faces pale: they take their light from the room and
        # their own halo, as real halo-lit letters do
        xc = bpy.data.collections.new('wall wash excludes')
        xc.objects.link(tl)
        wo.light_linking.receiver_collection = xc
        for co in xc.collection_objects:
            co.light_linking.link_state = 'EXCLUDE'
    # ---- back face: the portrait in a gilt frame, a brass plaque and a picture light
    py = cy + WALL_T / 2 + 0.002
    pw = 0.95
    pfile = 'portrait_painted_studio.png' if PORTRAIT_STYLE == 'modern' else 'portrait_painted.png'
    pimg = bpy.data.images.load(os.path.join(I, pfile), check_existing=True)
    ph = pw * pimg.size[1] / pimg.size[0]
    pxc, pzc = cx - 0.70, BENCH_Z + 0.47 + ph / 2       # right of centre on screen when seen from the back
    canvas = empty('portrait', (pxc, py, pzc), wall_rot(1))
    box('stretcher', (pw + 0.01, ph + 0.01, 0.008), (0, 0, 0.004), MAT['powder'], parent=canvas)
    plane('painting', pw, ph, (0, 0, 0.0085), painting_material(os.path.join(I, pfile)), parent=canvas)
    if PORTRAIT_STYLE == 'modern' and os.environ.get('PORTRAIT_FRAME', 'float') == 'float':
        float_frame(pw, ph, (pxc, py, pzc), facing=1)
    else:
        gilded_frame(pw, ph, (pxc, py, pzc), facing=1, ornate=PORTRAIT_STYLE != 'modern')
    PORTRAIT['centre'] = (pxc, py, pzc)
    PORTRAIT['size'] = (pw, ph)
    pz = pzc - ph / 2 - 0.22
    PORTRAIT['plaque_z'] = pz          # the portrait stop's camera is framed on this height in both styles
    if PORTRAIT_STYLE != 'modern':
        box('plaque', (0.44, 0.006, 0.078), (pxc, py + 0.003, pz), MAT['brass'], bevel=0.0025)
        font = bpy.data.fonts.load(os.path.join(TEX, 'fonts', 'NotoSerif-Regular.ttf'), check_existing=True)
        for (txt, size, dz) in (('Vinay Kumar Reddy Sirigireddy', 0.023, 0.012), ('Aerospace systems engineer', 0.0145, -0.017)):
            o = text('plaque text', txt, size, (pxc, py + 0.0065, pz + dz), MAT['engraved'], rot=(math.radians(90), 0, math.pi), extrude=0.0004)
            o.data.font = font
    else:
        # a broad soft wash across the wall, so the portrait hangs in a lit room rather than a lone pool of light
        sw = bpy.data.lights.new('portrait wash', 'AREA')
        sw.shape = 'RECTANGLE'
        sw.size, sw.size_y = 3.2, 1.2
        sw.energy = float(os.environ.get('PORTRAIT_WASH', '70' if LIGHT == 'night' else '40'))
        sw.color = (1.0, 0.90, 0.78)
        so = bpy.data.objects.new('portrait wash', sw)
        link(so)
        so.location = (cx, py + 1.6, BENCH_Z + 2.9)
        so.rotation_euler = (math.radians(-50), 0, 0)
        # it lights only the wall's back face and the portrait, so nothing else in the film changes with it
        rc = bpy.data.collections.new('portrait wash receivers')
        for ob in bpy.data.objects:
            if ob.name.startswith(('wall face back', 'painting', 'stretcher', 'float ')):
                rc.objects.link(ob)
        so.light_linking.receiver_collection = rc
    # picture light: a brass hood on a short arm, raking down the canvas
    lz = pzc + ph / 2 + 0.22
    cyl('picture light hood', 0.035, 0.70, (pxc, py + 0.16, lz), MAT['brass'], seg=32, rot=(0, math.radians(90), 0))
    box('picture light arm', (0.02, 0.16, 0.02), (pxc, py + 0.08, lz - 0.01), MAT['brass'], bevel=0.003)
    box('picture light mount', (0.08, 0.01, 0.05), (pxc, py + 0.005, lz - 0.01), MAT['brass'], bevel=0.003)
    pl = bpy.data.lights.new('picture light', 'AREA')
    pl.shape = 'RECTANGLE'
    pl.size, pl.size_y = 0.66, 0.03
    pl.energy = float(os.environ.get('PICTURE_LIGHT', '55' if LIGHT == 'night' else '30'))
    pl.color = (1.0, 0.84, 0.66)
    po = bpy.data.objects.new('picture light', pl)
    link(po)
    po.location = (pxc, py + 0.15, lz - 0.04)
    po.rotation_euler = (math.radians(-32), 0, 0)     # down and towards -y, onto the canvas
    # a few quiet things on the back half of the table
    z = book(cx + 1.2, cy + 0.9, math.radians(12), (0.24, 0.31, 0.04), MAT['book_red'])
    z = book(cx + 1.21, cy + 0.9, math.radians(4), (0.22, 0.29, 0.035), MAT['book_grey'], z)
    book(cx + 1.2, cy + 0.9, math.radians(-6), (0.20, 0.27, 0.03), MAT['book_blue'], z)
    notebook(cx - 1.6, cy + 1.2, math.radians(-20))


def build_light_ring():
    """A ring of track spots above the stations, hung from a mast on top of the wall (nothing runs up to
    the roof across the frame)."""
    cx, cy = TABLE_C
    zr = LIGHT_RING_Z
    cyl('mast', 0.03, 0.55, (cx, cy, WALL_TOP + 0.275), MAT['powder'], seg=24)
    bpy.ops.mesh.primitive_torus_add(major_radius=STATION_R, minor_radius=0.018, major_segments=256, minor_segments=12, location=(cx, cy, zr))
    finish(bpy.context.object, MAT['powder'])
    for k in range(4):
        a = math.radians(45 + 90 * k)
        wire('ring spoke', [(cx, cy, WALL_TOP + 0.52), (cx + STATION_R * math.cos(a), cy + STATION_R * math.sin(a), zr + 0.01)], 0.008, MAT['powder'])
    for th in STATION_ANG:
        hx, hy = cx + STATION_R * math.cos(th), cy + STATION_R * math.sin(th)
        tx, ty, _ = local_to_world(th, (0.22, 0.05, 0.0))
        tgt = Vector((tx, ty, BENCH_Z + 0.08))
        head = Vector((hx, hy, zr - 0.07))
        rot = (tgt - head).normalized().to_track_quat('-Z', 'Y').to_euler()
        h = empty('spot head', tuple(head), tuple(rot))
        cyl('spot body', 0.032, 0.11, (0, 0, 0.0), MAT['powder'], seg=24, parent=h)
        cyl('spot lens', 0.027, 0.004, (0, 0, -0.056), MAT['bulb'], seg=24, parent=h)
        cyl('spot stem', 0.008, 0.06, (hx, hy, zr - 0.03), MAT['powder'], seg=12)
        li = bpy.data.lights.new('station spot', 'SPOT')
        li.energy = float(os.environ.get('STATION_SPOT', '420' if LIGHT == 'night' else '140'))
        li.color = (1.0, 0.80, 0.60)
        li.spot_size = math.radians(42)
        li.spot_blend = 0.75
        li.shadow_soft_size = 0.06
        lo = bpy.data.objects.new('station spot', li)
        link(lo, h)
        lo.location = (0, 0, -0.06)


def phone(x, y, rot_z, screen_path, parent=None, w=0.072, tilt=math.radians(70)):
    """A phone standing in a small aluminium stand, screen towards -y."""
    img = bpy.data.images.load(screen_path, check_existing=True)
    h = w * img.size[1] / img.size[0] if img.size[1] > img.size[0] else w * 2.17
    base = empty('phone stand', (x, y, BENCH_Z), (0, 0, rot_z), parent)
    box('stand foot', (w + 0.012, 0.07, 0.006), (0, 0.01, 0.003), MAT['alu'], bevel=0.002, parent=base)
    box('stand lip', (w + 0.012, 0.008, 0.012), (0, -0.022, 0.009), MAT['alu'], bevel=0.002, parent=base)
    zc = (h / 2) * math.sin(tilt) + 0.008
    g = empty('phone', (0, -0.02 + (h / 2) * math.cos(tilt), zc), (tilt, 0, 0), base)
    box('phone body', (w + 0.006, h + 0.006, 0.008), (0, 0, 0.004), MAT['alu_dark'], bevel=0.004, parent=g)
    box('phone glass', (w + 0.002, h + 0.002, 0.0006), (0, 0, 0.0083), MAT['bezel'], parent=g)
    plane('phone screen', w, h, (0, 0, 0.0088), image_material('phone screen', screen_path, emission=SCREEN_GLOW * 0.9, gloss_over=True), parent=g)
    box('stand back', (w * 0.7, 0.004, h * 0.55), (0, 0.035, h * 0.26), MAT['alu'], bevel=0.0015, rot=(math.radians(-20), 0, 0), parent=base)
    return base


def build_lamps():
    # a soft warm disc over the whole table, so the table reads as one pool of light in the dark hangar
    wash = bpy.data.lights.new('table wash', 'AREA')
    wash.shape = 'DISK'
    wash.size = 2 * TABLE_R
    wash.energy = float(os.environ.get('TABLE_WASH', '160' if LIGHT == 'night' else '40'))
    wash.color = (1.0, 0.86, 0.72)
    wo = bpy.data.objects.new('table wash', wash)
    link(wo)
    wo.location = (TABLE_C[0], TABLE_C[1], 5.2)
    # hangar ambience: a cool wash from the open door and a faint fill along the bench
    door = bpy.data.lights.new('door spill', 'AREA')
    door.shape = 'RECTANGLE'
    door.size, door.size_y = 34.0, 8.5
    door.energy = 900
    door.color = (0.42, 0.55, 1.0)
    d = bpy.data.objects.new('door spill', door)
    link(d)
    d.location = (12.0, 23.4, 4.5)
    d.rotation_euler = (math.radians(90), 0, 0)
    fill = bpy.data.lights.new('bench fill', 'AREA')
    fill.shape = 'RECTANGLE'
    fill.size, fill.size_y = 26.0, 2.0
    fill.energy = 0
    fill.color = (0.55, 0.62, 0.9)
    f = bpy.data.objects.new('bench fill', fill)
    link(f)
    f.location = (10.0, -5.5, 4.0)
    f.rotation_euler = (math.radians(55), 0, 0)
    # the aircraft: two warm overheads and a cool rim from the door side
    ax, ay = AIRCRAFT_AT
    soft = bpy.data.lights.new('aircraft softbox', 'AREA')
    soft.shape = 'RECTANGLE'
    soft.size, soft.size_y = 9.0, 5.0
    soft.energy = 900
    soft.color = (1.0, 0.9, 0.78)
    so = bpy.data.objects.new('aircraft softbox', soft)
    link(so)
    so.location = (ax + 5.5, ay - 1.0, 9.6)
    rim = bpy.data.lights.new('aircraft rim', 'AREA')
    rim.shape = 'RECTANGLE'
    rim.size, rim.size_y = 14.0, 4.0
    rim.energy = 2600
    rim.color = (0.55, 0.68, 1.0)
    ro = bpy.data.objects.new('aircraft rim', rim)
    link(ro)
    ro.location = (ax + 5.0, ay + 9.0, 4.0)
    ro.rotation_euler = (math.radians(-75), 0, 0)
    for (px, py, e) in ((ax + 1.5, ay - 4.0, 1900), (ax + 9.0, ay - 3.0, 1000)):
        s = bpy.data.lights.new('aircraft key', 'SPOT')
        s.energy = e
        s.color = (1.0, 0.82, 0.62)
        s.spot_size = math.radians(48)
        s.spot_blend = 0.9
        s.shadow_soft_size = 0.6
        o = bpy.data.objects.new('aircraft key', s)
        link(o)
        o.location = (px, py, 10.2)


# =============================================================== station props
def laptop(x, y, rot_z, screen_path, parent=None):
    g = empty('laptop', (x, y, BENCH_Z), (0, 0, rot_z), parent)
    W, D, T = 0.356, 0.248, 0.0085   # 16-inch
    box('laptop base', (W, D, T), (0, 0, T / 2), MAT['alu_dark'], bevel=0.004, parent=g)
    box('keyboard well', (W * 0.86, D * 0.42, 0.001), (0, D * 0.12, T + 0.0003), MAT['keys'], parent=g)
    kw, kh = 0.0165, 0.0155
    for row in range(5):
        n = 14 - (1 if row == 4 else 0)
        for i in range(n):
            kx = -W * 0.41 + i * (W * 0.82 / 13.5) + (row % 2) * 0.004
            ky = D * 0.30 - row * 0.0195
            box('key', (kw, kh, 0.0012), (kx, ky, T + 0.0009), MAT['keys'], bevel=0.0008, segs=2, parent=g)
    box('space', (0.10, kh, 0.0012), (0, D * 0.30 - 5 * 0.0195, T + 0.0009), MAT['keys'], bevel=0.0008, segs=2, parent=g)
    box('trackpad', (0.11, 0.068, 0.0004), (0, -D * 0.29, T + 0.0001), MAT['alu_dark'], bevel=0.0015, parent=g)
    lid = empty('lid hinge', (0, D / 2 - 0.002, T), (math.radians(-18), 0, 0), g)
    box('lid', (W, 0.006, D - 0.004), (0, 0.004, D / 2), MAT['alu_dark'], bevel=0.004, parent=lid)
    box('screen glass', (W - 0.006, 0.0008, D - 0.012), (0, -0.0001, D / 2 + 0.001), MAT['bezel'], parent=lid)
    img = bpy.data.images.load(screen_path, check_existing=True)
    sw = W - 0.024
    sh = sw * img.size[1] / img.size[0]
    plane('laptop screen', sw, sh, (0, -0.0006, D / 2 + 0.004), image_material('laptop screen', screen_path, emission=SCREEN_GLOW, gloss_over=True), rot=(math.radians(90), 0, 0), parent=lid)
    return g


def scale_model(key, x, y, rot_z, scale, parent=None, height=0.085):
    g = empty(f'model {key}', (x, y, BENCH_Z), (0, 0, rot_z), parent)
    box('stand base', (0.05, 0.05, 0.006), (0, 0, 0.003), MAT['acrylic'], bevel=0.0015, parent=g)
    cyl('stand rod', 0.0022, height, (0, 0, height / 2 + 0.008), MAT['chrome'], seg=16, parent=g)
    geo = json.load(open(os.path.join(GEO, f'{key}.json')))
    Mres = dict(paint=MAT['resin'], paint2=MAT['resin_dark'], glass=MAT['resin_dark'], carbon=MAT['resin_dark'],
                motor=MAT['resin_dark'], metal=MAT['chrome'], rubber=MAT['resin_dark'], hubcap=MAT['resin'])
    root, sp = aircraft.build(geo, aircraft_materials(Mres, geo, f'model {key}', False), f'model {key}', seg=48, detail=True)
    # centre the model on its rod: middle of the fuselage, at its belly
    fus = next(b for b in geo['bodies'] if b['kind'] == 'fuselage')
    cx = (fus['x0'] + fus['x1']) / 2
    root.parent = g
    root.scale = (scale, scale, scale)
    root.location = (-cx * scale, 0, height + 0.008 + 0.55 * scale)
    return g, geo


def battery_module(x, y, rot_z, parent=None):
    g = empty('battery module', (x, y, BENCH_Z), (0, 0, rot_z), parent)
    nx, ny, r, h, p = 8, 5, 0.0105, 0.070, 0.0216
    W, D = nx * p + 0.012, ny * p + 0.012
    box('holder low', (W, D, 0.012), (0, 0, 0.006), MAT['plastic_black'], bevel=0.0015, parent=g)
    box('holder high', (W, D, 0.010), (0, 0, h - 0.004), MAT['plastic_black'], bevel=0.0015, parent=g)
    for i in range(nx):
        for j in range(ny):
            cx = -W / 2 + 0.006 + p / 2 + i * p
            cy = -D / 2 + 0.006 + p / 2 + j * p
            cyl('cell', r, h - 0.006, (cx, cy, (h - 0.006) / 2 + 0.002), MAT['cell'], seg=24, parent=g)
            cyl('cell cap', r * 0.55, 0.0015, (cx, cy, h + 0.0012), MAT['nickel'], seg=16, parent=g)
    for j in range(ny):
        cy = -D / 2 + 0.006 + p / 2 + j * p
        box('nickel strip', (W - 0.01, 0.008, 0.0006), (0, cy, h + 0.0023), MAT['nickel'], parent=g)
    box('busbar +', (0.012, D - 0.01, 0.002), (W / 2 - 0.004, 0, h + 0.003), MAT['nickel'], parent=g)
    wire('lead red', [(W / 2 - 0.004, D / 2 - 0.03, h + 0.004), (W / 2 + 0.05, 0.02, 0.02), (W / 2 + 0.11, -0.05, 0.006)], 0.0042, MAT['red_wire'], g)
    wire('lead black', [(W / 2 - 0.004, -D / 2 + 0.03, h + 0.004), (W / 2 + 0.05, -0.06, 0.02), (W / 2 + 0.11, -0.08, 0.006)], 0.0042, MAT['black_wire'], g)
    box('xt90', (0.022, 0.040, 0.016), (W / 2 + 0.125, -0.065, 0.009), MAT['xt'], bevel=0.002, rot=(0, 0, math.radians(-12)), parent=g)
    return g


def outrunner(name, loc, prop_r, parent, spin_list, phase=0.0):
    g = empty(name, loc, (0, 0, 0), parent)
    cyl('motor mount', 0.030, 0.006, (0, 0, 0.003), MAT['alu'], seg=32, parent=g)
    cyl('stator', 0.026, 0.012, (0, 0, 0.012), MAT['motor'], seg=32, parent=g)
    cyl('bell', 0.0285, 0.026, (0, 0, 0.031), MAT['motor'], seg=48, bevel=0.0015, parent=g)
    cyl('bell ring', 0.029, 0.004, (0, 0, 0.022), MAT['alu'], seg=48, parent=g)
    cyl('shaft', 0.004, 0.02, (0, 0, 0.052), MAT['chrome'], seg=16, parent=g)
    for q in range(6):  # cooling windows in the bell top, and its retaining screws
        a = 2 * math.pi * q / 6
        box('bell vent', (0.008, 0.0035, 0.0012), (0.017 * math.cos(a), 0.017 * math.sin(a), 0.0442), MAT['vent_dark'], rot=(0, 0, a), parent=g)
        cyl('mount screw', 0.0022, 0.0015, (0.024 * math.cos(a + 0.5), 0.024 * math.sin(a + 0.5), 0.0065), MAT['chrome'], seg=10, parent=g)
    spin = empty(name + ' spin', (0, 0, 0.056), (0, 0, phase), g)
    spin['spin_dir'] = 1 if len(spin_list) % 2 == 0 else -1
    spin['rps'] = 9.0
    spin_list.append(spin)
    bv, bf = [], []
    for bi in range(2):
        v, f = aircraft.blade_mesh(prop_r, 0.008, 0.022, 0.012, bi, 2, twist_root=22, twist_tip=8, ns=10)
        off = len(bv)
        bv.extend(v)
        bf.extend(tuple(i + off for i in fc) for fc in f)
    pb = aircraft.make_obj(name + ' prop', bv, bf, None, [MAT['carbon']], angle=40)
    pb.parent = spin
    cyl('prop nut', 0.0065, 0.008, (0, 0, 0.004), MAT['chrome'], seg=16, parent=spin)
    return g


def dep_rig(x, y, rot_z, spins, parent=None):
    """Four-motor distributed-propulsion test rig, two independent channels (A, B) like the fault study."""
    g = empty('dep rig', (x, y, BENCH_Z), (0, 0, rot_z), parent)
    if 'vent_dark' not in MAT:
        MAT['vent_dark'] = principled('vent dark', (0.008, 0.008, 0.009), 0.6)
    if 'led_green' not in MAT:  # 'pcb' itself comes from make_materials
        MAT['led_green'] = principled('led green', (0.02, 0.3, 0.05), 0.2, emit=(0.1, 1.0, 0.25), emit_strength=8.0)
        MAT['led_amber'] = principled('led amber', (0.4, 0.2, 0.02), 0.2, emit=(1.0, 0.55, 0.1), emit_strength=8.0)
    box('rig plate', (0.52, 0.26, 0.006), (0, 0, 0.003), MAT['alu'], bevel=0.0015, parent=g)
    for cx in (-0.24, 0.24):
        for cy in (-0.11, 0.11):
            cyl('plate screw', 0.003, 0.0015, (cx, cy, 0.0065), MAT['chrome'], seg=12, parent=g)
    for yy in (-0.10, 0.10):
        box('extrusion', (0.48, 0.02, 0.02), (0, yy, 0.016), MAT['alu'], bevel=0.0012, parent=g)
        for face in ((0, yy, 0.0262, (0.48, 0.006, 0.0008)), (0, yy - 0.0102, 0.016, (0.48, 0.0008, 0.006)), (0, yy + 0.0102, 0.016, (0.48, 0.0008, 0.006))):
            box('t-slot', face[3], face[:3], MAT['vent_dark'], parent=g)
    posts = [(-0.18, 0.0), (-0.06, 0.0), (0.06, 0.0), (0.18, 0.0)]
    for lab, cx in (('CH A', -0.12), ('CH B', 0.12)):
        text('channel label', lab, 0.016, (cx, 0.118, 0.0062), MAT['white_lettering'], parent=g)
    for i, (px, py) in enumerate(posts):
        box('post', (0.02, 0.02, 0.11), (px, py, 0.061), MAT['alu'], bevel=0.0012, parent=g)
        box('post cross', (0.02, 0.22, 0.02), (px, 0, 0.016), MAT['alu'], bevel=0.0012, parent=g)
        # thrust load cell between post and motor, with its four-wire lead
        box('load cell', (0.014, 0.05, 0.012), (px, py + 0.012, 0.106), MAT['alu_dark'], bevel=0.0008, parent=g)
        box('strain gauge', (0.010, 0.012, 0.0006), (px, py + 0.012, 0.1123), MAT['shrink_blue'], parent=g)
        wire('cell lead', [(px + 0.007, py + 0.03, 0.104), (px + 0.03, py + 0.05, 0.07), (px + 0.03, py + 0.10, 0.03)], 0.0009, MAT['black_wire'], g)
        for by in (-0.1, 0.1):
            cyl('cross bolt', 0.0035, 0.002, (px, by, 0.027), MAT['chrome'], seg=6, parent=g)
        outrunner(f'motor {i + 1}', (px, py, 0.116), 0.056, g, spins, phase=i * 0.7)
        # ESC strapped to each post, blue heat shrink, three phase wires up to the motor
        box('esc', (0.016, 0.034, 0.05), (px - 0.02, py - 0.02, 0.07), MAT['shrink_blue'], bevel=0.004, parent=g)
        for k, c in enumerate((-0.004, 0, 0.004)):
            wire('phase', [(px - 0.02 + c, py - 0.02, 0.095), (px - 0.008 + c, py - 0.01, 0.11), (px + c * 0.5, py, 0.118)], 0.0011, MAT['black_wire'], g)
    # controller: a flight-controller board between the packs, one status LED per channel
    box('controller', (0.05, 0.05, 0.0016), (0, -0.17, 0.0075), MAT['pcb'], bevel=0.0004, parent=g)
    box('mcu', (0.014, 0.014, 0.0018), (0.004, -0.168, 0.0092), MAT['plastic_black'], parent=g)
    box('imu', (0.006, 0.006, 0.0012), (-0.012, -0.158, 0.0089), MAT['plastic_black'], parent=g)
    for k, (lx, mat) in enumerate(((-0.014, MAT['led_green']), (-0.006, MAT['led_amber']))):
        box('status led', (0.003, 0.0016, 0.0012), (lx, -0.188, 0.0089), mat, parent=g)
    # two packs, A feeds motors 1-2, B feeds 3-4
    for lab, bx in (('A', -0.12), ('B', 0.12)):
        box(f'pack {lab}', (0.11, 0.04, 0.032), (bx, -0.175, 0.016 + 0.006), MAT['lipo'], bevel=0.005, parent=g)
        text(f'pack label {lab}', lab, 0.02, (bx - 0.03, -0.1955, 0.022), MAT['white_lettering'], rot=(math.radians(90), 0, 0), parent=g)
        box(f'xt60 {lab}', (0.016, 0.02, 0.01), (bx + 0.07, -0.165, 0.011), MAT['xt'], bevel=0.0015, parent=g)
        for s, mat in ((-0.005, MAT['red_wire']), (0.005, MAT['black_wire'])):
            wire('power', [(bx + 0.06, -0.17 + s, 0.03), (bx + 0.03, -0.09 + s, 0.05), (bx, -0.035 + s, 0.06)], 0.0022, mat, g)
    return g


def tablet(x, y, rot_z, screen_path, tilt=0.0, parent=None, w=0.25):
    """Flat on the bench (tilt 0), or leaning back on a folio stand at `tilt` radians from flat so the
    camera sees the screen face on."""
    img = bpy.data.images.load(screen_path, check_existing=True)
    h = w * img.size[1] / img.size[0]
    base = empty('tablet base', (x, y, BENCH_Z), (0, 0, rot_z), parent)
    if tilt:
        # the lower edge rests on a rubber lip; the folio panel props the back
        box('folio lip', (w + 0.03, 0.012, 0.010), (0, -(h + 0.016) / 2 * math.cos(tilt) - 0.004, 0.005), MAT['rubber'], bevel=0.002, parent=base)
        zc = (h + 0.016) / 2 * math.sin(tilt)
        p1 = Vector((0, 0.2 * h * math.cos(tilt) + 0.005 * math.sin(tilt), zc + 0.2 * h * math.sin(tilt) - 0.005 * math.cos(tilt)))
        p0 = Vector((0, p1.y + 0.55 * p1.z, 0.0))
        d = p1 - p0
        box('folio panel', (w * 0.86, 0.003, d.length), tuple((p0 + p1) / 2), MAT['plastic_black'], bevel=0.001,
            rot=(math.atan2(-d.y, d.z), 0, 0), parent=base)
    g = empty('tablet', (0, 0, (h + 0.016) / 2 * math.sin(tilt)), (tilt, 0, 0), base)
    box('tablet body', (w + 0.016, h + 0.016, 0.0065), (0, 0, 0.00325), MAT['alu_dark'], bevel=0.003, parent=g)
    box('tablet glass', (w + 0.012, h + 0.012, 0.0006), (0, 0, 0.0066), MAT['bezel'], parent=g)
    plane('tablet screen', w, h, (0, 0, 0.0071), image_material('tablet screen', screen_path, emission=SCREEN_GLOW * 0.92, gloss_over=True), parent=g)
    return g


def monitor(x, y, rot_z, screen_path, parent=None, w=0.60):
    g = empty('monitor', (x, y, BENCH_Z), (0, 0, rot_z), parent)
    img = bpy.data.images.load(screen_path, check_existing=True)
    h = w * img.size[1] / img.size[0]
    box('monitor foot', (0.24, 0.19, 0.008), (0, 0.02, 0.004), MAT['alu'], bevel=0.003, parent=g)
    box('monitor neck', (0.05, 0.02, 0.30), (0, 0.06, 0.16), MAT['alu'], bevel=0.004, parent=g)
    cz = 0.13 + h / 2 + 0.05
    box('monitor back', (w + 0.02, 0.03, h + 0.02), (0, 0.04, cz), MAT['alu_dark'], bevel=0.006, parent=g)
    box('monitor glass', (w + 0.012, 0.002, h + 0.012), (0, 0.024, cz), MAT['bezel'], parent=g)
    plane('monitor screen', w, h, (0, 0.0225, cz), image_material('monitor screen', screen_path, emission=SCREEN_GLOW, gloss_over=True), rot=(math.radians(90), 0, 0), parent=g)
    return g


def hoverbike_model(x, y, rot_z, spins, parent=None, s=1.0):
    """Scale model of the overlapped-rotor hoverbike in IJISRT23JUL645 (Fig 10 final design, Fig 11 load case,
    Fig 13 test article): a white box body with a raised seat deck, grey arm plates across the front and rear,
    four thin red band ducts in two overlapping pairs (the two rings of a pair at different heights so their
    discs overlap without touching), red motor mounts, BLDC cans and long 2-blade APC 15x10E-style props.
    +x is the front; the rider sits on the deck facing +x."""
    if 'saddle' not in MAT:
        MAT['saddle'] = principled('saddle leather', (0.075, 0.032, 0.018), 0.5, sheen=0.35, coat=0.15)
        MAT['plate_grey'] = principled('arm plate', (0.22, 0.225, 0.235), 0.42, metal=0.7)
        MAT['cowl'] = principled('instrument cowl', (0.30, 0.17, 0.55), 0.35, coat=0.6)
        MAT['smoke'] = principled('smoked screen', (0.02, 0.025, 0.03), 0.04, coat=1.0, alpha=0.55)
        MAT['vent'] = principled('vent', (0.01, 0.01, 0.012), 0.7)
    g = empty('hoverbike', (x, y, BENCH_Z), (0, 0, rot_z), parent)
    g.scale = (s, s, s)
    R = 0.075                      # duct inner radius (rotor D = 2R)
    XP, YP = 0.13, 0.064           # pair centres at x = +-XP; rings of a pair at y = +-YP (15 % disc overlap)
    BAND_H, BAND_T = 0.016, 0.0016
    ZB = 0.070                     # underside of the body
    # display stand
    box('display base', (0.30, 0.20, 0.01), (0, 0, 0.005), MAT['acrylic'], bevel=0.003, parent=g)
    cyl('display post', 0.006, ZB - 0.01, (0, 0, 0.01 + (ZB - 0.01) / 2), MAT['chrome'], seg=16, parent=g)
    cyl('display post flange', 0.016, 0.003, (0, 0, 0.0115), MAT['chrome'], seg=32, parent=g)
    # body: lower box with vents and a side hatch, a deck plate with wider middle, a stepped rear
    box('body', (0.20, 0.086, 0.046), (0, 0, ZB + 0.023), MAT['plastic_white'], bevel=0.003, parent=g)
    for k, zz in enumerate((ZB + 0.016, ZB + 0.030)):
        box('vent', (0.002, 0.050, 0.006), (0.1005, 0, zz), MAT['vent'], bevel=0.0008, parent=g)
    for sy in (-1, 1):
        box('side hatch', (0.060, 0.0016, 0.030), (-0.035, sy * 0.0435, ZB + 0.024), MAT['plastic_white'], bevel=0.0007, parent=g)
        for hx in (-0.062, -0.008):
            cyl('hatch screw', 0.0013, 0.001, (hx, sy * 0.0445, ZB + 0.036), MAT['chrome'], seg=10, rot=(math.radians(90), 0, 0), parent=g)
    ZD = ZB + 0.046
    box('deck', (0.24, 0.088, 0.007), (0, 0, ZD + 0.0035), MAT['plastic_white'], bevel=0.002, parent=g)
    box('deck wings', (0.10, 0.132, 0.006), (-0.01, 0, ZD + 0.0025), MAT['plastic_white'], bevel=0.002, parent=g)  # top 1 mm under the deck: no coplanar faces
    box('rear step', (0.07, 0.07, 0.012), (-0.085, 0, ZD + 0.013), MAT['plastic_white'], bevel=0.002, parent=g)
    # rider controls: saddle, tank hump, instrument cowl, windscreen, handlebar with grips, footpegs
    bpy.ops.mesh.primitive_uv_sphere_add(segments=40, ring_count=20, radius=1, location=(-0.03, 0, ZD + 0.0085))
    seat = bpy.context.object
    seat.name = 'saddle'
    seat.scale = (0.058, 0.021, 0.0105)
    bpy.ops.object.transform_apply(scale=True)
    finish(seat, MAT['saddle'], parent=g)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=40, ring_count=20, radius=1, location=(0.035, 0, ZD + 0.012))
    tank = bpy.context.object
    tank.name = 'tank hump'
    tank.scale = (0.035, 0.024, 0.014)
    bpy.ops.object.transform_apply(scale=True)
    finish(tank, MAT['plastic_white'], parent=g)
    box('instrument cowl', (0.016, 0.030, 0.012), (0.068, 0, ZD + 0.022), MAT['cowl'], bevel=0.003, rot=(0, math.radians(-30), 0), parent=g)
    box('windscreen', (0.002, 0.036, 0.026), (0.080, 0, ZD + 0.036), MAT['smoke'], bevel=0.0009, rot=(0, math.radians(-28), 0), parent=g)
    wire('handlebar', [(0.060, -0.040, ZD + 0.030), (0.064, -0.016, ZD + 0.026), (0.064, 0.016, ZD + 0.026), (0.060, 0.040, ZD + 0.030)], 0.0018, MAT['plastic_black'], g)
    cyl('steering post', 0.003, 0.02, (0.062, 0, ZD + 0.017), MAT['plastic_black'], seg=12, parent=g)
    for sy in (-1, 1):
        cyl('grip', 0.0028, 0.012, (0.060, sy * 0.046, ZD + 0.031), MAT['rubber'], seg=16, rot=(math.radians(90), 0, 0), parent=g)
        cyl('footpeg', 0.0022, 0.016, (0.0, sy * 0.073, ZD + 0.004), MAT['chrome'], seg=12, rot=(math.radians(90), 0, 0), parent=g)
    # frame: two square aluminium rails under the body, out to both arm plates
    for sy in (-0.032, 0.032):
        box('rail', (0.32, 0.007, 0.007), (0, sy, ZB - 0.0035), MAT['alu'], bevel=0.0006, parent=g)
    for i, sx in enumerate((-1, 1)):
        px = sx * XP
        box('arm plate', (0.050, 0.150, 0.004), (px, 0, ZB - 0.009), MAT['plate_grey'], bevel=0.0008, parent=g)
        for hy in (-0.05, -0.02, 0.02, 0.05):
            for hx in (-0.012, 0.012):
                cyl('plate bolt', 0.0014, 0.0015, (px + hx, hy, ZB - 0.0065), MAT['chrome'], seg=8, parent=g)
        for k, sy in enumerate((-1, 1)):
            py = sy * YP
            low = (i + k) % 2 == 0
            zr = ZB - 0.003 + (0.0 if low else BAND_H + 0.002)   # band bottom
            zp = zr + BAND_H * 0.55                                # prop plane, inside the band
            # band duct: thin-walled ring with rolled lips
            lathe('duct', [(R, zr), (R + BAND_T, zr), (R + BAND_T, zr + BAND_H), (R, zr + BAND_H), (R, zr)], MAT['duct_red'],
                  seg=128, loc=(px, py, 0), parent=g)
            for zz in (zr, zr + BAND_H):
                bpy.ops.mesh.primitive_torus_add(major_radius=R + BAND_T / 2, minor_radius=0.0011, major_segments=128, minor_segments=8, location=(px, py, zz))
                finish(bpy.context.object, MAT['duct_red'], parent=g)
            # three thin stays from the duct to the arm plate
            for a in (math.radians(sx * 90 + 0), math.radians(sx * 90 + 130), math.radians(sx * 90 - 130)):
                ox, oy = math.cos(a), math.sin(a)
                wire('duct stay', [(px + ox * 0.018, py + oy * 0.018, ZB - 0.007), (px + ox * (R - 0.001), py + oy * (R - 0.001), zr + 0.002)], 0.0009, MAT['alu'], g)
            # motor: red mount, black BLDC can with cooling slots, shaft, prop nut
            mz = ZB - 0.007
            cyl('motor mount', 0.013, zp - mz - 0.014, (px, py, mz + (zp - mz - 0.014) / 2), MAT['duct_red'], seg=32, bevel=0.0008, parent=g)
            cyl('motor can', 0.0105, 0.010, (px, py, zp - 0.009), MAT['motor'], seg=32, bevel=0.0006, parent=g)
            for q in range(6):
                a = 2 * math.pi * q / 6
                box('can slot', (0.0016, 0.004, 0.006), (px + 0.0104 * math.cos(a), py + 0.0104 * math.sin(a), zp - 0.009), MAT['vent'],
                    rot=(0, 0, a), parent=g)
            spin = empty('hover spin', (px, py, zp), (0, 0, (2 * i + k) * 0.9), g)
            spin['spin_dir'] = 1 if (i + k) % 2 == 0 else -1
            spin['rps'] = 7.0
            spins.append(spin)
            bv, bf = [], []
            for bi in range(2):
                v, f = aircraft.blade_mesh(R - 0.003, 0.007, 0.011, 0.006, bi, 2, twist_root=24, twist_tip=9, ns=10)
                off = len(bv)
                bv.extend(v)
                bf.extend(tuple(q + off for q in fc) for fc in f)
            pb = aircraft.make_obj('hover prop', bv, bf, None, [MAT['resin_dark']], angle=40)
            pb.parent = spin
            cyl('prop hub', 0.0055, 0.005, (0, 0, 0), MAT['resin_dark'], seg=20, parent=spin)
            cyl('prop nut', 0.0032, 0.005, (0, 0, 0.004), MAT['chrome'], seg=12, parent=spin)
    return g


def microphone(x, y, rot_z, parent=None):
    """Broadcast dynamic mic on a two-section desk boom, clamped to the back edge of the bench."""
    g = empty('microphone', (x, y, BENCH_Z), (0, 0, rot_z), parent)
    box('clamp', (0.045, 0.06, 0.05), (0, 0.0, 0.0), MAT['plastic_black'], bevel=0.004, parent=g)
    cyl('clamp post', 0.008, 0.08, (0, 0, 0.065), MAT['alu_dark'], seg=24, parent=g)
    j1 = Vector((0, 0, 0.10))
    j2 = Vector((0.06, -0.12, 0.40))
    j3 = Vector((0.12, -0.42, 0.36))
    for a, b in ((j1, j2), (j2, j3)):
        for off in (-0.012, 0.012):
            o = Vector((off, 0, 0))
            wire('boom tube', [tuple(a + o), tuple(b + o)], 0.0045, MAT['alu_dark'], g)
        wire('boom spring', [tuple(a + Vector((0, 0.01, 0.02))), tuple((a + b) / 2 + Vector((0, 0.0, 0.03))), tuple(b + Vector((0, 0.01, 0.02)))], 0.0018, MAT['chrome'], g)
    for p in (j1, j2, j3):
        cyl('boom knuckle', 0.014, 0.03, tuple(p), MAT['plastic_black'], seg=24, rot=(0, math.radians(90), 0), parent=g)
    head = empty('mic head', tuple(j3 + Vector((0, -0.01, -0.07))), (math.radians(-62), 0, 0), g)
    cyl('mic body', 0.031, 0.15, (0, 0, 0), MAT['motor'], seg=48, bevel=0.004, parent=head)
    cyl('mic foam', 0.035, 0.07, (0, 0, -0.10), MAT['foam'], seg=48, bevel=0.012, parent=head)
    cyl('mic yoke', 0.036, 0.01, (0, 0, 0.03), MAT['alu_dark'], seg=48, parent=head)
    wire('mic cable', [(0.0, 0.0, 0.08), (0.03, 0.05, 0.02), (0.1, 0.1, 0.004)], 0.0028, MAT['black_wire'], head)
    return g


def headphones(x, y, rot_z, parent=None):
    g = empty('headphones', (x, y, BENCH_Z), (0, 0, rot_z), parent)
    for sx in (-0.08, 0.08):
        cyl('cup', 0.045, 0.03, (sx, 0, 0.022), MAT['leather'], seg=48, bevel=0.008, rot=(0, math.radians(90), 0), parent=g)
        bpy.ops.mesh.primitive_torus_add(major_radius=0.035, minor_radius=0.012, location=(sx - math.copysign(0.02, sx), 0, 0.022), rotation=(0, math.radians(90), 0))
        finish(bpy.context.object, MAT['leather'], parent=g)
    wire('band', [(-0.08, 0, 0.05), (-0.07, 0.03, 0.12), (0, 0.04, 0.16), (0.07, 0.03, 0.12), (0.08, 0, 0.05)], 0.008, MAT['leather'], g)
    return g


def mug(x, y, parent=None):
    lathe('mug', [(0.0, 0.0), (0.04, 0.0), (0.042, 0.004), (0.042, 0.095), (0.039, 0.095), (0.038, 0.01), (0.0, 0.01)], MAT['mug'], 48, (x, y, BENCH_Z), parent)


def pencil(x, y, rot_z, parent=None):
    g = empty('pencil', (x, y, BENCH_Z + 0.004), (0, math.radians(90), rot_z), parent)
    cyl('pencil body', 0.0038, 0.16, (0, 0, 0), MAT['pencil'], seg=6, parent=g)
    cyl('pencil tip', 0.0038, 0.02, (0, 0, 0.09), MAT['wood'], seg=12, r2=0.0006, parent=g)


def ruler(x, y, rot_z, parent=None):
    box('steel rule', (0.30, 0.025, 0.0012), (x, y, BENCH_Z + 0.0006), MAT['alu'], rot=(0, 0, rot_z), parent=parent)


def book(x, y, rot_z, size, mat, z=None):
    w, d, t = size
    zz = BENCH_Z if z is None else z
    box('book cover', (w, d, t), (x, y, zz + t / 2), mat, bevel=0.0015, rot=(0, 0, rot_z))
    box('book pages', (w - 0.006, d - 0.004, t - 0.004), (x + 0.003 * math.cos(rot_z), y + 0.003 * math.sin(rot_z), zz + t / 2), MAT['pages'], rot=(0, 0, rot_z))
    return zz + t


def multimeter(x, y, rot_z):
    g = empty('multimeter', (x, y, BENCH_Z), (0, 0, rot_z))
    box('meter body', (0.09, 0.18, 0.045), (0, 0, 0.0225), MAT['meter'], bevel=0.008, parent=g)
    box('meter face', (0.07, 0.15, 0.002), (0, 0.0, 0.046), MAT['plastic_black'], bevel=0.002, parent=g)
    box('meter lcd', (0.055, 0.035, 0.001), (0, 0.045, 0.0475), MAT['bezel'], parent=g)
    cyl('meter knob', 0.018, 0.01, (0, -0.02, 0.052), MAT['plastic_black'], seg=32, bevel=0.002, parent=g)
    wire('probe red', [(0.03, -0.085, 0.03), (0.08, -0.15, 0.004), (0.16, -0.12, 0.004)], 0.0022, MAT['red_wire'], g)
    wire('probe black', [(0.01, -0.085, 0.03), (0.05, -0.17, 0.004), (0.14, -0.20, 0.004)], 0.0022, MAT['black_wire'], g)


def calipers(x, y, rot_z):
    g = empty('calipers', (x, y, BENCH_Z), (0, 0, rot_z))
    box('caliper beam', (0.22, 0.016, 0.0035), (0, 0, 0.00175), MAT['chrome'], bevel=0.0005, parent=g)
    box('caliper jaw', (0.012, 0.05, 0.0035), (-0.104, -0.025, 0.00175), MAT['chrome'], bevel=0.0005, parent=g)
    box('caliper slider', (0.05, 0.03, 0.008), (-0.03, -0.004, 0.004), MAT['chrome'], bevel=0.001, parent=g)
    box('caliper jaw 2', (0.012, 0.05, 0.0035), (-0.05, -0.03, 0.00175), MAT['chrome'], bevel=0.0005, parent=g)
    box('caliper lcd', (0.03, 0.014, 0.001), (-0.03, -0.004, 0.0085), MAT['bezel'], parent=g)


def screwdriver(x, y, rot_z):
    g = empty('screwdriver', (x, y, BENCH_Z + 0.011), (0, math.radians(90), rot_z))
    cyl('handle', 0.011, 0.09, (0, 0, 0), MAT['handle'], seg=6, bevel=0.003, parent=g)
    cyl('shaft', 0.0025, 0.10, (0, 0, 0.095), MAT['chrome'], seg=12, parent=g)


def spare_prop(x, y, rot_z, R=0.12):
    g = empty('spare prop', (x, y, BENCH_Z + 0.006), (0, 0, rot_z))
    bv, bf = [], []
    for bi in range(2):
        v, f = aircraft.blade_mesh(R, 0.012, 0.03, 0.016, bi, 2, twist_root=20, twist_tip=6, ns=10)
        off = len(bv)
        bv.extend(v)
        bf.extend(tuple(i + off for i in fc) for fc in f)
    pb = aircraft.make_obj('spare prop', bv, bf, None, [MAT['carbon']], angle=40)
    pb.parent = g
    cyl('prop hub', 0.014, 0.012, (0, 0, 0), MAT['carbon'], seg=24, parent=g)


def notebook(x, y, rot_z):
    box('notebook', (0.15, 0.21, 0.012), (x, y, BENCH_Z + 0.006), MAT['book_grey'], bevel=0.004, rot=(0, 0, rot_z))
    box('notebook band', (0.008, 0.212, 0.0125), (x + 0.05 * math.cos(rot_z), y + 0.05 * math.sin(rot_z), BENCH_Z + 0.006), MAT['plastic_black'], rot=(0, 0, rot_z))


def wire_coil(x, y, mat):
    for k in range(5):
        bpy.ops.mesh.primitive_torus_add(major_radius=0.045 - 0.002 * k, minor_radius=0.0018, location=(x, y, BENCH_Z + 0.002 + 0.0034 * k))
        finish(bpy.context.object, mat)


def build_gaps():
    """Between the stations the table is a working table, not a showroom: tools and books where they were
    left, set near the rim halfway between neighbouring stations."""
    mids = [(STATION_ANG[i] + STATION_ANG[i + 1]) / 2 for i in range(len(STATION_ANG) - 1)]

    def books3():
        z = book(0.0, 0.05, math.radians(4), (0.17, 0.24, 0.03), MAT['book_blue'])
        z = book(0.01, 0.05, math.radians(-3), (0.16, 0.23, 0.025), MAT['book_grey'], z)
        book(0.0, 0.05, math.radians(9), (0.15, 0.22, 0.02), MAT['book_red'], z)
    in_frame('gap 1', mids[0], books3, ox=0.0)
    in_frame('gap 2', mids[1], lambda: (multimeter(0.0, 0.10, math.radians(15)), wire_coil(0.02, -0.20, MAT['red_wire'])), ox=0.0)
    in_frame('gap 3', mids[2], lambda: (spare_prop(0.0, 0.10, math.radians(30)), screwdriver(0.02, -0.18, math.radians(-30))), ox=0.0)
    in_frame('gap 4', mids[3], lambda: (calipers(0.0, 0.05, math.radians(-20)), pencil(0.03, -0.20, math.radians(60))), ox=0.0)
    in_frame('gap 5', mids[4], lambda: notebook(0.0, 0.0, math.radians(-12)), ox=0.0)

    def books2():
        z = book(0.0, 0.12, math.radians(-6), (0.19, 0.25, 0.035), MAT['book_grey'])
        book(0.01, 0.12, math.radians(3), (0.17, 0.24, 0.03), MAT['book_blue'], z)
    in_frame('gap 6', mids[5], books2, ox=0.0)


# =============================================================== the stations
def build_stations(spins):
    I = IMG
    A = STATION_ANG

    # 1: eVTOL Sizer: the app on a laptop, and the six layouts it sizes as models in front of it
    def s1():
        laptop(0.24, 0.16, math.radians(-16), os.path.join(I, 'app2x.png'))
        # two staggered rows in front of the laptop, placed so that from the stop camera every model sits
        # below the screen's lower edge (the screen stays clear) and the rows step down towards the lens
        keys = ['liftcruise', 'tiltrotor', 'multicopter', 'hybrid', 'hybridPusher', 'sideBySide']
        spots = [(0.05, 0.05, 0.075), (0.15, 0.01, 0.075), (0.24, -0.04, 0.075),
                 (0.06, -0.02, 0.055), (0.14, -0.07, 0.055), (0.23, -0.11, 0.055)]
        for k, (mx, my, rod) in zip(keys, spots):
            scale_model(k, mx, my, math.radians(-150), 1 / 150, height=rod)

    # 2: dual-constraint sizing: the SSRN preprint, its convergence and crossover pages, and a battery module
    def s2():
        sheet('paper p1', os.path.join(I, 'ssrn_p-01.png'), 0.215, (0.02, 0.05, BENCH_Z + 0.0015), math.radians(6))
        sheet('paper p22', os.path.join(I, 'ssrn_p-22.png'), 0.215, (0.22, 0.14, BENCH_Z + 0.0025), math.radians(-8))
        sheet('paper p18', os.path.join(I, 'ssrn_p-18.png'), 0.215, (0.12, -0.16, BENCH_Z + 0.0035), math.radians(-18))
        battery_module(0.42, -0.02, math.radians(-28))
        pencil(0.26, -0.33, math.radians(28))
        ruler(-0.12, -0.22, math.radians(14))

    # 3: fault propagation: four-motor rig on two channels, the propagation diagram on a tablet
    def s3():
        dep_rig(0.16, 0.16, math.radians(-10), spins)
        tablet(0.43, -0.11, math.radians(-22), os.path.join(I, 'scr_fault.png'), tilt=math.radians(64), w=0.27)

    # 4: hoverbike: scale model and the paper's CFD and FEA pages
    def s4():
        hoverbike_model(0.30, 0.10, math.radians(-28), spins, s=1.0)
        sheet('hover p4', os.path.join(I, 'hov_p-04.png'), 0.205, (-0.02, -0.06, BENCH_Z + 0.0015), math.radians(10))
        sheet('hover p5', os.path.join(I, 'hov_p-05.png'), 0.205, (0.18, -0.24, BENCH_Z + 0.0025), math.radians(-14))

    # 5: courses: SysML v2 course on the monitor, AI Superuser Studio on a tablet
    def s5():
        monitor(0.20, 0.30, math.radians(-14), os.path.join(I, 'scr_sysmlv2_2x.png'), w=0.60)
        tablet(0.36, 0.06, math.radians(-26), os.path.join(I, 'scr_ccd4010_2x.png'), tilt=math.radians(66), w=0.28)
        mug(0.02, -0.12)

    # 6: AI video generator and its podcast studio: the studio's storyboard on a monitor, a broadcast mic on
    #    its boom, headphones
    def s6():
        # the monitor right of centre in the stop's picture, the mic boom swinging in from its left (not
        # across the screen), headphones in the right foreground
        monitor(0.40, 0.32, math.radians(-14), os.path.join(I, os.environ.get('AVG_SCREEN', 'scr_avg_board_2x.png')), w=0.52)
        microphone(0.02, 0.30, math.radians(-40))
        headphones(0.66, -0.10, math.radians(-30))

    # 7: Founders Frequency: the student app on two phones (the founders, an answer with its sources), the
    #    faculty portal's historical profiles on a tablet
    def s7():
        phone(0.06, 0.00, math.radians(-8), os.path.join(I, os.environ.get('FF_PHONE_A', 'ff_home.png')))
        phone(0.18, 0.05, math.radians(-14), os.path.join(I, os.environ.get('FF_PHONE_B', 'ff_answer.png')))
        tablet(0.44, 0.08, math.radians(-24), os.path.join(I, os.environ.get('FF_PORTAL', 'ff_portal.png')), tilt=math.radians(64), w=0.26)

    for k, fn in enumerate((s1, s2, s3, s4, s5, s6, s7)):
        in_frame(f'station {k + 1}', A[k], fn)


# =============================================================== the aircraft
def build_aircraft():
    geo = json.load(open(os.path.join(GEO, 'liftcruise.json')))
    root, sp = aircraft.build(geo, aircraft_materials(MAT, geo, 'eVTOL', True), 'eVTOL', seg=72, detail=True, lights=True)
    ax, ay = AIRCRAFT_AT
    root.location = (ax, ay, -aircraft.ground_offset(geo))
    return geo, sp


# =============================================================== camera
def look_at(cam, eye, target, roll=0.0):
    cam.location = eye
    d = Vector(target) - Vector(eye)
    cam.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
    cam.rotation_euler.rotate_axis('Z', roll)


# Each stop frames its screen or model large on the right half (the words sit on the left), focused on
# the screen itself, deep enough (f/5.6 to f/8) that the whole screen is sharp.
#           eye (dx, y, dz)         target (dx, y, dz)       lens  f-stop  focus (dx, y, dz)
VIEWS = [((-0.30, -0.62, 0.36), (0.10, 0.14, 0.12), 40.0, 5.6, (0.24, 0.32, 0.12)),    # laptop screen
         ((-0.28, -0.80, 0.50), (0.16, 0.00, 0.00), 40.0, 5.6, (0.12, -0.02, 0.0)),    # preprint pages
         ((-0.30, -1.00, 0.42), (0.10, 0.06, 0.10), 40.0, 6.3, (0.30, 0.02, 0.10)),    # rig and tablet
         ((-0.20, -0.78, 0.40), (0.26, 0.06, 0.10), 40.0, 5.6, (0.30, 0.10, 0.10)),    # hoverbike
         ((-0.50, -1.15, 0.44), (-0.08, 0.14, 0.27), 40.0, 6.3, (0.30, 0.26, 0.30)),   # monitor and tablet
         ((-0.30, -1.05, 0.44), (0.22, 0.14, 0.22), 40.0, 5.6, (0.40, 0.30, 0.28)),    # video studio
         ((-0.36, -0.92, 0.32), (0.02, 0.06, 0.11), 36.0, 2.8, (0.20, 0.05, 0.10))]    # phones and portal


def station_view(i):
    """Stop camera for station i, from its VIEWS row (station-local: x along the rim, y towards the wall)."""
    th = STATION_ANG[i]
    (ex, ey, ez), (tx, ty, tz), lens, fstop, (fx, fy, fz) = VIEWS[i]
    w = lambda p: local_to_world(th, (p[0], p[1], BENCH_Z + p[2]))
    return w((ex, ey, ez)), w((tx, ty, tz)), lens, fstop, w((fx, fy, fz))


def orbit(a_deg, r, z):
    cx, cy = TABLE_C
    return (cx + r * math.cos(math.radians(a_deg)), cy + r * math.sin(math.radians(a_deg)), z)


def build_camera():
    cd = bpy.data.cameras.new('film')
    cd.sensor_width = 36.0
    cd.dof.use_dof = True
    cam = bpy.data.objects.new('film', cd)
    link(cam)
    SC.camera = cam
    focus = empty('focus')
    cd.dof.focus_object = focus
    keys = []
    cx, cy = TABLE_C
    # hero: low in the hangar, the aircraft three-quarter front
    keys.append((STOPS[0], (-3.0, 1.2, 0.72), (5.3, 12.6, 2.6), 30.0, 5.6, (4.0, 9.0, 1.5)))
    # turn away from the aircraft, rise, and find the round table glowing in the dark
    keys.append((84, (-3.2, 0.4, 1.6), (4.0, -1.6, 1.5), 30.0, 4.0, (3.0, -2.0, 1.2)))
    keys.append((140, (1.2, -6.4, 2.9), (6.2, -2.8, 1.5), 30.0, 4.0, (5.2, -3.4, 1.1)))
    for i in range(len(STATION_ANG)):
        eye, tgt, lens, fstop, foc = station_view(i)
        keys.append((STOPS[i + 1], eye, tgt, lens, fstop, foc))
        if i < len(STATION_ANG) - 1:
            # mid-move: rise a little and pull back, like a crane following the rim
            th = (STATION_ANG[i] + STATION_ANG[i + 1]) / 2
            w = lambda p: local_to_world(th, p)
            keys.append(((STOPS[i + 1] + STOPS[i + 2]) // 2, w((-0.62, -1.62, BENCH_Z + 0.74)), w((-0.15, 0.1, BENCH_Z + 0.08)),
                         38.0, 2.4, w((0.0, 0.0, BENCH_Z + 0.05))))
    # pull back and up from the last station to the whole certificate wall, the stations below it
    wall_stop, portrait_stop = STOPS[-2], STOPS[-1]
    keys.append((900, (cx + 2.2, cy - 4.9, 1.9), (cx + 0.5, cy, 2.0), 30.0, 5.6, (cx + 0.5, cy, 2.0)))
    keys.append((wall_stop, (cx, cy - 3.48, 2.0), (cx, cy, 2.26), 32.0, 8.0, (cx, cy - 0.09, 2.26)))
    # round the end of the wall to its other face: the portrait
    pxc, pyc, pzc = PORTRAIT['centre']
    pw, ph = PORTRAIT['size']
    zmid = (PORTRAIT['plaque_z'] - 0.06 + pzc + ph / 2 + 0.24) / 2     # plaque bottom to frame top
    r_end = 4.5
    n = 8
    for k in range(1, n):
        # a crane move round the +x end: out and up at the middle, so the whole table and both faces of the
        # wall are in frame while the camera passes the end of the wall, then in to the portrait
        f = wall_stop + round(k * (portrait_stop - wall_stop) / n)
        u = k / n
        sw = math.sin(math.pi * u)
        a = -90 + 180 * u
        r = 3.48 + (r_end - 3.48) * u + 2.2 * sw
        z = 2.0 + (zmid - 2.0) * u + 1.8 * sw        # high over the end, so the wall reads from above, not as a post
        tgt = (cx - 0.12 * u, cy, 2.26 + (zmid - 2.26) * u - 1.0 * sw)
        keys.append((f, orbit(a, r, z), tgt, 32.0 + 8.0 * u - 6.0 * sw, 5.6, tgt))
    keys.append((portrait_stop, (cx - 0.12, cy + r_end, zmid), (cx - 0.12, cy, zmid), 40.0, 8.0, (pxc, pyc, pzc)))
    # the orbit keys are close together and swing far, which drags the held frames of the wall and the
    # portrait by ~0.6 mm: hold each for three frames (DWELL keys get flat handles like the stops)
    for stop, d in ((wall_stop, 3), (portrait_stop, -3)):
        k = next(k for k in keys if k[0] == stop)
        keys.append((stop + d,) + k[1:])
        DWELL.add(stop + d)
    keys.sort(key=lambda k: k[0])
    for fr, eye, tgt, lens, fstop, foc in keys:
        look_at(cam, eye, tgt)
        cam.keyframe_insert('location', frame=fr)
        cam.keyframe_insert('rotation_euler', frame=fr)
        cd.lens = lens
        cd.keyframe_insert('lens', frame=fr)
        cd.dof.aperture_fstop = fstop
        cd.dof.keyframe_insert('aperture_fstop', frame=fr)
        focus.location = foc
        focus.keyframe_insert('location', frame=fr)
    return cam


def all_fcurves(obj_or_data):
    ad = obj_or_data.animation_data
    if not ad or not ad.action:
        return []
    act = ad.action
    if hasattr(act, 'fcurves'):
        return list(act.fcurves)
    out = []  # Blender 5 layered actions
    for layer in act.layers:
        for strip in layer.strips:
            for cb in strip.channelbags:
                out.extend(cb.fcurves)
    return out


def ease_holds():
    """The camera comes to a complete stop at every station (so the held frame is sharp) and passes smoothly
    through the in-between keys. Stop keys get flat handles a third of the way to their neighbours."""
    stops = set(STOPS) | DWELL
    for ob in (SC.camera, SC.camera.data, bpy.data.objects['focus']):
        for fc in all_fcurves(ob):
            kps = fc.keyframe_points
            for kp in kps:
                kp.interpolation = 'BEZIER'
                kp.handle_left_type = kp.handle_right_type = 'AUTO_CLAMPED'
            fc.update()
            for n, kp in enumerate(kps):
                if int(round(kp.co[0])) not in stops:
                    continue
                kp.handle_left_type = kp.handle_right_type = 'FREE'
                f, v = kp.co
                left = (f - kps[n - 1].co[0]) / 3 if n > 0 else 8.0
                right = (kps[n + 1].co[0] - f) / 3 if n + 1 < len(kps) else 8.0
                kp.handle_left = (f - left, v)
                kp.handle_right = (f + right, v)
            fc.update()


def unwrap_rotation():
    for fc in all_fcurves(SC.camera):
        if fc.data_path != 'rotation_euler':
            continue
        prev = None
        for kp in fc.keyframe_points:
            if prev is not None:
                while kp.co[1] - prev > math.pi:
                    kp.co[1] -= 2 * math.pi
                while kp.co[1] - prev < -math.pi:
                    kp.co[1] += 2 * math.pi
            prev = kp.co[1]
        fc.update()


def animate_spins(spins):
    """Props on the bench turn at a steady rate the whole film; motion blur draws them as discs."""
    end = STOPS[-1]
    for s in spins:
        rps = s.get('rps', 6.0)
        d = s.get('spin_dir', 1)
        s.rotation_mode = 'XYZ'
        z0 = s.rotation_euler.z
        s.rotation_euler.z = z0
        s.keyframe_insert('rotation_euler', index=2, frame=0)
        s.rotation_euler.z = z0 + d * 2 * math.pi * rps * end / FPS
        s.keyframe_insert('rotation_euler', index=2, frame=end)
        for fc in all_fcurves(s):
            for kp in fc.keyframe_points:
                kp.interpolation = 'LINEAR'
            fc.extrapolation = 'LINEAR'          # turning before frame 0 too, so the first frame blurs fully
        # a hangar rotor blade sweeps ~150 degrees while the shutter is open: one linear motion step would
        # cut across the disc, so sample the turn finely (2^(6-1) = 32 steps); the slow bench props are fine
        if rps > 10:
            for ob in [s] + list(s.children_recursive):
                ob.cycles.motion_steps = 6


def loop_opening(n, outdir):
    """The opening stop's loop: camera, focus and sky held at the first frame, only the rotors turning.
    n frames at 20 rev/s is a whole number of turns when n is a multiple of 6 (48 = 40 turns), so the clip
    loops without a seam; the page plays it over the opening still."""
    assert n % 6 == 0, 'n must be a multiple of 6 for a seamless loop'
    f0 = STOPS[0]
    SC.frame_set(f0)
    cam = SC.camera
    focus = cam.data.dof.focus_object
    held = (cam.matrix_world.copy(), cam.data.lens, cam.data.dof.aperture_fstop, focus.matrix_world.copy())
    for ob in (cam, cam.data, focus):
        ob.animation_data_clear()
    if SC.world.node_tree.animation_data:
        SC.world.node_tree.animation_data_clear()
    ev = SC.view_settings.exposure                   # the morning film rides the exposure: hold it too
    ad = SC.animation_data
    if ad and ad.action:
        try:                                         # Blender 4.4+: f-curves live in the slot's channel bag
            from bpy_extras import anim_utils
            fcs = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot).fcurves
        except (ImportError, AttributeError):
            fcs = ad.action.fcurves
        for fc in [fc for fc in fcs if 'view_settings' in fc.data_path]:
            fcs.remove(fc)
    SC.view_settings.exposure = ev
    cam.matrix_world, cam.data.lens, cam.data.dof.aperture_fstop, focus.matrix_world = held
    for k in range(n):
        SC.frame_set(f0 + k)
        SC.render.filepath = os.path.join(outdir, f'f_{k:04d}.png')
        bpy.ops.render.render(write_still=True)


# =============================================================== render settings
def render_settings(device, res, samples):
    r = SC.render
    r.engine = 'CYCLES'
    r.fps = FPS
    SC.frame_start, SC.frame_end = 0, STOPS[-1]
    r.resolution_x = res
    r.resolution_y = round(res * 9 / 16)
    r.resolution_percentage = 100
    r.use_motion_blur = True
    r.motion_blur_shutter = 0.5
    r.film_transparent = False
    c = SC.cycles
    c.samples = samples
    c.use_adaptive_sampling = True
    c.adaptive_threshold = 0.02
    c.use_denoising = True
    try:
        c.denoiser = 'OPENIMAGEDENOISE'
    except Exception:
        pass
    c.max_bounces = 8
    c.glossy_bounces = 4
    c.transmission_bounces = 4
    c.volume_bounces = 0
    c.caustics_reflective = False
    c.caustics_refractive = False
    c.blur_glossy = 1.0
    c.sample_clamp_indirect = 6.0
    if device == 'CPU':
        c.device = 'CPU'
        r.threads_mode = 'FIXED'
        r.threads = int(arg('--threads', '32'))
    else:
        prefs = bpy.context.preferences.addons['cycles'].preferences
        prefs.compute_device_type = device
        prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type == device
        c.device = 'GPU'
    vs = SC.view_settings
    vs.view_transform = 'AgX'
    for look in ('AgX - Medium High Contrast', 'Medium High Contrast', 'AgX - Punchy'):
        try:
            vs.look = look
            break
        except Exception:
            continue
    vs.exposure = float(arg('--exposure', '0.0'))
    if LIGHT == 'morning' and arg('--exposure') is None:
        # like a camera operator riding the iris: darker facing the sunlit doors, opened up at the table
        for fr, ev in ((STOPS[0], -0.8), (84, -0.6), (140, float(os.environ.get('TABLE_EV', '0.8')))):
            vs.exposure = ev
            vs.keyframe_insert('exposure', frame=fr)
    r.image_settings.file_format = 'PNG'
    r.image_settings.color_depth = '8'
    r.image_settings.compression = 30


def visible_frames(roots):
    """Frames in which any screen under the named station empties (or a mesh named outright, such as
    'painting') shows on the picture (bounding box, more
    than a few pixels at 1920, occlusion ignored): what to re-render after one of those screens changes."""
    from bpy_extras.object_utils import world_to_camera_view

    def under(o):
        while o.parent:
            o = o.parent
            if o.name in roots:
                return True
        return False
    obs = [o for o in bpy.data.objects if o.type in ('MESH', 'FONT') and (o.name in roots or ('screen' in o.name and under(o)))]
    frames = []
    for f in range(STOPS[-1] + 1):
        SC.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        cam = SC.camera.matrix_world.translation
        for o in obs:
            mw = o.matrix_world
            pts = [world_to_camera_view(SC, SC.camera, mw @ Vector(c)) for c in o.bound_box]
            pts = [p for p in pts if p.z > 0]
            if not pts:
                continue
            x0, x1 = max(0.0, min(p.x for p in pts)), min(1.0, max(p.x for p in pts))
            y0, y1 = max(0.0, min(p.y for p in pts)), min(1.0, max(p.y for p in pts))
            if not (x1 > x0 and y1 > y0 and (x1 - x0) * 1920 * (y1 - y0) * 1080 > 4):
                continue
            centre = mw @ (sum((Vector(c) for c in o.bound_box), Vector()) / 8)
            if not o.name.startswith('wall'):                # a wall face is a box: the rays alone decide
                normal = (mw.to_3x3() @ Vector((0, 0, 1))).normalized()
                if normal.dot(cam - centre) <= 0:
                    continue                                 # seen from behind: the device's back, not the screen
            seen = False
            bb = [Vector(c) for c in o.bound_box]
            lo = Vector((min(c.x for c in bb), min(c.y for c in bb), min(c.z for c in bb)))
            hi = Vector((max(c.x for c in bb), max(c.y for c in bb), max(c.z for c in bb)))
            grid = [mw @ Vector((lo.x + (hi.x - lo.x) * (i + 0.5) / 6, lo.y + (hi.y - lo.y) * (j + 0.5) / 6, lo.z + (hi.z - lo.z) * (k + 0.5) / 6))
                    for i in range(6) for j in range(6) for k in range(6)
                    if sum(1 for (n, a, b) in ((i, lo.x, hi.x), (j, lo.y, hi.y), (k, lo.z, hi.z)) if b - a < 0.05 and n != 2) == 0]
            for c in o.bound_box:                            # rays to the centre, to points near the corners and to a grid
                q = mw @ Vector(c)
                q = centre + (q - centre) * 0.85
                for tgt in [q, centre] + (grid if c is o.bound_box[0] else []):
                    d = tgt - cam
                    hit, loc, _n, _i, _o, _m = SC.ray_cast(dg, cam, d.normalized(), distance=d.length)
                    if not hit or (loc - cam).length >= d.length - 0.005 or (_o is not None and _o.name == o.name):
                        seen = True
                        break
                if seen:
                    break
            if seen:
                frames.append(f)
                break
    for st in [STOPS[k + 1] for k in range(len(STATION_ANG)) if f'station {k + 1}' in roots]:
        if st not in frames:
            print('SCREENS WARNING: the station stop', st, 'does not count as showing its screens: the check is wrong')
    if 'painting' in roots and STOPS[-1] not in frames:
        print('SCREENS WARNING: the portrait stop does not count as showing the painting: the check is wrong')
    runs, a = [], None
    for k, f in enumerate(frames):
        if a is None:
            a = f
        if k + 1 == len(frames) or frames[k + 1] != f + 1:
            runs.append(f'{a}:{f}')
            a = None
    print('SCREENS', len(obs), 'objects; visible in', len(frames), 'frames:', ' '.join(runs))
    SC.frame_set(0)


def hotspots():
    """Rectangles (0..1, from the picture's top-left) that each framed certificate covers in the held frame
    of the wall stop, for the page's click targets."""
    from bpy_extras.object_utils import world_to_camera_view
    SC.frame_set(STOPS[-2])
    cam = SC.camera
    out = []
    for cid, (x, y, z), w, h in CERT_FRAMES:
        us, vs = [], []
        for dx in (-w / 2, w / 2):
            for dz in (-h / 2, h / 2):
                p = world_to_camera_view(SC, cam, Vector((x + dx, y, z + dz)))
                us.append(p.x)
                vs.append(1.0 - p.y)
        out.append({'id': cid, 'stop': len(STOPS) - 2, 'x': round(min(us), 4), 'y': round(min(vs), 4),
                    'w': round(max(us) - min(us), 4), 'h': round(max(vs) - min(vs), 4)})
    SC.frame_set(0)
    return out


# =============================================================== main
def main():
    make_materials()
    if LIGHT == 'morning':
        make_morning_materials()
    build_world()
    build_hangar()
    build_table()
    build_gallery_wall()
    build_light_ring()
    build_lamps()
    spins = []
    build_stations(spins)
    build_gaps()
    geo, rotors = build_aircraft()
    for r in rotors:
        r['rps'] = 20.0               # hover speed: motion blur turns the blades into discs
    spins += rotors
    if LIGHT == 'morning':
        build_morning()
    build_camera()
    unwrap_rotation()
    ease_holds()
    animate_spins(spins)
    render_settings(arg('--device', 'CPU'), int(arg('--res', '960')), int(arg('--samples', '48')))
    json.dump({'fps': FPS, 'frames': STOPS[-1] + 1, 'stops': STOPS, 'aircraft': 'liftcruise',
               'mtow': geo.get('mtow'), 'payload': geo.get('payload'), 'hotspots': hotspots()},
              open(os.path.join(WORK, 'film.json'), 'w'), indent=1)
    if arg('--save'):
        bpy.ops.wm.save_as_mainfile(filepath=arg('--save'))
    if arg('--still') is not None:
        SC.frame_set(int(arg('--still')))
        SC.render.filepath = arg('--out')
        bpy.ops.render.render(write_still=True)
    if arg('--check'):
        # guard: the camera must be still at every stop (< 0.5 mm and < 0.01 deg while the shutter is open)
        cam = SC.camera
        bad = 0
        for f in STOPS:
            pos, rot = [], []
            # what the shutter sees: a quarter frame either side of the stop (motion blur shutter = 0.5)
            for g in (f - 0.25, f, f + 0.25):
                if g < 0 or g > STOPS[-1]:
                    continue
                SC.frame_set(int(math.floor(g)), subframe=g - math.floor(g))
                pos.append(cam.matrix_world.translation.copy())
                rot.append(cam.matrix_world.to_quaternion())
            dp = max((pos[k + 1] - pos[k]).length for k in range(len(pos) - 1))
            # q and -q are the same orientation (a camera facing -y sits where the sign flips): fold the angle
            dr = max(math.degrees(min(a, 2 * math.pi - a)) for a in (rot[k].rotation_difference(rot[k + 1]).angle for k in range(len(rot) - 1)))
            ok = dp < 0.0005 and dr < 0.01
            bad += 0 if ok else 1
            print(f'STOP {f}: moves {dp * 1000:.3f} mm, turns {dr:.4f} deg within the shutter -> {"ok" if ok else "MOVING"}')
        print('STOPS', 'ok' if not bad else f'{bad} moving')
    if arg('--visible'):
        visible_frames(set(arg('--visible').split(',')))
    if arg('--loop'):
        loop_opening(int(arg('--loop')), arg('--outdir'))
    if arg('--frames'):
        for f in (int(v) for v in arg('--frames').split(',')):
            SC.frame_set(f)
            SC.render.filepath = os.path.join(arg('--outdir'), f'f_{f:04d}.png')
            bpy.ops.render.render(write_still=True)
    if arg('--range'):
        a0, a1 = (int(v) for v in arg('--range').split(':'))
        SC.frame_start, SC.frame_end = a0, a1
        SC.frame_step = 1
        SC.render.use_overwrite = False
        SC.render.use_placeholder = False
        SC.render.filepath = os.path.join(arg('--outdir'), 'f_####')
        bpy.ops.render.render(animation=True)
    if arg('--anim'):
        # preview of the camera path: every Nth frame into a folder
        SC.frame_step = int(arg('--step', '12'))
        SC.render.filepath = os.path.join(arg('--anim'), 'f_####')
        bpy.ops.render.render(animation=True)
    if arg('--views'):
        # look-dev: render named views from a JSON list, without the camera animation
        cam = SC.camera
        cam.animation_data_clear()
        cam.data.animation_data_clear()
        foc = bpy.data.objects['focus']
        foc.animation_data_clear()
        for v in json.load(open(arg('--views'))):
            SC.frame_set(int(v.get('frame', 0)))
            look_at(cam, v['eye'], v['target'], math.radians(v.get('roll', 0)))
            cam.data.lens = v.get('lens', 40)
            cam.data.dof.aperture_fstop = v.get('fstop', 4)
            foc.location = v.get('focus', v['target'])
            SC.render.filepath = os.path.join(arg('--outdir'), v['name'] + '.png')
            bpy.ops.render.render(write_still=True)


main()
