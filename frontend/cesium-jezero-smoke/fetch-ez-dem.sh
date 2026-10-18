#!/bin/sh
# Fetch finer elevation for the Exploration Zones than the 463 m MOLA the page streams. Output is gitignored.
#
# 1. Every zone: HRSC + MOLA blended DEM v2, ~200 m/px (Fergason et al. 2018, USGS Astrogeology; Mars Express
#    HRSC stereo blended with NASA MGS MOLA, heights relative to the MOLA areoid, like MOLA). Only each zone's
#    box is read from the 11 GB global file: one HTTP range request per row (the file is uncompressed rows).
#    ~2–4 MB per zone.
# 2. Zones with a HiRISE DTM mosaic in the same USGS bucket (Gale: MSL; Hadriacus Palus): read at ~20 m, like
#    Jezero's 20 m CTX DTM. Gale's 1 m file is stored as compressed rows without overviews, so only every
#    20th row is read and averaged across; Hadriacus Palus's (tiled, 166 MB) is read whole and averaged.
# Output: data/sites/dem/<id>_200m.i16.gz, <id>_20m.f32.gz (raw little-endian, gzipped) and "dem200" /
# "dem20" entries in sites.json.
#
# Needs Python with numpy and GDAL: uses the QGIS.app bundle if there's no python3 with them.
set -e
cd "$(dirname "$0")"
[ -f data/sites/sites.json ] || { echo "Run fetch-ez-sites.sh first" >&2; exit 1; }

PY=python3
if ! python3 -c "import numpy, osgeo" 2>/dev/null; then
  PY=/Applications/QGIS.app/Contents/MacOS/python
  [ -x "$PY" ] || { echo "Need Python with numpy and GDAL (osgeo), or QGIS.app" >&2; exit 1; }
  export PROJ_DATA=/Applications/QGIS.app/Contents/Resources/qgis/proj
fi
export GDAL_DISABLE_READDIR_ON_OPEN=EMPTY_DIR GDAL_HTTP_MAX_RETRY=4

mkdir -p data/sites/dem
"$PY" - <<'PYEOF'
import concurrent.futures as cf, gzip, json, math, os, threading, time, urllib.request
import numpy as np
from osgeo import gdal
gdal.UseExceptions()
BUCKET = 'https://asc-pds-services.s3.us-west-2.amazonaws.com/mosaic/Mars/'
R = 3396190.0
m2deg = lambda m: m / (math.pi * R / 180)

# ---- 1. HRSC + MOLA 200 m for every zone
HRSC = BUCKET + 'HRSC_MOLA_Blend/Mars_HRSC_MOLA_BlendDEM_Global_200mp_v2.tif'
ds = gdal.Open('/vsicurl/' + HRSC)
GW, GH = ds.RasterXSize, ds.RasterYSize
x0g, pxg, _, y0g, _, pyg = ds.GetGeoTransform()
b = ds.GetRasterBand(1)
OFF0 = int(b.GetMetadataItem('BLOCK_OFFSET_0_0', 'TIFF'))
ROW = int(b.GetMetadataItem('BLOCK_SIZE_0_0', 'TIFF'))
assert ROW == GW * 2 and int(b.GetMetadataItem('BLOCK_OFFSET_0_1', 'TIFF')) == OFF0 + ROW
del ds

def get_range(a, n):
    req = urllib.request.Request(HRSC, headers={'Range': f'bytes={a}-{a + n - 1}'})
    for k in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as f: return f.read()
        except Exception:
            if k == 4: raise
            time.sleep(1 + k)

def hrsc(site, pool):
    m = 0.05
    i0 = max(0, math.floor((site['w'] - m - x0g) / pxg)); i1 = min(GW, math.ceil((site['e'] + m - x0g) / pxg))
    j0 = max(0, math.floor((y0g - (site['n'] + m)) / -pyg)); j1 = min(GH, math.ceil((y0g - (site['s'] - m)) / -pyg))
    w = i1 - i0
    rows = list(pool.map(lambda j: get_range(OFF0 + j * ROW + i0 * 2, w * 2), range(j0, j1)))
    a = np.frombuffer(b''.join(rows), '<i2').reshape(j1 - j0, w)
    path = f"sites/dem/{site['id']}_200m.i16.gz"
    with gzip.open(f'data/{path}', 'wb', compresslevel=6) as f: f.write(a.astype('<i2').tobytes())
    return {'file': path, 'w': w, 'h': j1 - j0, 'nodata': -32768, 'res_m': round(pxg * math.pi / 180 * R),
            'box': {'w': x0g + i0 * pxg, 'e': x0g + i1 * pxg, 'n': y0g + j0 * pyg, 's': y0g + j1 * pyg},
            'source': 'HRSC + MOLA blended DEM v2, ~200 m (USGS Astrogeology; ESA Mars Express HRSC, NASA MGS MOLA)'}

