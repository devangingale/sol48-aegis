#!/bin/sh
# Fetch ~40 m colour imagery for every Exploration Zone (finer than fetch-ez-sites.sh's ~80 m).
# Output is gitignored.
#
# Source: the same USGS CTX Exploration Zone mosaics (NASA MRO CTX), reading only the overview level
# whose longer side is closest to 6,000 px (~40 m/px), not the full 1.4–4 GB files. Coloured with the NASA
# Mars Trek Viking tiles over each zone, as colourise-ez-sites.sh does: out = viking * (ctx / ctx_lowpass).
# Each zone is split into 2 x 2 quadrants (~3,000 px each) so the page can load them one at a time.
# Colour only, to save disk; the greyscale option keeps using the ~80 m files.
# Output: data/sites/detail/<id>_q<row><col>.webp and a "detail" entry per site in sites.json.
#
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

mkdir -p data/sites/detail
"$PY" - <<'EOF'
import concurrent.futures as cf, io, json, math, threading, time, urllib.request
import numpy as np
from osgeo import gdal
from PIL import Image

gdal.UseExceptions()
gdal.SetConfigOption('GDAL_HTTP_MAX_RETRY', '4')
gdal.SetConfigOption('CPL_VSIL_CURL_CHUNK_SIZE', '524288')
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

def detail(site):
    ds = gdal.Open('/vsicurl/' + site['source'])
    band = ds.GetRasterBand(1)
    ovs = [band.GetOverview(i) for i in range(band.GetOverviewCount())]
    ov = min(ovs, key=lambda o: abs(max(o.XSize, o.YSize) - 6000))
    ctx = ov.ReadAsArray().astype(np.float32)
    H, W = ctx.shape
    w, e, s, n = site['w'], site['e'], site['s'], site['n']
    # Viking colour over the zone (level-7 Trek tiles), upsampled to the CTX grid
    x0, x1 = math.floor((w + 180) / DEG), math.floor((e + 180) / DEG)
    y0, y1 = math.floor((90 - n) / DEG), math.floor((90 - s) / DEG)
    mos = np.concatenate([np.concatenate([trek_tile(y, x) for x in range(x0, x1 + 1)], axis=1) for y in range(y0, y1 + 1)], axis=0)
    ppd = 256 / DEG
    ox, oy, vw, vh = ((w + 180) - x0 * DEG) * ppd, ((90 - n) - y0 * DEG) * ppd, (e - w) * ppd, (n - s) * ppd
    vik = resize(mos[int(oy):int(math.ceil(oy + vh)) + 1, int(ox):int(math.ceil(ox + vw)) + 1], (W, H))
    valid = ctx > 0
    filled = np.where(valid, ctx, ctx[valid].mean() if valid.any() else 128)
    low = resize(resize(filled, (max(1, round(vw)), max(1, round(vh)))), (W, H))
    rgb = np.clip(vik * np.clip((filled + 4) / (low + 4), 0.3, 2.5)[..., None], 0, 255).astype(np.uint8)
    alpha = np.where(valid, 255, 0).astype(np.uint8)
    # 2 x 2 quadrants, each with a 1 px transparent border
    quads, hy, hx = [], H // 2, W // 2
    for r, (ya, yb) in enumerate(((0, hy), (hy, H))):
        for c, (xa, xb) in enumerate(((0, hx), (hx, W))):
            q = np.zeros((yb - ya + 2, xb - xa + 2, 4), np.uint8)
            q[1:-1, 1:-1, :3] = rgb[ya:yb, xa:xb]; q[1:-1, 1:-1, 3] = alpha[ya:yb, xa:xb]
            path = f"sites/detail/{site['id']}_q{r}{c}.webp"
            Image.fromarray(q, 'RGBA').save(f'data/{path}', quality=80, method=4)
            quads.append({'file': path, 'px': [xb - xa, yb - ya],
                          'w': w + (e - w) * xa / W, 'e': w + (e - w) * xb / W,
                          'n': n - (n - s) * ya / H, 's': n - (n - s) * yb / H})
    return site['id'], {'tex_m': round((e - w) / W * math.pi / 180 * 3396190, 1), 'px': [W, H], 'quads': quads}

t0 = time.time()
sites = json.load(open('data/sites/sites.json'))
results = {}
with cf.ThreadPoolExecutor(4) as ex:
    futs = {ex.submit(detail, s): s['id'] for s in sites}
    for f in cf.as_completed(futs):
        try:
            sid, d = f.result(); results[sid] = d
            print(f"  {sid:28s} {d['px'][0]}x{d['px'][1]} px, ~{d['tex_m']:.0f} m/px ({time.time() - t0:.0f} s)", flush=True)
        except Exception as e:
            print(f'  FAILED {futs[f]}: {e}', flush=True)
for s in sites:
    if s['id'] in results: s['detail'] = results[s['id']]
json.dump(sites, open('data/sites/sites.json', 'w'), ensure_ascii=False, indent=1)
print(f'detail for {len(results)} zones in {time.time() - t0:.0f} s')
EOF
du -sh data/sites/detail
