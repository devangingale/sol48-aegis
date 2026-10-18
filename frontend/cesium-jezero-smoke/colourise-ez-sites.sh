#!/bin/sh
# Colourise the Exploration Zone textures with Viking colour so they match the globe. Output is gitignored.
#
# Input:  data/sites/sites.json and data/sites/<id>.webp from fetch-ez-sites.sh (greyscale CTX, ~80 m/px).
# Colour: Viking MDIM 2.1 colour mosaic (NASA Viking Orbiter images, mosaic by USGS Astrogeology), read
#         as NASA Mars Trek tiles at level 7 (~330 m/px): only the ~9 tiles covering each zone.
# Output: data/sites/<id>_colour.webp (RGBA) and a "file_colour" entry per site in sites.json.
#
# Method (a DERIVED product): out = viking_colour * (ctx / ctx_lowpass), with ctx_lowpass the CTX averaged
# to Viking's pixel size and smoothly upsampled. Colour and large-scale brightness are Viking's, so the
# zone matches the Viking globe around it; CTX adds only the finer detail.
#
# Needs Python with numpy and Pillow: uses the QGIS.app bundle if there's no python3 with them.
set -e
cd "$(dirname "$0")"
[ -f data/sites/sites.json ] || { echo "Run fetch-ez-sites.sh first" >&2; exit 1; }

PY=python3
if ! python3 -c "import numpy, PIL" 2>/dev/null; then
  PY=/Applications/QGIS.app/Contents/MacOS/python
  [ -x "$PY" ] || { echo "Need Python with numpy and Pillow, or QGIS.app" >&2; exit 1; }
fi

"$PY" - <<'EOF'
import concurrent.futures as cf, io, json, math, time, urllib.request
import numpy as np
from PIL import Image

TREK = 'https://trek.nasa.gov/tiles/Mars/EQ/Mars_Viking_MDIM21_ClrMosaic_global_232m/1.0.0/default/default028mm'
Z = 7; NX, NY = 2 ** (Z + 1), 2 ** Z; DEG = 360 / NX          # 1.40625° per 256 px tile
tile_cache = {}

def trek_tile(y, x):
    key = (y, x % NX)
    if key not in tile_cache:
        with urllib.request.urlopen(f'{TREK}/{Z}/{key[0]}/{key[1]}.jpg', timeout=60) as f:
            tile_cache[key] = np.asarray(Image.open(io.BytesIO(f.read())).convert('RGB'), np.float32)
    return tile_cache[key]

def viking_window(w, e, s, n):
    """Viking RGB mosaic covering the box, plus the box's position inside it in mosaic pixels."""
    x0, x1 = math.floor((w + 180) / DEG), math.floor((e + 180) / DEG)
    y0, y1 = math.floor((90 - n) / DEG), math.floor((90 - s) / DEG)
    rows = [np.concatenate([trek_tile(y, x) for x in range(x0, x1 + 1)], axis=1) for y in range(y0, y1 + 1)]
    mos = np.concatenate(rows, axis=0)
    ppd = 256 / DEG
    return mos, ((w + 180) - x0 * DEG) * ppd, ((90 - n) - y0 * DEG) * ppd, ppd

def resize(a, size):
    """Smooth resize of a float array (H, W[, C]) to (W, H) via Pillow, channel by channel."""
    if a.ndim == 2: return np.asarray(Image.fromarray(a, 'F').resize(size, Image.BILINEAR), np.float32)
    return np.stack([resize(a[..., c], size) for c in range(a.shape[2])], axis=-1)

def colourise(site):
    im = Image.open(f"data/{site['file']}")
    la = np.asarray(im.convert('LA'), np.float32)
    ctx, alpha = la[1:-1, 1:-1, 0], la[1:-1, 1:-1, 1]            # strip the 1 px border
    H, W = ctx.shape
    mos, ox, oy, ppd = viking_window(site['w'], site['e'], site['s'], site['n'])
    # Viking pixels spanned by the zone, then upsampled onto the texture grid
    vw, vh = (site['e'] - site['w']) * ppd, (site['n'] - site['s']) * ppd
    crop = mos[int(oy):int(math.ceil(oy + vh)) + 1, int(ox):int(math.ceil(ox + vw)) + 1]
    vik = resize(crop, (W, H))
    # CTX low-pass at Viking's pixel size: shrink to the Viking grid, then grow back smoothly
    small = (max(1, round(vw)), max(1, round(vh)))
    valid = alpha > 0
    ctx_filled = np.where(valid, ctx, ctx[valid].mean() if valid.any() else 128)
    low = resize(resize(ctx_filled, small), (W, H))
    k = np.clip((ctx_filled + 4) / (low + 4), 0.3, 2.5)[..., None]
    rgb = np.clip(vik * k, 0, 255).astype(np.uint8)
    out = np.zeros((H + 2, W + 2, 4), np.uint8)
    out[1:-1, 1:-1, :3] = rgb; out[1:-1, 1:-1, 3] = alpha.astype(np.uint8)
    path = site['file'].replace('.webp', '_colour.webp')
    Image.fromarray(out, 'RGBA').save(f'data/{path}', quality=82, method=4)
    return site['id'], path

t0 = time.time()
sites = json.load(open('data/sites/sites.json'))
with cf.ThreadPoolExecutor(6) as ex:
    done = dict(ex.map(colourise, sites))
for s in sites: s['file_colour'] = done[s['id']]
json.dump(sites, open('data/sites/sites.json', 'w'), ensure_ascii=False, indent=1)
print(f'colourised {len(done)} zones from {len(tile_cache)} Viking tiles in {time.time() - t0:.0f} s')
EOF
du -sh data/sites
