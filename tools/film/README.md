# The worktable film

The page is one long camera move in a hangar (at night, and in a second film in the morning light), rendered in Blender and scrubbed by
scrolling: from the eVTOL on the floor to a round walnut table, round its seven project stations, up to
the certificate wall that stands across the middle of the table, and round the end of that wall to its
other face, where the portrait hangs. Every aircraft in it is built from eVTOL Sizer's own geometry
engine, and every page, screen and certificate on the table is a real one.

## Files

- `export-geometry.mjs`: writes the six layouts' geometry (`<key>.json`) from an eVTOL Sizer checkout:
  `node tools/film/export-geometry.mjs <eVTOLSizer checkout> <out dir>`.
- `aircraft.py`: builds an aircraft in Blender from that geometry, following eVTOL Sizer's `mesh.js`.
- `build_scene.py`: the hangar, the round table and its seven stations, the gallery wall (certificates on
  the front face, the portrait on the back), the lights and the camera path. Each station is built as on a
  straight bench (x along the rim, y towards the wall) and hung on the rim by `in_frame()`.
- `encode.py`: turns the rendered frames into what the page plays (see below).

## Work directory

Everything lives under `$FLEET_SHARE/projects/vinay-portfolio/film/`:

| Folder | What it holds |
|---|---|
| `src/` | the copy of `build_scene.py` and `aircraft.py` that queue jobs run |
| `geometry/` | the six layouts from `export-geometry.mjs` |
| `tex/` | CC0 textures from Poly Haven (concrete floor, wood) |
| `img/` | the pages and screenshots on the table, `certs/` (the 14 certificates), `portrait_painted.png` |
| `look/` | look-development stills |
| `frames1920/` | the rendered film, `f_0000.png` to `f_1110.png` |
| `stops2560/` | the ten stop frames again at 2560, for the crisp holds |
| `film.json` | frame count, the stop frames, the hero aircraft, and `hotspots`: where each framed certificate sits in the wall stop's picture (the page's click targets) |

None of it is irreplaceable: the frames come back from the sources with one render (about 40 minutes
on one 96 GB card), and the sources are in this repository and on the share.

## Rendering

Blender 5.3.1 lives at `$FLEET_SHARE/open-source/blender-5.3.1-linux-x64/`. Every run starts with
`blender -b --factory-startup --python-exit-code 1 -P build_scene.py -- --work W --geo W/geometry`
and one of:

- `--check 1`: proves the camera stands still at every stop (less than 0.5 mm and 0.01° while the
  shutter is open), so the held frames are sharp. Run it after any change to the camera keys.
- `--views views.json --outdir D` or `--frames 0,192,... --outdir D`: look-development stills on the CPU.
- `--anim D --step 12 --res 384 --samples 8`: a contact sheet of the whole path.
- `--visible 'station 6,station 7'`: prints the frame ranges in which any screen of those stations shows;
  after changing a screen picture, move just those frames out of `frames1920/` and render the ranges again.
- `--range A:B --outdir W/frames1920 --device OPTIX --res 1920 --samples 128`: the final frames. It
  skips frames already on disk, so a stopped job resumes where it left off.

GPU renders go through the queue, one job per quarter of the film, at the lowest priority:

```
cp tools/film/build_scene.py tools/film/aircraft.py "$FLEET_SHARE/projects/vinay-portfolio/film/src/"
$FLEET_QUEUE --cmd 'bash -lc '\''S="$FLEET_SHARE/projects/vinay-portfolio/film"; "$FLEET_SHARE/open-source/blender-5.3.1-linux-x64/blender" -b --factory-startup --python-exit-code 1 -P "$S/src/build_scene.py" -- --work "$S" --geo "$S/geometry" --device OPTIX --res 1920 --samples 128 --range 0:224 --outdir "$S/frames1920"'\''' \
  --vram 12 --class default --priority 900 --est 30 --name portfolio-film-0-224
```

Four jobs: `--range 0:277`, `278:555`, `556:833`, `834:1110`. A job skips frames already on disk, so
after any change to the scene move the old `frames1920/` aside first, or it keeps the old frames. To
redo part of the film, move those frames out of `frames1920/` and submit the range again.

The stops also get larger stills (the page shows them while the reader rests on a stop, so the
screens in the film read sharply). Render the stop frames once more at 2560 into `stops2560/`:

