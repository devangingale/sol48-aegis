#!/bin/sh
# Colourise the CTX texture with Viking colour and feather its edges. Output is gitignored.
#
# Input:  data/jezero_ctx_6m.webp from fetch-ctx.sh (greyscale CTX, 6 m/px, 1 px transparent border).
# Colour: Viking MDIM 2.1 colour mosaic, 232 m/px (NASA Viking Orbiter images, mosaic by USGS
#         Astrogeology). Only the ~140 x 131 px window under the CTX footprint is read, as byte-range
#         requests (~55 KB).
# Output: data/jezero_ctx_6m_colour.webp, RGBA.
#
# Method (a DERIVED product, not observed 6 m colour):
#   out = viking_chromaticity_smoothed * ctx * (viking_mean_brightness / ctx_mean_brightness)
# Only the hue comes from Viking, smoothed over ~2 km so Viking's blotches don't show. All brightness
# and detail are CTX's, scaled so the patch's average brightness matches Viking's around it.
# The outer FEATHER_PX pixels fade to transparent so the patch blends into the globe.
#
# Needs Python with numpy, GDAL and Pillow: uses the QGIS.app bundle if there's no python3 with them.
set -e
cd "$(dirname "$0")"
[ -f data/jezero_ctx_6m.webp ] || { echo "Run fetch-ctx.sh first" >&2; exit 1; }

PY=python3
if ! python3 -c "import numpy, osgeo, PIL" 2>/dev/null; then
  PY=/Applications/QGIS.app/Contents/MacOS/python
  [ -x "$PY" ] || { echo "Need Python with numpy, GDAL (osgeo) and Pillow, or QGIS.app" >&2; exit 1; }
  export PROJ_DATA=/Applications/QGIS.app/Contents/Resources/qgis/proj
fi
export GDAL_DISABLE_READDIR_ON_OPEN=EMPTY_DIR

"$PY" - <<'EOF'
import concurrent.futures as cf, math, time, urllib.request
import numpy as np
from osgeo import gdal
from PIL import Image

VIKING = 'https://asc-pds-services.s3.us-west-2.amazonaws.com/mosaic/Mars_Viking_MDIM21_ClrMosaic_global_232m.tif'
# CTX footprint in metres (gdalinfo), same Mars 2000 sphere equirectangular CRS as the Viking mosaic
CTX = dict(ulx=4573663.251, uly=1109693.140, lrx=4605595.251, lry=1079453.140)
CTX_RES = 6.0
FEATHER_PX = 400          # ≈ 2.4 km
t0 = time.time()

# --- CTX (strip the 1 px border added by fetch-ctx.sh) ---
ctx = np.asarray(Image.open('data/jezero_ctx_6m.webp').convert('L'), dtype=np.float32)[1:-1, 1:-1]
H, W = ctx.shape
assert (W, H) == (5322, 5040), (W, H)

# --- Viking window: per-band, per-row byte ranges (rows are contiguous Byte strips) ---
vds = gdal.Open('/vsicurl/' + VIKING)
X0, PX, _, Y0, _, PY = vds.GetGeoTransform()
c0 = math.floor((CTX['ulx'] - X0) / PX) - 2
c1 = math.ceil((CTX['lrx'] - X0) / PX) + 2
r0 = math.floor((CTX['uly'] - Y0) / PY) - 2
r1 = math.ceil((CTX['lry'] - Y0) / PY) + 2
nb, nr, nc = 3, r1 - r0, c1 - c0
offsets = [[int(vds.GetRasterBand(b + 1).GetMetadataItem(f'BLOCK_OFFSET_0_{r}', 'TIFF')) for r in range(r0, r1)]
           for b in range(nb)]
vik = np.empty((nr, nc, nb), dtype=np.float32)

def fetch(job):
    b, i = job
    start = offsets[b][i] + c0
    req = urllib.request.Request(VIKING, headers={'Range': f'bytes={start}-{start + nc - 1}'})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as f:
                buf = f.read()
            assert len(buf) == nc
            vik[i, :, b] = np.frombuffer(buf, dtype=np.uint8)
            return
        except Exception:
            if attempt == 4: raise
            time.sleep(2 ** attempt)

