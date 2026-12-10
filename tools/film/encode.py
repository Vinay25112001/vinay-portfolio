#!/usr/bin/env python3
"""Encode the rendered long take for the scroll player.

    python3 tools/film/encode.py <frames dir> <site media dir> [--film <film.json>] [--stills <dir>]
                                 [--tag day] [--loop <dir>]

For each width it writes film-<w>.mp4: H.264, a keyframe every GOP frames, no B-frames (decode order =
display order, so the browser can decode any frame from the keyframe before it). It then writes
film.json: the stop frames, the file size, the avcC decoder description and, for every frame, the byte
offset and size of its sample inside the mp4, so the page can feed samples straight to WebCodecs while
the file is still downloading. The same mp4 plays in a <video> element where WebCodecs is missing.
It also writes one WebP still per stop and og-card.jpg for link previews. The stills are what the page
shows while the scroll rests on a stop (and with reduced motion), so screen text reads sharply: give
--stills a folder of the stop frames rendered larger (f_NNNN.png, e.g. 2560 wide) to use those instead.
--tag day names everything for the light-mode film (film-day-<w>.mp4, film-day.json, stills/day-stop-N)
and leaves og-card.jpg alone. --loop <dir> also encodes the opening stop's loop (the rotors turning,
f_NNNN.png) as loop.mp4 (loop-day.mp4 with --tag day), which the page plays over the opening still.
"""
import base64
import json
import os
import struct
import subprocess
import sys

GOP = 12
RENDITIONS = [(1920, 20), (1280, 22)]  # width, x264 crf


def run(cmd):
    subprocess.run(cmd, check=True)


def avcc_box(mp4):
    """The avcC payload (AVCDecoderConfigurationRecord) from the mp4's sample description."""
    with open(mp4, 'rb') as f:
        data = f.read(4 << 20)  # moov sits at the front (faststart)
    i = data.find(b'avcC')
    if i < 4:
        raise SystemExit(f'no avcC box in {mp4}')
    size = struct.unpack('>I', data[i - 4:i])[0]
    return data[i + 4:i - 4 + size]


def packets(mp4):
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                          'packet=pts,dts,pos,size,flags', '-of', 'json', mp4],
                         check=True, capture_output=True, text=True).stdout
    pk = json.loads(out)['packets']
    pk.sort(key=lambda p: int(p['pts']))
    dts = [int(p['dts']) for p in pk]
    if dts != sorted(dts):
        raise SystemExit('decode order differs from display order: B-frames crept in')
    return [[int(p['pos']), int(p['size']), 1 if 'K' in p['flags'] else 0] for p in pk]


def main():
    frames, media = sys.argv[1], sys.argv[2]
    tag = sys.argv[sys.argv.index('--tag') + 1] if '--tag' in sys.argv else ''
    stem, sstem = ('film-' + tag, tag + '-stop') if tag else ('film', 'stop')
    film = json.load(open(sys.argv[sys.argv.index('--film') + 1])) if '--film' in sys.argv else \
        json.load(open(os.path.join(os.path.dirname(os.path.abspath(frames)), 'film.json')))
    n = len([f for f in os.listdir(frames) if f.startswith('f_') and f.endswith('.png')])
    if n != film['frames']:
        raise SystemExit(f'{n} frames on disk, film.json expects {film["frames"]}')
    os.makedirs(os.path.join(media, 'stills'), exist_ok=True)
    rends = []
    for w, crf in RENDITIONS:
        mp4 = os.path.join(media, f'{stem}-{w}.mp4')
        run(['ffmpeg', '-y', '-v', 'error', '-framerate', str(film['fps']), '-start_number', '0', '-i', os.path.join(frames, 'f_%04d.png'),
             '-vf', f'scale={w}:-2:flags=lanczos', '-c:v', 'libx264', '-preset', 'slow', '-crf', str(crf),
             '-tune', 'film', '-pix_fmt', 'yuv420p', '-profile:v', 'high', '-level', '4.1',
             '-g', str(GOP), '-keyint_min', str(GOP), '-sc_threshold', '0', '-bf', '0',
             '-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709',
             '-movflags', '+faststart', '-an', mp4])
        desc = avcc_box(mp4)
        pk = packets(mp4)
        if len(pk) != n:
            raise SystemExit(f'{mp4}: {len(pk)} packets for {n} frames')
        keys = [i for i, p in enumerate(pk) if p[2]]
        if keys != list(range(0, n, GOP)):
            raise SystemExit(f'{mp4}: keyframes not every {GOP} frames')
        h = int(subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=height',
                                '-of', 'csv=p=0', mp4], check=True, capture_output=True, text=True).stdout)
        rends.append({
            'w': w, 'h': h, 'src': os.path.basename(mp4), 'bytes': os.path.getsize(mp4),
            'codec': 'avc1.%02x%02x%02x' % (desc[1], desc[2], desc[3]),
            'description': base64.b64encode(desc).decode(),
            'packets': pk,
        })
        print(f'{mp4}: {os.path.getsize(mp4) / 1e6:.1f} MB, {n} frames')
    sdir = sys.argv[sys.argv.index('--stills') + 1] if '--stills' in sys.argv else frames
    for i, f in enumerate(film['stops']):
        src = os.path.join(sdir, f'f_{f:04d}.png')
        if not os.path.exists(src):
            raise SystemExit(f'missing still {src}')
        run(['ffmpeg', '-y', '-v', 'error', '-i', src,
             '-c:v', 'libwebp', '-quality', '90', '-preset', 'picture', os.path.join(media, 'stills', f'{sstem}-{i}.webp')])
        run(['ffmpeg', '-y', '-v', 'error', '-i', src, '-vf', 'scale=960:-2:flags=lanczos',
             '-c:v', 'libwebp', '-quality', '86', '-preset', 'picture', os.path.join(media, 'stills', f'{sstem}-{i}-960.webp')])
    if not tag:
        # link-preview card (1200 x 630) from the opening frame
        run(['ffmpeg', '-y', '-v', 'error', '-i', os.path.join(frames, f'f_{film["stops"][0]:04d}.png'),
             '-vf', 'scale=1200:-2,crop=1200:630', '-q:v', '3', os.path.join(media, 'og-card.jpg')])
    out = {'fps': film['fps'], 'frames': n, 'gop': GOP, 'stops': film['stops'], 'renditions': rends}
    if '--loop' in sys.argv:
        ldir = sys.argv[sys.argv.index('--loop') + 1]
        lmp4 = os.path.join(media, 'loop-' + tag + '.mp4' if tag else 'loop.mp4')
        run(['ffmpeg', '-y', '-v', 'error', '-framerate', str(film['fps']), '-start_number', '0',
             '-i', os.path.join(ldir, 'f_%04d.png'), '-c:v', 'libx264', '-preset', 'slow', '-crf', '21',
             '-pix_fmt', 'yuv420p', '-profile:v', 'high', '-movflags', '+faststart', '-an', lmp4])
        out['loop'] = {'src': os.path.basename(lmp4), 'stop': 0}
        print(f'{lmp4}: {os.path.getsize(lmp4) / 1e6:.1f} MB')
    if film.get('hotspots'):
        out['hotspots'] = film['hotspots']      # where the framed certificates sit in the wall stop's picture
    with open(os.path.join(media, stem + '.json'), 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(stem + '.json written')


if __name__ == '__main__':
    main()
