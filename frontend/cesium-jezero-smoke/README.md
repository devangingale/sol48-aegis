# Cesium Jezero smoke test

Throwaway check that the stack works: CesiumJS renders Jezero in 3D on a Mars globe, in the
browser, using only NASA data. Not the real frontend.

## Run

Serve the **repo root** (the page reads `../../poc-qgis/`), then open the page in a visible tab:

```sh
python3 -m http.server 8765 --bind 127.0.0.1
# http://127.0.0.1:8765/frontend/cesium-jezero-smoke/
```

Needs `poc-qgis/jezero_dem_poc.tif` and `jezero_hillshade_poc.tif` (Devang's MOLA POC, see
`poc-qgis/README.md`). Chrome pauses WebGL in background tabs, so a hidden tab stays black.

## What it does

- Reads the DEM and hillshade GeoTIFFs with geotiff.js 3.0.5.
- Feeds the DEM to a `CustomHeightmapTerrainProvider` on `Ellipsoid.MARS` (CesiumJS 1.146.0).
- Drapes a rainbow elevation ramp multiplied by the hillshade.
- Draws the 100 km exploration-zone ring and the DEM coverage box.
- Globe / Jezero buttons, vertical-exaggeration slider, 2D/3D toggle.
- No Cesium ion: `baseLayer: false`, `geocoder: false`, no access token.

## Known limits

- The DEM is a 1° box (~59 km), about 11% of the 200 km exploration zone. Outside it the
  surface is a flat placeholder at the DEM mean, not data.
- MOLA heights are relative to the areoid but drawn on the ellipsoid, so absolute heights are approximate.
- CesiumJS and geotiff.js load from jsDelivr. Bundle them via npm before demo day.
