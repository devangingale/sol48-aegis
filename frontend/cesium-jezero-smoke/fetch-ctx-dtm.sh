#!/bin/sh
# Fetch the 20 m CTX elevation model under the Jezero CTX image. Output is gitignored.
#
# Source: Mars 2020 Terrain Relative Navigation CTX DTM, 20 m/px (Fergason et al., USGS Astrogeology,
# from NASA MRO CTX stereo images), heights in metres tied to MOLA topography.
# https://astrogeology.usgs.gov/search/map/mars_2020_terrain_relative_navigation_ctx_dtm_mosaic
# Same footprint and CRS as fetch-ctx.sh's image: 77.16–77.70° E, 18.21–18.72° N, Mars 2000 sphere.
# Only this site's file is downloaded (9.7 MB source).
#
# Needs GDAL. Uses the copy bundled in QGIS.app if gdal_translate isn't on PATH.
set -e
cd "$(dirname "$0")"

GDAL_TRANSLATE=$(command -v gdal_translate || echo /Applications/QGIS.app/Contents/MacOS/gdal_translate)
[ -x "$GDAL_TRANSLATE" ] || { echo "gdal_translate not found" >&2; exit 1; }
if [ -d /Applications/QGIS.app/Contents/Resources/qgis/proj ]; then
  export PROJ_DATA=/Applications/QGIS.app/Contents/Resources/qgis/proj
fi

SRC=/vsicurl/https://asc-pds-services.s3.us-west-2.amazonaws.com/mosaic/mars2020_trn/CTX/JEZ_ctx_B_soc_008_DTM_MOLAtopography_DeltaGeoid_20m_Eqc_latTs0_lon0.tif

mkdir -p data
# Float32 metres, 1596 x 1512 px; nodata stays as in the source (-3.4e38). Compressed for the browser.
"$GDAL_TRANSLATE" -co COMPRESS=DEFLATE -co PREDICTOR=3 "$SRC" data/jezero_ctx_dtm_20m.tif
rm -f data/jezero_ctx_dtm_20m.tif.aux.xml
ls -l data/jezero_ctx_dtm_20m.tif
