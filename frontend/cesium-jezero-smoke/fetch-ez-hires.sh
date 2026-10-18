#!/bin/sh
# Fetch a Jezero-style full-resolution (~5 m) colour patch for every Exploration Zone. Output is gitignored.
#
# Source: the same USGS CTX Exploration Zone mosaics (NASA MRO CTX, block-adjusted, ~5 m/px). Only a
# ~30 x 30 km window of each file is read at native resolution (GDAL range requests), about the size of
# Jezero's CTX 6 m patch, not the 1.4–4 GB files. The window is centred on the zone centre, moved to the
# nearest well-covered spot when the centre falls in a gap of the mosaic.
# Coloured with NASA Mars Trek Viking tiles exactly as fetch-ez-detail.sh does (out = viking * ctx / ctx_lowpass),
# so it matches the ~40 m colour layer underneath. Split into 2 x 2 quadrants, loaded one at a time.
# Output: data/sites/hires/<id>_q<row><col>.webp and a "hires" entry per site in sites.json (~2–4 MB per site).
#
# Usage: sh fetch-ez-hires.sh [site_id ...]   (no ids: all zones in sites.json)
# Needs Python with numpy, GDAL and Pillow: uses the QGIS.app bundle if there's no python3 with them.
set -e
cd "$(dirname "$0")"
[ -f data/sites/sites.json ] || { echo "Run fetch-ez-sites.sh first" >&2; exit 1; }

PY=python3
if ! python3 -c "import numpy, osgeo, PIL" 2>/dev/null; then
  PY=/Applications/QGIS.app/Contents/MacOS/python
  [ -x "$PY" ] || { echo "Need Python with numpy, GDAL (osgeo) and Pillow, or QGIS.app" >&2; exit 1; }
  export PROJ_DATA=/Applications/QGIS.app/Contents/Resources/qgis/proj
fi

mkdir -p data/sites/hires
"$PY" - "$@" <<'PYEOF'
import concurrent.futures as cf, io, json, math, sys, threading, time, urllib.request
import numpy as np
from osgeo import gdal
from PIL import Image

gdal.UseExceptions()
gdal.SetConfigOption('GDAL_HTTP_MAX_RETRY', '4')
gdal.SetConfigOption('GDAL_HTTP_MULTIRANGE', 'YES')
gdal.SetConfigOption('GDAL_HTTP_MERGE_CONSECUTIVE_RANGES', 'YES')
gdal.SetConfigOption('CPL_VSIL_CURL_CHUNK_SIZE', '1048576')
gdal.SetConfigOption('GDAL_DISABLE_READDIR_ON_OPEN', 'EMPTY_DIR')
R = 3396190.0
KM = 30.0                                     # patch size, like Jezero's ~32 x 30 km CTX 6 m
TREK = 'https://trek.nasa.gov/tiles/Mars/EQ/Mars_Viking_MDIM21_ClrMosaic_global_232m/1.0.0/default/default028mm'
Z = 7; NX = 2 ** (Z + 1); DEG = 360 / NX
tiles, lock = {}, threading.Lock()

def trek_tile(y, x):
    key = (y, x % NX)
    with lock:
        if key in tiles: return tiles[key]
    with urllib.request.urlopen(f'{TREK}/{Z}/{key[0]}/{key[1]}.jpg', timeout=60) as f:
        a = np.asarray(Image.open(io.BytesIO(f.read())).convert('RGB'), np.float32)
    with lock: tiles[key] = a
    return a

def resize(a, size):
    if a.ndim == 2: return np.asarray(Image.fromarray(a, 'F').resize(size, Image.BILINEAR), np.float32)
    return np.stack([resize(a[..., c], size) for c in range(a.shape[2])], axis=-1)

