#!/bin/sh
# Fetch a coarse global MOLA elevation grid for whole-planet 3D relief. Output is gitignored.
#
# Source: Mars MGS MOLA DEM global mosaic, 463 m/px (USGS Astrogeology, from NASA MGS MOLA data).
# https://planetarymaps.usgs.gov/mosaic/Mars_MGS_MOLA_DEM_mosaic_global_463m.tif
#
# The source is 46080 x 23040 Int16, little-endian, stored as uncompressed rows with no overviews.
# This takes the centre sample of every 16 x 16 block: it fetches 1440 rows (92 KB each, ~130 MB)
# with parallel HTTP range requests and writes a 2880 x 1440 grid, ~7.4 km/px, -180..180° E,
# 90..-90° N. Heights are metres relative to the MOLA areoid, the same reference as poc-qgis/.
# (A plain gdal_translate -outsize does the same but reads rows one at a time: ~2 hours.)
#
# Needs Python with numpy and GDAL: uses the QGIS.app bundle if there's no python3 with osgeo.
set -e
cd "$(dirname "$0")"

PY=python3
if ! python3 -c "import numpy, osgeo" 2>/dev/null; then
  PY=/Applications/QGIS.app/Contents/MacOS/python
  [ -x "$PY" ] || { echo "Need Python with numpy and GDAL (osgeo), or QGIS.app" >&2; exit 1; }
  export PROJ_DATA=/Applications/QGIS.app/Contents/Resources/qgis/proj
fi

mkdir -p data
"$PY" - <<'EOF'
import concurrent.futures as cf, sys, time, urllib.request
import numpy as np
from osgeo import gdal

URL = 'https://asc-pds-services.s3.us-west-2.amazonaws.com/mosaic/Mars_MGS_MOLA_DEM_mosaic_global_463m.tif'
W, H = 46080, 23040              # source size
STEP = 16                         # 2880 x 1440 output
ROW_BYTES = W * 2
FIRST_ROW = 184973                # byte offset of row 0; rows are contiguous (checked via GDAL's TIFF metadata)
R = 3396190.0                     # Mars 2000 sphere, as in the source CRS

rows = list(range(STEP // 2, H, STEP))
out = np.empty((len(rows), W // STEP), dtype=np.int16)

def fetch(i):
    r = rows[i]
    start = FIRST_ROW + r * ROW_BYTES
    req = urllib.request.Request(URL, headers={'Range': f'bytes={start}-{start + ROW_BYTES - 1}'})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as f:
                buf = f.read()
            if len(buf) != ROW_BYTES:
                raise IOError(f'row {r}: got {len(buf)} bytes')
            out[i] = np.frombuffer(buf, dtype='<i2')[STEP // 2::STEP]
            return
        except Exception as e:
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)

t0 = time.time()
with cf.ThreadPoolExecutor(24) as ex:
    for n, _ in enumerate(ex.map(fetch, range(len(rows))), 1):
        if n % 144 == 0:
            print(f'  {n}/{len(rows)} rows, {time.time() - t0:.0f} s', flush=True)

ds = gdal.GetDriverByName('GTiff').Create('data/mola_global_7km.tif', out.shape[1], out.shape[0], 1, gdal.GDT_Int16,
                                          ['COMPRESS=DEFLATE', 'PREDICTOR=2'])
half = np.pi * R
ds.SetGeoTransform((-half, 2 * half / out.shape[1], 0, half / 2, 0, -half / out.shape[0]))
ds.SetProjection(f'PROJCS["Equirectangular Mars",GEOGCS["Mars 2000",DATUM["D_Mars_2000",SPHEROID["Mars_2000_IAU_IAG",{R},0]],'
                 'PRIMEM["Greenwich",0],UNIT["Degree",0.0174532925199433]],PROJECTION["Equirectangular"],'
                 'PARAMETER["standard_parallel_1",0],PARAMETER["central_meridian",0],UNIT["metre",1]]')
b = ds.GetRasterBand(1)
b.SetNoDataValue(-32768)
b.WriteArray(out)
ds = None
valid = out[out != -32768]
print(f'wrote data/mola_global_7km.tif {out.shape[1]}x{out.shape[0]} in {time.time() - t0:.0f} s; '
      f'min {valid.min()} max {valid.max()} m, nodata {np.count_nonzero(out == -32768)}')
EOF
ls -l data/mola_global_7km.tif