```
$FLEET_QUEUE --cmd 'bash -lc '\''S="$FLEET_SHARE/projects/vinay-portfolio/film"; "$FLEET_SHARE/open-source/blender-5.3.1-linux-x64/blender" -b --factory-startup --python-exit-code 1 -P "$S/src/build_scene.py" -- --work "$S" --geo "$S/geometry" --device OPTIX --res 2560 --samples 192 --frames 0,192,300,408,516,624,732,840,960,1110 --outdir "$S/stops2560"'\''' \
  --vram 12 --class default --priority 900 --est 10 --name portfolio-film-stops
```

The screens in the film show real pages, captured at twice their CSS size so the text survives
the render (`laptop` shows `img/app2x.png`, the monitor and tablet the `*_2x.png` captures). Their
glow is `SCREEN_GLOW` (default 0.85): brighter than about 1.2 washes the text out under AgX.

## Encoding

```
python3 tools/film/encode.py "$FLEET_SHARE/projects/vinay-portfolio/film/frames1920" media \
  --stills "$FLEET_SHARE/projects/vinay-portfolio/film/stops2560"
```

It writes `film-1920.mp4` and `film-1280.mp4` (H.264, a keyframe every 12 frames, no B-frames),
`film.json` (for every frame, where its sample sits in each mp4, plus the decoder description) and
one WebP still per stop (from `--stills` when given). The page streams the mp4 once, decodes frames with WebCodecs as the reader
scrolls, falls back to seeking a `<video>` where WebCodecs is missing, and shows only the stills to
readers who ask for reduced motion or Save-Data.

The stop frames in `film.json` must match the `data-frame` attributes in `index.html`.

Then add the phone rendition, an upright 720 x 1080 window of every frame cut around each stop's
`data-focus` (encode.py rewrites `film.json` without it, so run this after it, for both films):

```
python3 tools/film/portrait.py "$FLEET_SHARE/projects/vinay-portfolio/film/frames1920" media index.html
python3 tools/film/portrait.py "$FLEET_SHARE/projects/vinay-portfolio/film/frames1920_day" media index.html --tag day
```

A screen narrower than 2:3 (a phone held upright, or one showing the desktop site) plays it: the full
1080 px height for about the bytes of the 1280 rendition. If a stop's `data-focus` changes, cut it again;
until then the page sees the mismatch and plays the 16:9 renditions.

## The certificate wall and the portrait

The wall stop's page (`index.html`, `#stop-8`) has one `.hs` button per framed certificate; `film.js`
places each over the picture from `film.json`'s `hotspots`, with the same crop the canvas uses, and opens
the certificate in a dialog from `media/certs/<id>.webp` (made from `img/certs/*.png` and the two
papers' first pages, long edge at most 1800 px). A new certificate needs a frame in
`build_gallery_wall()`, an image in both places and a button on the page.

The portrait is a picture of me, cropped to 1680 x 2416 (head to thigh; keep that shape, or the frame and
its plaque move), cut out, set on a dark umber ground, painted with a Kuwahara filter (both steps run in
Blender's Python, which has numpy) and given a warm varnish tone. The result is `img/portrait_painted.png`.
The scripts are in `portrait/`:

- Cut-out on a plain wall, row by row:
  `blender -b --factory-startup -P portrait/mask_bpy.py -- photo.png comp.png mask.png 0.075`.
- Cut-out on a busy background: SAM 2.1 from the model catalog, on the CPU, with a box round the sitter
  and one round anything held (it leaves held things out of the person), then the same compositor:
  `CUDA_VISIBLE_DEVICES= <python with torch + transformers> portrait/sam_mask.py photo.png sam.png x0 y0 x1 y1 [...]`,
  `blender -b --factory-startup -P portrait/mask_bpy.py -- photo.png comp.png mask.png 0.075 sam.png`.
- Then `blender -b --factory-startup -P portrait/paint_bpy.py -- comp.png painted.png` and
  `python3 portrait/varnish.py painted.png portrait_painted.png`.

After a new portrait, `--visible painting` lists the frames that show it: move those out of `frames1920/`,
render them again, and render the last stop's still.

## The morning film (light mode)

The same scene with `--light morning`: a low orange sun through the glass doors and roof skylights, a faint
haze, and the exposure riding from the sunlit doors to the table. Render it into `frames1920_day/`,
`stops2560_day/` and `loop_day/` with the same jobs plus `--light morning`, then encode it beside the night film:

```
python3 tools/film/encode.py "$FLEET_SHARE/projects/vinay-portfolio/film/frames1920_day" media --tag day \
  --stills "$FLEET_SHARE/projects/vinay-portfolio/film/stops2560_day" --loop "$FLEET_SHARE/projects/vinay-portfolio/film/loop_day"
```

The page offers the light mode only while `<meta name="film-themes">` lists `light`.