with cf.ThreadPoolExecutor(24) as ex:
    list(ex.map(fetch, [(b, i) for b in range(nb) for i in range(nr)]))
print(f'Viking window {nc} x {nr} px, cols {c0}-{c1}, rows {r0}-{r1} ({time.time() - t0:.0f} s)')

# --- Upsample Viking to the CTX grid (separable bilinear, at pixel centres) ---
xs = CTX['ulx'] + (np.arange(W) + 0.5) * CTX_RES          # CTX pixel centres, metres
ys = CTX['uly'] - (np.arange(H) + 0.5) * CTX_RES
vc = (xs - X0) / PX - 0.5 - c0                              # fractional Viking column within the window
vr = (ys - Y0) / PY - 0.5 - r0

def upsample(grid, fc, fr):
    # grid: (rows, cols[, bands]) -> (len(fr), len(fc)[, bands])
    i0 = np.clip(np.floor(fr).astype(int), 0, grid.shape[0] - 2); ty = (fr - i0)[:, None]
    rows = grid[i0] * (1 - ty if grid.ndim == 2 else (1 - ty)[..., None]) + \
           grid[i0 + 1] * (ty if grid.ndim == 2 else ty[..., None])
    j0 = np.clip(np.floor(fc).astype(int), 0, grid.shape[1] - 2); tx = fc - j0
    tx = tx[None, :] if grid.ndim == 2 else tx[None, :, None]
    return rows[:, j0] * (1 - tx) + rows[:, j0 + 1] * tx

# --- Hue from Viking: smooth the window (box blur, radius SMOOTH px), keep chromaticity only ---
SMOOTH = 4                                                   # Viking px, ≈ 0.9 km radius
def box_blur(a, r):
    for axis in (0, 1):
        pad = [(0, 0)] * a.ndim; pad[axis] = (r, r)
        c = np.cumsum(np.pad(a, pad, mode='edge'), axis=axis, dtype=np.float64)
        c = np.concatenate([np.zeros_like(np.take(c, [0], axis=axis)), c], axis=axis)
        n = a.shape[axis]
        a = (np.take(c, np.arange(2 * r + 1, n + 2 * r + 1), axis=axis) - np.take(c, np.arange(0, n), axis=axis)) / (2 * r + 1)
    return a.astype(np.float32)
vsm = box_blur(vik, SMOOTH)
chroma = vsm / np.maximum(vsm.mean(axis=2, keepdims=True), 1.0)   # per-pixel colour, mean 1
chroma_up = upsample(chroma, vc, vr)                                # (H, W, 3)

# --- Brightness and detail from CTX, scaled to Viking's mean brightness over the footprint ---
inside = (vc[None, :] >= 0) & (vr[:, None] >= 0)                   # whole CTX grid is inside the window
vik_mean = upsample(vik.mean(axis=2), vc, vr).mean()
gain = vik_mean / max(float(ctx.mean()), 1.0)
rgb = np.clip(chroma_up * (ctx * gain)[..., None], 0, 255).astype(np.uint8)
print(f'Viking mean brightness {vik_mean:.1f}, CTX mean {ctx.mean():.1f}, gain {gain:.3f}')

# --- Edge feather to transparent, plus the 1 px transparent border the page expects ---
yy = np.minimum(np.arange(H), np.arange(H)[::-1])[:, None]
xx = np.minimum(np.arange(W), np.arange(W)[::-1])[None, :]
alpha = (np.clip(np.minimum(yy, xx) / FEATHER_PX, 0, 1) * 255).astype(np.uint8)
out = np.zeros((H + 2, W + 2, 4), np.uint8)
out[1:-1, 1:-1, :3] = rgb
out[1:-1, 1:-1, 3] = alpha
Image.fromarray(out, 'RGBA').save('data/jezero_ctx_6m_colour.webp', quality=85, method=4)
print(f'wrote data/jezero_ctx_6m_colour.webp ({time.time() - t0:.0f} s)')
EOF
ls -l data/jezero_ctx_6m_colour.webp