# ---- 2. HiRISE DTM mosaics at ~20 m
def gale20():
    url = '/vsicurl/' + BUCKET + 'MSL/MSL_Gale_DEM_Mosaic_1m_v3.tif'
    ds = gdal.Open(url); W, H = ds.RasterXSize, ds.RasterYSize
    x0, px, _, y0, _, py = ds.GetGeoTransform(); S = 20
    local = threading.local()
    def row(j):
        if not hasattr(local, 'b'): local.ds = gdal.Open(url); local.b = local.ds.GetRasterBand(1)   # keep ds alive
        for k in range(4):                                             # retry truncated reads
            try: r = local.b.ReadAsArray(0, j * S + S // 2, W, 1)[0, : (W // S) * S].reshape(-1, S); break
            except Exception:
                if k == 3: raise
                local.ds = gdal.Open(url); local.b = local.ds.GetRasterBand(1); time.sleep(2)
        bad = r <= -32000
        cnt = (~bad).sum(1)
        out = np.where(cnt > S // 2, np.where(bad, 0, r).sum(1) / np.maximum(cnt, 1), np.nan)
        return out.astype(np.float32)
    with cf.ThreadPoolExecutor(16) as ex: a = np.stack(list(ex.map(row, range(H // S))))
    return a, x0, x0 + (W // S) * S * px, y0, y0 + (H // S) * S * py, 'MSL Gale HiRISE DTM mosaic v3 (USGS Astrogeology), 1 m, read at 20 m'

def hadriacus20():
    url = '/vsicurl/' + BUCKET + 'HadriacusPalus/HadriacusPalus_DEM_mosaic_1m_Equi0_16bit.tif'
    ds = gdal.Open(url); W, H = ds.RasterXSize, ds.RasterYSize
    x0, px, _, y0, _, py = ds.GetGeoTransform(); S = 20; nd = ds.GetRasterBand(1).GetNoDataValue()
    w2, h2 = W // S, H // S
    local = threading.local()
    def strip(k):                    # 256 source rows (one row of tiles) -> averaged to 20 m, in parallel
        if not hasattr(local, 'b'): local.ds = gdal.Open(url); local.b = local.ds.GetRasterBand(1)
        r0, r1 = k * 260, min(h2 * S, (k + 1) * 260)                    # 260 = 13 output rows of 20
        a = local.b.ReadAsArray(0, r0, w2 * S, r1 - r0).astype(np.float32)
        a[a <= nd + 0.5] = np.nan
        a = a.reshape((r1 - r0) // S, S, w2, S)
        with np.errstate(invalid='ignore'): return np.nanmean(a, axis=(1, 3))
    with cf.ThreadPoolExecutor(12) as ex: a = np.concatenate(list(ex.map(strip, range(math.ceil(h2 * S / 260)))))
    return a, x0, x0 + w2 * S * px, y0, y0 + h2 * S * py, 'Hadriacus Palus HiRISE DTM mosaic (USGS Astrogeology), 1 m, read at 20 m'

FINE = {'gale': gale20, 'hadriacus': hadriacus20}

t0 = time.time()
sites = json.load(open('data/sites/sites.json'))
dem200, dem20 = {}, {}
with cf.ThreadPoolExecutor(32) as pool:
    for s in sites:
        if s.get('dem200') and os.path.exists('data/' + s['dem200']['file']):
            dem200[s['id']] = s['dem200']; continue                        # already fetched
        try:
            dem200[s['id']] = d = hrsc(s, pool)
            print(f"  {s['id']:28s} 200 m: {d['w']}x{d['h']} px ({time.time() - t0:.0f} s)", flush=True)
        except Exception as e: print(f"  FAILED 200 m {s['id']}: {e}", flush=True)
for sid, fn in FINE.items():
    old = next((s for s in sites if s['id'] == sid), {}).get('dem20')
    if old and os.path.exists('data/' + old['file']): dem20[sid] = old; continue
    try:
        a, xw, xe, yn, ys, src = fn()
        path = f'sites/dem/{sid}_20m.f32.gz'
        with gzip.open(f'data/{path}', 'wb', compresslevel=6) as f: f.write(a.astype('<f4').tobytes())
        dem20[sid] = {'file': path, 'w': a.shape[1], 'h': a.shape[0], 'res_m': 20, 'source': src,
                      'box': {'w': m2deg(xw), 'e': m2deg(xe), 'n': m2deg(yn), 's': m2deg(ys)}}
        print(f"  {sid:28s} 20 m: {a.shape[1]}x{a.shape[0]} px, {np.isnan(a).mean():.0%} nodata ({time.time() - t0:.0f} s)", flush=True)
    except Exception as e: print(f'  FAILED 20 m {sid}: {e}', flush=True)
sites = json.load(open('data/sites/sites.json'))
for s in sites:
    if s['id'] in dem200: s['dem200'] = dem200[s['id']]
    if s['id'] in dem20: s['dem20'] = dem20[s['id']]
json.dump(sites, open('data/sites/sites.json', 'w'), ensure_ascii=False, indent=1)
print(f'dem200 for {len(dem200)} zones, dem20 for {len(dem20)} in {time.time() - t0:.0f} s')
PYEOF
du -sh data/sites/dem