def pick_window(site, ww, wh):
    """Window centre (in fractions of the zone box): the zone centre, or the closest well-covered spot."""
    la = np.asarray(Image.open(f"data/{site['file']}").convert('LA'))[1:-1, 1:-1, 1] > 0
    H, W = la.shape
    kw, kh = max(1, round(ww * W)), max(1, round(wh * H))
    ii = np.pad(la.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    cov = (ii[kh:, kw:] - ii[:-kh, kw:] - ii[kh:, :-kw] + ii[:-kh, :-kw]) / (kw * kh)   # top-left indexed
    yy, xx = np.mgrid[0:cov.shape[0], 0:cov.shape[1]]
    d = np.hypot((xx + kw / 2) / W - 0.5, (yy + kh / 2) / H - 0.5)
    good = cov >= min(0.97, cov.max() * 0.98)
    k = np.argmin(np.where(good, d, np.inf))
    y, x = divmod(int(k), cov.shape[1])
    return (x + kw / 2) / W, (y + kh / 2) / H, float(cov[y, x])

def hires(site):
    ds = gdal.Open('/vsicurl/' + site['source'])
    x0, px, _, y0, _, py = ds.GetGeoTransform()
    W, H = ds.RasterXSize, ds.RasterYSize
    w, e, s, n = site['w'], site['e'], site['s'], site['n']
    lat_c = (s + n) / 2
    dlat = math.degrees(KM * 1000 / R)
    dlon = dlat / math.cos(math.radians(lat_c))
    fx, fy, cov = pick_window(site, min(1, dlon / (e - w)), min(1, dlat / (n - s)))
    cx, cy = int(fx * W), int(fy * H)
    ww, wh = min(W, round(dlon / px)), min(H, round(dlat / -py))
    xo, yo = max(0, min(W - ww, cx - ww // 2)), max(0, min(H - wh, cy - wh // 2))
    ctx = ds.GetRasterBand(1).ReadAsArray(xo, yo, ww, wh).astype(np.float32)
    pw, pe = x0 + xo * px, x0 + (xo + ww) * px
    pn, ps = y0 + yo * py, y0 + (yo + wh) * py
    # Viking colour (level-7 Trek tiles) over the patch, and CTX low-passed to Viking's pixel size
    tx0, tx1 = math.floor((pw + 180) / DEG), math.floor((pe + 180) / DEG)
    ty0, ty1 = math.floor((90 - pn) / DEG), math.floor((90 - ps) / DEG)
    mos = np.concatenate([np.concatenate([trek_tile(y, x) for x in range(tx0, tx1 + 1)], axis=1) for y in range(ty0, ty1 + 1)], axis=0)
    ppd = 256 / DEG
    ox, oy, vw, vh = ((pw + 180) - tx0 * DEG) * ppd, ((90 - pn) - ty0 * DEG) * ppd, (pe - pw) * ppd, (pn - ps) * ppd
    vik = resize(mos[int(oy):int(math.ceil(oy + vh)) + 1, int(ox):int(math.ceil(ox + vw)) + 1], (ww, wh))
    valid = ctx > 0
    filled = np.where(valid, ctx, ctx[valid].mean() if valid.any() else 128)
    low = resize(resize(filled, (max(1, round(vw)), max(1, round(vh)))), (ww, wh))
    rgb = np.clip(vik * np.clip((filled + 4) / (low + 4), 0.3, 2.5)[..., None], 0, 255).astype(np.uint8)
    # Fade out over the outer ~2 km so the sharper patch blends into the 40 m layer instead of ending in a hard edge
    F = 400
    ramp_x = np.clip(np.minimum(np.arange(ww), ww - 1 - np.arange(ww)) / F, 0, 1)
    ramp_y = np.clip(np.minimum(np.arange(wh), wh - 1 - np.arange(wh)) / F, 0, 1)
    fade = np.minimum(ramp_y[:, None], ramp_x[None, :])
    fade = fade * fade * (3 - 2 * fade)                                  # smoothstep
    alpha = np.where(valid, np.round(255 * fade), 0).astype(np.uint8)
    quads, hy, hx = [], wh // 2, ww // 2
    for r, (ya, yb) in enumerate(((0, hy), (hy, wh))):
        for c, (xa, xb) in enumerate(((0, hx), (hx, ww))):
            q = np.zeros((yb - ya + 2, xb - xa + 2, 4), np.uint8)
            q[1:-1, 1:-1, :3] = rgb[ya:yb, xa:xb]; q[1:-1, 1:-1, 3] = alpha[ya:yb, xa:xb]
            path = f"sites/hires/{site['id']}_q{r}{c}.webp"
            Image.fromarray(q, 'RGBA').save(f'data/{path}', quality=80, method=4)
            quads.append({'file': path, 'px': [xb - xa, yb - ya],
                          'w': pw + (pe - pw) * xa / ww, 'e': pw + (pe - pw) * xb / ww,
                          'n': pn - (pn - ps) * ya / wh, 's': pn - (pn - ps) * yb / wh})
    return site['id'], {'tex_m': round(px * math.pi / 180 * R, 1), 'px': [ww, wh],
                        'w': round(pw, 6), 'e': round(pe, 6), 's': round(ps, 6), 'n': round(pn, 6),
                        'coverage': round(float(valid.mean()), 3), 'quads': quads}

t0 = time.time()
sites = json.load(open('data/sites/sites.json'))
want = set(sys.argv[1:])
todo = [s for s in sites if not want or s['id'] in want]
results = {}
with cf.ThreadPoolExecutor(4) as ex:
    futs = {ex.submit(hires, s): s['id'] for s in todo}
    for f in cf.as_completed(futs):
        try:
            sid, d = f.result(); results[sid] = d
            print(f"  {sid:28s} {d['px'][0]}x{d['px'][1]} px, ~{d['tex_m']:.0f} m/px, {d['coverage']:.0%} covered ({time.time() - t0:.0f} s)", flush=True)
        except Exception as e:
            print(f'  FAILED {futs[f]}: {e}', flush=True)
sites = json.load(open('data/sites/sites.json'))       # re-read: keep other fields current
for s in sites:
    if s['id'] in results: s['hires'] = results[s['id']]
json.dump(sites, open('data/sites/sites.json', 'w'), ensure_ascii=False, indent=1)
print(f'hires for {len(results)} zones in {time.time() - t0:.0f} s')
PYEOF
du -sh data/sites/hires
