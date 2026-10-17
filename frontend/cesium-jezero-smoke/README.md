# Cesium Jezero demo

Demo of the stack: CesiumJS renders Jezero in 3D on a Mars globe, in the browser, using only NASA
data. Not the real AEGIS frontend; a staging ground before that.

## Run

Fetch the CTX texture once (needs GDAL, or QGIS.app, plus Python with Pillow). The output goes to
`data/`, which is gitignored:

```sh
sh frontend/cesium-jezero-smoke/fetch-ctx.sh
```

Then serve the **repo root** (the page reads `../../poc-qgis/`) and open the page in a visible tab:

```sh
python3 -m http.server 8765 --bind 127.0.0.1
# http://127.0.0.1:8765/frontend/cesium-jezero-smoke/
```

Needs `poc-qgis/jezero_dem_poc.tif` and `jezero_hillshade_poc.tif` (Devang's MOLA POC, see
`poc-qgis/README.md`). Chrome pauses WebGL in background tabs, so a hidden tab stays black.

## Interface

- **Top bar:** Reset (default Jezero view, north up, 3D), Globe, Jezero, 2D / 3D, and
  **Explore Jezero**. The status text shows what loaded.
- **Layers** (collapsible), each tagged by what it is:
  - MOLA terrain — `SOURCE`. Toggling it off flattens the surface.
  - Elevation + hillshade — `DERIVED` from the MOLA DEM.
  - CTX imagery ~6 m — `SOURCE`.
  - DEM & CTX coverage — `OVERLAY` outlines (MOLA crop cyan, CTX footprint white dashed).
  - Exploration zone — `OVERLAY`, 100 km radius.
- **Vertical exaggeration:** 1–10× slider and a "True scale (1×)" button. Visual only.
- **Legend:** elevation colour bar with the crop's real min / mid / max, what the hillshade is, what
  CTX shows, and the map symbols.
- **Site panel:** click the Jezero marker. Latitude, longitude, MOLA elevation at the marker, DEM
  and CTX datasets, resolutions and coverage.
- **Terrain inspector:** click anywhere on the terrain. Latitude, longitude, MOLA elevation (or "no
  DEM data" outside the crop), distance from the marker, and which datasets cover that point.
- **Scale bar** (bottom left, measured at the view centre) and **compass** (bottom right; click to
  turn north up). Cesium has neither built in; both are drawn here from camera picks.
- **Explore Jezero:** 5 viewpoints with captions (context, floor and rim, western delta in CTX,
  Perseverance landing area, exploration zone and coverage). Auto-advances every 7 s after each
  flight; ◀ ❚❚ ▶, Exit or Esc. Exiting restores your layer settings.

On screens 720 px wide or less, the panel sections start collapsed.

## Source vs derived

- **Source values:** MOLA elevations (site panel, inspector, legend range) are read from the DEM,
  bilinear between 463 m posts, relative to the MOLA areoid. CTX is observed brightness.
- **Derived visualisation:** elevation colours, hillshade (sun azimuth 315°, altitude 45°),
  vertical exaggeration, the flat placeholder surface outside the DEM, and the edge feather.
- **Edge feather:** the outer 0.083° (≈5 km, ≈10 DEM pixels) inside the crop blends linearly from
  the DEM to the placeholder height (the DEM mean), and the elevation drape fades out over the same
  band (`FEATHER` and `featherWeight()` in `index.html`). Nothing outside the crop is extrapolated.
  Readouts in the band still show the DEM's own value and say the 3D surface there is blended.
- **Overlays:** exploration zone, coverage outlines, markers.
- **Stated facts:** the crater is about 45 km across (`poc-qgis/README.md`); Perseverance landed near
  18.44° N, 77.45° E on 18 February 2021 (NASA-reported, rounded). The Jezero marker is the
  approximate crater centre, not the landing site.

## Data

- Terrain: MGS MOLA MEGDR 128 px/deg (463 m), NASA PDS. 1° × 1° crop, 77.10–78.10° E,
  17.91–18.91° N, ≈56 × 59 km.
- Imagery: Mars 2020 Terrain Relative Navigation CTX orthomosaic (Fergason et al., USGS Astrogeology,
  from NASA MRO CTX images), 6 m/px, 5322 × 5040 px, 77.16–77.70° E, 18.21–18.72° N, ≈30 × 30 km.
  If `data/` is missing, the page runs without it.
- No Cesium ion: `baseLayer: false`, `geocoder: false`, no access token.

## Known limits

- The DEM is a 1° box, about 11% of the 200 km exploration zone. Outside it the surface is a flat
  placeholder at the DEM mean, not data.
- The edge feather flattens the outermost ~5 km of real relief. CTX's western edge sits about
  0.06° inside the crop, so a thin strip of CTX lies on feathered terrain.
- MOLA heights are relative to the areoid but drawn on the ellipsoid, so the 3D surface height is
  approximate. Readouts show the DEM value itself.
- The CTX texture (6 m) sits on 463 m MOLA terrain, so the relief under it is much coarser than the
  image. The matching 20 m CTX DTM is in the same USGS bucket.
- The CTX texture is one 2.5 MB WebP. A real build should tile it.
- CesiumJS and geotiff.js load from jsDelivr. Bundle them via npm before demo day.
