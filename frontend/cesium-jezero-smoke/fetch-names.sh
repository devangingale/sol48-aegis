#!/bin/sh
# Fetch Mars place names for the map labels. Output is gitignored.
#
# Source: Gazetteer of Planetary Nomenclature (IAU WGPSN / USGS Astrogeology), Mars feature centre
# points shapefile, ~5.4 MB: https://planetarynames.wr.usgs.gov/GIS_Downloads
# Output: data/mars_names.json, one record per named feature:
#   n name, t type, d diameter km, lon (-180..180 E), lat, o origin of the name, q quadrangle,
#   a approval status, y approval year, u gazetteer page
#
# Needs Python with GDAL (osgeo): uses the QGIS.app bundle if there's no python3 with it.
set -e
cd "$(dirname "$0")"

PY=python3
if ! python3 -c "import osgeo" 2>/dev/null; then
  PY=/Applications/QGIS.app/Contents/MacOS/python
  [ -x "$PY" ] || { echo "Need Python with GDAL (osgeo), or QGIS.app" >&2; exit 1; }
  export PROJ_DATA=/Applications/QGIS.app/Contents/Resources/qgis/proj
fi

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
curl -sSL -o "$TMP/names.zip" https://planetarynames.wr.usgs.gov/shapefiles/MARS_nomenclature_center_pts.zip
unzip -q -o "$TMP/names.zip" -d "$TMP"
mkdir -p data
"$PY" - "$TMP" <<'EOF'
import glob, json, sys
from osgeo import ogr
shp = glob.glob(f'{sys.argv[1]}/**/*.shp', recursive=True)[0]
out = []
ds = ogr.Open(shp)   # keep a reference: the layer dies with its datasource
for f in ds.GetLayer():
    g = f.GetField
    lon = g('center_lon')
    lon = lon - 360 if lon > 180 else lon
    out.append({
        'n': g('name'), 't': (g('type') or '').split(',')[0].strip(), 'd': round(g('diameter') or 0, 2),
        'lon': round(lon, 4), 'lat': round(g('center_lat'), 4), 'o': g('origin') or '',
        'q': g('quad_name') or '', 'a': g('approval') or '', 'y': (g('approvaldt') or '')[:4],
        'u': (g('link') or '').replace('http://', 'https://'),
    })
out.sort(key=lambda r: -r['d'])
with open('data/mars_names.json', 'w') as fh:
    json.dump(out, fh, ensure_ascii=False, separators=(',', ':'))
types = {}
for r in out: types[r['t']] = types.get(r['t'], 0) + 1
print(f'wrote data/mars_names.json: {len(out)} features; types: ' +
      ', '.join(f'{k} {v}' for k, v in sorted(types.items(), key=lambda kv: -kv[1])[:8]))
EOF
ls -l data/mars_names.json
