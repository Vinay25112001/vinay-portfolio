#!/usr/bin/env python3
"""Add a phone rendition to an encoded film: a 720 x 1080 upright cut of every frame.

    python3 tools/film/portrait.py <frames dir> <site media dir> <index.html> [--tag day]

A phone held upright shows only a narrow slice of the 16:9 frame: the page scales the frame to the screen's
height and slides it sideways to keep the subject of each stop in view (the stops' data-focus, eased
between stops). The full renditions spend most of their pixels, and the phone most of its decoding, on
the parts that are cut off. This cuts, from the 1920 x 1080 frames, the 720 px wide window around that
same focus, at the full 1080 px height: sharper on a phone than the 1280 rendition (1080 rows, not 720)
and lighter to decode (0.78 megapixels a frame, not 0.92).

It encodes film-portrait.mp4 (film-day-portrait.mp4 with --tag day) like encode.py (H.264, keyframe every GOP frames, no B-frames) and adds it to
film.json as one more rendition with "crop": {"of": 1920, "x": [left edge of the window, per frame]}, and
the stops' focus it was cut for ("focus"), so the page can check that its stops have not moved since.
Run it after encode.py, which rewrites film.json without it.
"""
import os
import re
import subprocess
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from encode import GOP, avcc_box, packets  # noqa: E402

FULL_W, H, CUT_W, CRF = 1920, 1080, 720, 20


def stops_from_page(html):
    """The stops' frames and focus, in page order, from the film's <article class="stop ..."> tags."""
    tags = re.findall(r'<article class="stop[^"]*"[^>]*>', open(html).read())
    out = []
    for t in tags:
        fr, fo = re.search(r'data-frame="(\d+)"', t), re.search(r'data-focus="([\d.]+)"', t)
        out.append((int(fr.group(1)), float(fo.group(1)) if fo else 0.5))
    return out


def focus_for(f, stops):
    """Same as focusFor() in film.js: the focus eased linearly from one stop to the next."""
    for i in range(len(stops) - 1):
        if f <= stops[i + 1][0]:
            t = max(0.0, (f - stops[i][0]) / (stops[i + 1][0] - stops[i][0]))
            return stops[i][1] + (stops[i + 1][1] - stops[i][1]) * t
    return stops[-1][1]


def main():
    frames, media, html = sys.argv[1], sys.argv[2], sys.argv[3]
    tag = sys.argv[sys.argv.index('--tag') + 1] if '--tag' in sys.argv else ''
    stem = 'film-' + tag if tag else 'film'
    jpath = os.path.join(media, stem + '.json')
    import json
    film = json.load(open(jpath))
    stops = stops_from_page(html)
    if [s[0] for s in stops] != film['stops']:
        raise SystemExit(f'the page stops {[s[0] for s in stops]} differ from {jpath} {film["stops"]}')
    n = film['frames']
    xs = [min(FULL_W - CUT_W, max(0, round(focus_for(f, stops) * FULL_W - CUT_W / 2))) for f in range(n)]
    mp4 = os.path.join(media, f'{stem}-portrait.mp4')
    enc = subprocess.Popen(
        ['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{CUT_W}x{H}', '-framerate', str(film['fps']),
         '-i', '-', '-c:v', 'libx264', '-preset', 'slow', '-crf', str(CRF), '-tune', 'film', '-pix_fmt', 'yuv420p',
         '-profile:v', 'high', '-level', '4.1', '-g', str(GOP), '-keyint_min', str(GOP), '-sc_threshold', '0', '-bf', '0',
         '-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709', '-movflags', '+faststart', '-an', mp4],
        stdin=subprocess.PIPE)
    for f in range(n):
        im = Image.open(os.path.join(frames, f'f_{f:04d}.png')).convert('RGB')
        if im.size != (FULL_W, H):
            raise SystemExit(f'frame {f} is {im.size}, expected {(FULL_W, H)}')
        enc.stdin.write(im.crop((xs[f], 0, xs[f] + CUT_W, H)).tobytes())
    enc.stdin.close()
    if enc.wait():
        raise SystemExit('ffmpeg failed')
    desc, pk = avcc_box(mp4), packets(mp4)
    if len(pk) != n or [i for i, p in enumerate(pk) if p[2]] != list(range(0, n, GOP)):
        raise SystemExit(f'{mp4}: wrong packet count or keyframe spacing')
    import base64
    rend = {'w': CUT_W, 'h': H, 'src': os.path.basename(mp4), 'bytes': os.path.getsize(mp4),
            'codec': 'avc1.%02x%02x%02x' % (desc[1], desc[2], desc[3]), 'description': base64.b64encode(desc).decode(),
            'crop': {'of': FULL_W, 'x': xs}, 'focus': [s[1] for s in stops], 'packets': pk}
    film['renditions'] = [r for r in film['renditions'] if 'crop' not in r] + [rend]
    with open(jpath, 'w') as fh:
        json.dump(film, fh, separators=(',', ':'))
    print(f'{mp4}: {os.path.getsize(mp4) / 1e6:.1f} MB, {n} frames; {jpath} updated')


if __name__ == '__main__':
    main()
