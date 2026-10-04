#!/bin/sh
# Fetch the CTX 6 m Jezero texture for the smoke test. Output is gitignored.
#
# Source: Mars 2020 Terrain Relative Navigation CTX orthomosaic, 6 m/px
# (Fergason et al., USGS Astrogeology, from NASA MRO Context Camera images).
# https://astrogeology.usgs.gov/search/map/Mars/Mars2020/JEZ_ctx_B_soc_008_orthoMosaic_6m_Eqc_latTs0_lon0
#
# Needs GDAL. Uses the copy bundled in QGIS.app if gdal_translate isn't on PATH.
set -e
cd "$(dirname "$0")"

GDAL_TRANSLATE=$(command -v gdal_translate || echo /Applications/QGIS.app/Contents/MacOS/gdal_translate)
[ -x "$GDAL_TRANSLATE" ] || { echo "gdal_translate not found" >&2; exit 1; }
if [ -d /Applications/QGIS.app/Contents/Resources/qgis/proj ]; then
  export PROJ_DATA=/Applications/QGIS.app/Contents/Resources/qgis/proj
fi

SRC=/vsicurl/https://asc-pds-services.s3.us-west-2.amazonaws.com/mosaic/mars2020_trn/CTX/JEZ_ctx_B_soc_008_orthoMosaic_6m_Eqc_latTs0_lon0.tif

mkdir -p data
# Full 6 m resolution, 5322 x 5040 px. The mosaic has no nodata pixels.
"$GDAL_TRANSLATE" -of JPEG -co QUALITY=85 "$SRC" data/jezero_ctx_6m.jpg
rm -f data/jezero_ctx_6m.jpg.aux.xml

# Add a 1 px transparent border so Cesium doesn't smear the edge pixels outside the
# footprint. Done here, not in the browser: encoding 27 MP in the page blocks the main thread.
python3 - <<'EOF'
from PIL import Image
im = Image.open('data/jezero_ctx_6m.jpg').convert('LA')
out = Image.new('LA', (im.width + 2, im.height + 2), (0, 0))
out.paste(im, (1, 1))
out.save('data/jezero_ctx_6m.webp', quality=85, method=4)
EOF
rm -f data/jezero_ctx_6m.jpg
ls -l data/jezero_ctx_6m.webp
