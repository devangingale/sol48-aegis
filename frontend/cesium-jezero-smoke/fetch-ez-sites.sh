#!/bin/sh
# Fetch textures for NASA's candidate human Exploration Zones (EZs). Output is gitignored.
#
# Source: USGS Astrogeology CTX mosaics of the Exploration Zones proposed at NASA's 2015 Human Landing
# Sites workshop (NASA MRO CTX images, block-adjusted), one GeoTIFF per site, ~5 m/px, 1.4–4 GB each:
# https://asc-pds-services.s3.us-west-2.amazonaws.com/mosaic/Mars/CTX_EZs/
#
# Only a reduced-resolution level of each mosaic is read (the files carry overviews), not the full
# file: the level whose longer side is 2,000–4,000 px, ~80 m/px, a few MB per site. Pixels outside
# each site's footprint (value 0) become transparent.
# Output: data/sites/<id>.webp and data/sites/sites.json (bounds, size, resolution per site).
#
# Needs Python with numpy, GDAL and Pillow: uses the QGIS.app bundle if there's no python3 with them.
set -e
cd "$(dirname "$0")"

PY=python3
if ! python3 -c "import numpy, osgeo, PIL" 2>/dev/null; then
  PY=/Applications/QGIS.app/Contents/MacOS/python
  [ -x "$PY" ] || { echo "Need Python with numpy, GDAL (osgeo) and Pillow, or QGIS.app" >&2; exit 1; }
  export PROJ_DATA=/Applications/QGIS.app/Contents/Resources/qgis/proj
fi

mkdir -p data/sites
"$PY" - <<'EOF'
import concurrent.futures as cf, json, re, time, urllib.request
import numpy as np
from osgeo import gdal
from PIL import Image

gdal.UseExceptions()
gdal.SetConfigOption('GDAL_HTTP_MAX_RETRY', '4')
gdal.SetConfigOption('CPL_VSIL_CURL_CHUNK_SIZE', '524288')
BUCKET = 'https://asc-pds-services.s3.us-west-2.amazonaws.com'
PREFIX = 'mosaic/Mars/CTX_EZs/'
listing = urllib.request.urlopen(f'{BUCKET}/?list-type=2&prefix={PREFIX}&max-keys=1000', timeout=60).read().decode()
keys = sorted(k for k in re.findall(r'<Key>([^<]+)</Key>', listing) if k.endswith('_CTX_BlockAdj_dd.tif'))

# Display names: replace underscores, fix typos in the source file names, tidy a few compounds
NAMES = {'Acidalia_Plantia': 'Acidalia Planitia', 'Noactis_Landing': 'Noctis Landing',
         'Coprates_EMelas_Chasm': 'Coprates / E. Melas Chasma', 'Deuteronilus1_2': 'Deuteronilus 1–2',
         'Hellas_Hellas2': 'Hellas 1–2', 'S_Meridiani_Sinus_Planium': 'S. Meridiani Sinus Planium',
         'S_Nectaris_Fossae': 'S. Nectaris Fossae'}
def pretty(stem):
    return NAMES.get(stem, stem.replace('_', ' '))

def fetch(key):
    stem = key.split('/')[-1].replace('_CTX_BlockAdj_dd.tif', '')
    sid = stem.lower()
    ds = gdal.Open('/vsicurl/' + f'{BUCKET}/{key}')
    x0, px, _, y0, _, py = ds.GetGeoTransform()
    W, H = ds.RasterXSize, ds.RasterYSize
    band = ds.GetRasterBand(1)
    # Overview whose longer side is closest to 3000 px (within 2000–4000 when available)
    ovs = [band.GetOverview(i) for i in range(band.GetOverviewCount())]
    ov = min(ovs, key=lambda o: abs(max(o.XSize, o.YSize) - 3000))
    a = ov.ReadAsArray()
    alpha = np.where(a > 0, 255, 0).astype(np.uint8)
    out = np.zeros((a.shape[0] + 2, a.shape[1] + 2, 2), np.uint8)    # 1 px transparent border
    out[1:-1, 1:-1, 0] = a; out[1:-1, 1:-1, 1] = alpha
    path = f'data/sites/{sid}.webp'
    Image.fromarray(out, 'LA').save(path, quality=82, method=4)
    w, e, n, s = x0, x0 + W * px, y0, y0 + H * py
    return {
        'id': sid, 'name': pretty(stem), 'file': f'sites/{sid}.webp',
        'w': round(w, 6), 'e': round(e, 6), 's': round(s, 6), 'n': round(n, 6),
        'px': [int(a.shape[1]), int(a.shape[0])],
        'native_m': round(px * np.pi / 180 * 3396190, 2),
        'tex_m': round((e - w) / a.shape[1] * np.pi / 180 * 3396190, 1),
        'coverage': round(float((a > 0).mean()), 3),
        'source': f'{BUCKET}/{key}',
    }

t0 = time.time()
sites = []
with cf.ThreadPoolExecutor(6) as ex:
    futs = {ex.submit(fetch, k): k for k in keys}
    for f in cf.as_completed(futs):
        try:
            r = f.result(); sites.append(r)
            print(f"  {r['name']:32s} {r['px'][0]}x{r['px'][1]} px, ~{r['tex_m']:.0f} m/px ({time.time() - t0:.0f} s)", flush=True)
        except Exception as e:
            print(f'  FAILED {futs[f]}: {e}', flush=True)
sites.sort(key=lambda r: r['name'])
json.dump(sites, open('data/sites/sites.json', 'w'), ensure_ascii=False, indent=1)
print(f'wrote {len(sites)} sites to data/sites/ in {time.time() - t0:.0f} s')
EOF
du -sh data/sites
