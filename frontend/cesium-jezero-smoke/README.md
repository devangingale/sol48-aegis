# Cesium Jezero demo

Demo of the stack: CesiumJS renders Jezero in 3D on a Mars globe, in the browser, using only NASA
data. Not the real AEGIS frontend; a staging ground before that.

## Run

Fetch the data once: the CTX texture (needs GDAL, or QGIS.app, plus Python with Pillow). The output goes to
`data/`, which is gitignored:

```sh
sh frontend/cesium-jezero-smoke/fetch-ctx.sh
sh frontend/cesium-jezero-smoke/fetch-mola-global.sh   # global relief, ~1.5 min
sh frontend/cesium-jezero-smoke/colourise-ctx.sh       # colourised CTX, ~30 s, after fetch-ctx.sh
sh frontend/cesium-jezero-smoke/fetch-names.sh         # IAU place names, a few seconds
sh frontend/cesium-jezero-smoke/fetch-ctx-dtm.sh       # Jezero 20 m CTX relief, 9.7 MB
sh frontend/cesium-jezero-smoke/fetch-ez-sites.sh      # 39 Exploration Zone CTX images, ~60 MB, ~2 min
sh frontend/cesium-jezero-smoke/colourise-ez-sites.sh  # colour versions from Viking, ~50 MB, ~3 min
sh frontend/cesium-jezero-smoke/fetch-ez-detail.sh     # ~40 m colour imagery for all zones, ~180 MB, ~8 min
sh frontend/cesium-jezero-smoke/fetch-ez-hires.sh      # ~5 m, 30 x 30 km patch per zone (like Jezero's), ~200 MB, ~35 min
sh frontend/cesium-jezero-smoke/fetch-ez-dem.sh        # ~200 m elevation per zone (+ 20 m at Gale, Hadriacus), ~60 MB
```

Then serve the **repo root** (the page reads `../../poc-qgis/`) and open the page in a visible tab:

```sh
python3 -m http.server 8765 --bind 127.0.0.1
# http://127.0.0.1:8765/frontend/cesium-jezero-smoke/
```

Needs `poc-qgis/jezero_dem_poc.tif` and `jezero_hillshade_poc.tif` (Devang's MOLA POC, see
`poc-qgis/README.md`). Chrome pauses WebGL in background tabs, so a hidden tab stays black.


## Application modules and local engine data

The page is served over HTTP (ES modules and Cesium CDN assets do not work from `file://`). Start from the worktree root:

```powershell
& "D:/NASA - P11/tools/gdal-env/python.exe" -m http.server 8766 --bind 127.0.0.1
# Open http://127.0.0.1:8766/frontend/cesium-jezero-smoke/
```

The HTML shell and BAGIS-style UI stay in `index.html`; styles are in `css/main.css`, `css/panel.css`, and `css/viewer.css`.

### JavaScript module map

Every runtime file under `js/` and `workers/` is either live (imported or started by the entry point) or an intentional stage stub:

| File | Status | Role |
|---|---|---|
| `js/bootstrap.js` | live | Loads pinned Cesium and signals readiness. |
| `js/entry.js` | live | Waits for Cesium and imports `main.js`. |
| `js/config.js` | live | Mars constants, data roots, and CDN versions. |
| `js/main.js` | live | Page runtime: layers, sites/markers/cards, camera controls, tour, inspector. |
| `js/core/viewer.js` | live | Cesium Mars viewer and shared view helpers. |
| `js/core/terrain.js` | live | Terrain loading and sampling. |
| `js/coordinates.js` | live | Circular longitude midpoint helper. |
| `js/overlays/grid.js` | live | Latitude/longitude grid. |
| `js/overlays/names.js` | live | Gazetteer labels and decluttering. |
| `js/sites/sites-store.js` | stub | F-2 engine site ingestion and ranking. |
| `js/routing/router-client.js` | stub | F-2 walking router bridge. |
| `js/routing/route-card.js` | stub | F-2 route card. |
| `js/routing/abort-layer.js` | stub | F-2 abort map. |
| `js/overlays/conditions.js` | stub | F-2 conditions and dose overlays. |
| `workers/ctx-worker.js` | live | Global CTX tile composition; started by `main.js`. |
| `workers/zone-stream-worker.js` | live | Zone CTX range reads; started by `main.js`. |
| `workers/router-worker.js` | stub | F-2 walking router worker. |

The prior `js/core/layers.js`, `js/sites/markers.js`, and `js/sites/site-card.js` were preparatory duplicates. Their implementations stay live in `js/main.js`, where layer toggles and site selection also connect to tour/camera behavior; one-line pointers mark those sections. The duplicate files were removed so each implementation has one source.

Engine outputs are staged under ignored `data/engine/` as links, never copied. From PowerShell, run `frontend/cesium-jezero-smoke/stage-engine-data.ps1`; pass `-AegisRoot` if the repository root differs from `D:\NASA - P11`. On Windows, directories use junctions and individual files use hard links when creating a file symlink would require administrator privileges. On POSIX, run `AEGIS_ROOT=/path/to/repo frontend/cesium-jezero-smoke/stage-engine-data.sh`.

Playwright is installed outside the repository in `D:/NASA - P11/tools/fe-test/`. Run both browser scenarios from the worktree root:

```powershell
$env:FE_SCENARIO = 'no-data'; node frontend/cesium-jezero-smoke/tests/smoke.mjs
& .\frontend\cesium-jezero-smoke\stage-engine-data.ps1
$env:FE_SCENARIO = 'engine-staged'; node frontend/cesium-jezero-smoke/tests/smoke.mjs
node frontend/cesium-jezero-smoke/tests/coordinates.test.mjs
```

The Playwright harness serves the worktree, waits for the viewer and first Cesium `tilesLoaded`, checks page console and failed requests, and saves four camera screenshots for each scenario to `D:/NASA - P11/orchestration/out/fe-shots/F-1-BOOT-MODULES/`. Since the no-data run necessarily omits optional local rasters, the harness fulfills only their local 404 responses with empty 204 responses so Chromium does not emit automatic failed-resource errors; app code still handles empty/malformed optional data through its existing safe fallback.

## Interface

Layout follows the BAGIS Earth Engine app pattern (header, left control panel, map with
Google-style controls). Its name, logo and Google branding are not reused, and the map is Mars data.

- **Header:** Sol 48 · AEGIS mark, and a search button that takes "lat, lon" in degrees, flies
  there and opens the inspector.
- **Left panel:**
  - **View:** Site (Jezero or any Exploration Zone), Camera presets for that site (site overview,
    top-down, low angle, orbit site, whole planet; distances scale with the site's size), and Scene
    mode (3D globe / 2D map). Reset returns to the selected site's overview, north up.
  - **Terrain Configuration:** vertical exaggeration 1–10× and "True scale (1×)". Visual only.
  - Data notes, then **Explore Jezero (Guided Tour)** in the framed run-style button.
  - **Map Layers**, each tagged by what it is:
    - MOLA terrain — `SOURCE`. Off flattens the surface.
    - Elevation colour — `DERIVED`: a colour gradient from the MOLA terrain heights over the whole planet
      (Cesium's ElevationRamp globe material), blended over the imagery. Range: this view (auto-stretched
      to the 2nd–98th percentile of heights in view, eased as you move), the selected site, or the whole
      planet (−8.2 to +21.2 km); opacity slider. Jezero's 1° box adds its hillshade.
    - CTX imagery ~6 m — `SOURCE`.
    - DEM & CTX coverage — `OVERLAY` outlines.
    - Exploration zone (100 km) — `OVERLAY`.
  - **Legend:** elevation colour bar with the current colour range, hillshade, CTX, map symbols.
- **Fly anywhere on Mars:**
  - **Double-click any point** (any tool mode, 3D or 2D) to fly there, centred on the surface, with the
    inspector open. Each double-click goes about a third of the remaining distance closer.
  - **Fly to tool** (target icon): a single click flies to the point.
  - Inspector buttons: **Fly here**, and **Orbit this point**, which circles the camera around it
    (~20°/s) until you press, drag or scroll on the map.
  - Free navigation still works everywhere: drag to pan, scroll or right-drag to zoom, Ctrl-drag or
    middle-drag to tilt and rotate. A hint chip shows these; "?" brings it back.
- **Details anywhere on Mars:**
  - **Sharper terrain where you fly:** when the camera stops within ~1,500 km of the surface, the page
    loads full 463 m MOLA relief for the 1° cell under the view centre (~10–15 s), then the 3° × 3°
    block around it (~30–45 s), straight from the USGS global DEM with byte-range requests, and blends
    it into the ~7.4 km global grid. A message at the top of the map shows progress. Keeps up to 64
    cells (~64 × 59 km × 59 km) in memory. Toggle: "Sharper terrain where you fly" under MOLA terrain.
  - **Place names:** 2,052 official IAU names (Gazetteer of Planetary Nomenclature). Each appears once
    the camera is within ~12× the feature's diameter. Click a name for its type, diameter, centre,
    quadrangle, what it's named after, approval status, and a link to its gazetteer page.
  - **Lat/lon grid:** planetocentric latitude and east longitude 0–360°, spacing 30° down to 0.25° by
    zoom, labelled through the view centre. Redrawn when the camera stops.
  - **Inspector extras:** slope (from the finest elevation source at the point, over a 2-post
    baseline, `DERIVED`), local relief within 5 km (or more on the coarse grid), the smallest named
    feature the point lies in, and the nearest other named feature.
- **Map controls:**
  - Top left: Navigate / Inspect / Fly to tools, zoom in/out, reset (Jezero overview, north up, 3D),
    compass (click for north up), "?" for camera help.
  - Top right: **Elevation | Imagery** switch, full screen. Elevation turns the planet-wide elevation
    colours on over the imagery; Imagery (the default) turns them off.
  - Bottom right: scale bar, measured at the view centre.
- **Cards on the map:** the site panel (click the Jezero marker) and the terrain inspector (click the
  terrain in Inspect mode) with latitude, longitude, MOLA elevation, distance from the marker and
  data coverage.
- **Explore Jezero:** 5 viewpoints with captions. Auto-advances every 7 s after each flight;
  ◀ ❚❚ ▶, Exit or Esc. Exiting restores your layer settings.

Below 760 px wide, the panel stacks above the map.

**Default imagery:** Viking colour (NASA Trek) everywhere, which renders as one consistent source.
Sites carry their own sharper textures: Jezero's 6 m CTX and, for the selected Exploration Zone, its
~80 m CTX image, both coloured with Viking so they blend into the globe. The global 5 m CTX is
optional (off): mixing its tiles with Viking at different zoom levels looks patchy in tilted views
(near tiles one way, far tiles another), which is why it's no longer the default.

**Exploration Zone colour:** `colourise-ez-sites.sh` reads the ~9 NASA Trek Viking tiles (level 7,
~330 m) over each zone and writes `data/sites/<id>_colour.webp`: `viking × (ctx / ctx_lowpass)`,
with the CTX low-pass at Viking's pixel size, so colour and large-scale brightness are Viking's and
CTX adds the finer detail. Only the selected zone's texture is loaded (several ~3,000 px textures at
once stalled the page); it's used when the global CTX is off.

**How global CTX is drawn:** every tile is composed in a Web Worker. Raw mode keeps CTX pixels
unchanged and fills coverage gaps with greyscale Viking (×1.35 to match CTX). Colour mode takes colour
and large-scale brightness from Viking and only fine detail from CTX: `viking × (ctx / ctx_coarse)`,
where `ctx_coarse` is the same spot in the CTX tile three levels up, so near tiles match the plain
Viking drawn farther away and neighbouring tiles agree. CTX stops at 70° S/N (the polar mosaic is a seasonal patchwork that fans out on the
lat/lon grid) and fades out per pixel row over the last 4°, so there's no hard edge against Viking.
THEMIS stays optional, off by default.

**Every site, like Jezero:** selecting a zone (View → Site, or its marker) gives it
- a **details card** computed from our data: area, latitude band, distance to Jezero, MOLA elevation at
  the centre, range, relief, mean and mean slope over 41 × 41 samples, and every IAU-named feature
  inside the zone with counts by type and the largest ones;
- **463 m terrain ready on arrival:** the whole zone's MOLA cells are loaded on selection (~1 min for a
  5 × 5° zone), and the card's statistics are recomputed from them;
- a **100 km exploration-range ring** around its centre (yellow), with the dashed footprint;
- a **guided tour**, "Explore <site>": overview, centre, lowest and highest sampled points, and the
  footprint, with captions from the zone's real numbers and nearest IAU names;
- **~40 m colour imagery** (`fetch-ez-detail.sh`: each mosaic's ~6,000 px overview level, coloured
  with Viking, split into 4 quadrants loaded one at a time), falling back to ~80 m;
- **a Jezero-style ~5 m patch** (`fetch-ez-hires.sh`): a ~30 × 30 km window of the CTX mosaic at its
  native resolution around the zone centre (moved to the nearest fully imaged spot if the centre is in
  a gap), read with range requests rather than downloading the 1.4–4 GB files. Coloured the same way, so
  it matches the 40 m layer under it; outlined in dashed white, and a "Full-resolution close-up" tour
  step. Terrain stays 463 m MOLA: USGS 20 m CTX elevation models exist only for a few sites (Jezero's
  is used).
- **The whole zone at ~5 m, streamed** ("Zone CTX ~5 m, streamed" layer): when you zoom in, the tiles on
  screen are read straight from the zone's USGS CTX mosaic (range requests; nothing is stored), at
  10–5 m/px. Colour = the 40 m colour layer × (CTX ÷ the same CTX at 40 m), so it is identical to the
  layer under it at 40 m scale and only adds detail; tiles sharpen in as they arrive (~2 s each).
- **Zone terrain at ~200 m** (`fetch-ez-dem.sh`): the HRSC + MOLA blended DEM v2 (USGS; ESA Mars Express
  HRSC stereo blended with NASA MGS MOLA), read row by row for each zone's box only. Loaded on selection
  (~1 s) and blended into the terrain; Gale and Hadriacus Palus add their 1 m HiRISE DTM mosaics read at
  20 m, like Jezero's 20 m CTX DTM.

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

- **Global imagery:** Viking MDIM 2.1 colour mosaic (NASA Viking Orbiter images, mosaic by USGS
  Astrogeology), **streamed live** from NASA Mars Trek (JPL) as map tiles, levels 0–7 (down to
  ~330 m/px). Needs internet during the demo; if trek.nasa.gov is unreachable the globe shows its
  base colour and the layer row says so. Trek's tile grid is 2 × 1 at level 0, the same as Cesium's
  `GeographicTilingScheme`, and it sends `Access-Control-Allow-Origin: *`.
- **Global detail imagery:** THEMIS daytime infrared controlled mosaic (NASA Mars Odyssey, ASU),
  100 m source, streamed from NASA Mars Trek, levels 0–9 (~80 m/px). Drawn at 70% over Viking from
  terrain level 5 inward, so zoomed-in views get ~4× finer texture than Viking alone. Greyscale; its
  brightness is daytime surface temperature (rock vs dust), not visible colour. Sub-layer
  "THEMIS 100 m detail".
- **Optional global CTX, ~5 m (third-party host):** the CTX global mosaic (NASA MRO CTX images,
  Caltech Murray Lab mosaic, uncontrolled) down to ~5 m/px over ~99% of Mars. Listed on NASA Mars
  Trek, but the tiles are served by **Esri ArcGIS** (`astro.arcgis.com`), so the sub-layer
  "CTX ~5 m, global" is tagged `THIRD-PARTY HOST`. **On by default** (chosen so all of Mars looks like
  Jezero); untick it to stop contacting Esri. 512 px tiles, 2 × 1 at
  level 0 on the Mars 2000 sphere, levels 0–12; drawn at 85% from terrain level 6 inward. Being
  uncontrolled, it can be offset by tens of metres from MOLA. A spot check of 20 tiles found one
  truncated on the server (browsers draw the part that arrived).
- **Colourised global CTX (live, `DERIVED`):** with "Colourise CTX with Viking" on (default), each
  CTX tile is combined in the browser with the matching Viking tile:
  `out = viking_hue × ctx × 0.74 × sqrt(viking_brightness / 96)`. Hue from Viking; brightness and
  detail from CTX, nudged by Viking's brightness so light and dark regions survive without clipping.
  The CTX mosaic is normalised to ~130 everywhere and Viking averages ~96 (measured at 10 sites), so
  the gain keeps average brightness matched. Per-pixel only, so no seams between tiles. Esri tiles
  that fail to decode (a few are truncated on the server) fall back to Viking colour alone. The same
  switch turns Jezero's local CTX colour on or off.
- **Performance:** the colourising runs in two Web Workers, so the page's main thread only renders.
  Terrain tiles cost ~1–2 ms each to build, including areas with on-demand 463 m cells (numeric cell
  keys, neighbours precomputed per cell). Measured at Gale with all layers on: ~85 fps, ~11 ms per
  frame. The terrain provider is only rebuilt for new 463 m data when the camera is within ~400 km;
  from farther away the data is picked up as finer tiles load.
- **Label de-clutter:** Cesium draws every label even when they overlap, so the page shows them by
  priority (the site marker, then larger features first) and hides any that would overlap one
  already shown, sit behind the planet, or be beyond their display distance. Grid labels avoid
  names. Re-evaluated as the view changes.
- **Rendering resolution:** the viewer renders at the display's full pixel density
  (`useBrowserRecommendedResolution: false`; Cesium otherwise halves it on Retina screens) and uses
  `globe.maximumScreenSpaceError = 1.5` (default 2) for finer terrain and imagery levels.
- **Global relief:** USGS MOLA DEM global mosaic (NASA MGS MOLA data), 463 m source, reduced to a
  2880 × 1440 grid (~7.4 km/px) by `fetch-mola-global.sh`: the centre sample of every 16 × 16 block,
  fetched as parallel byte-range reads (~130 MB, about 1.5 min). Output `data/mola_global_7km.tif`
  (5.5 MB, gitignored). Range −8,170 to +21,184 m. Over the Jezero box its mean matches the crop's
  (−2,300 m). Without it the globe is the old flat placeholder.
- **Jezero terrain:** MGS MOLA MEGDR 128 px/deg (463 m), NASA PDS. 1° × 1° crop, 77.10–78.10° E,
  17.91–18.91° N, ≈56 × 59 km. Its outer ~5 km feathers into the global grid.
- **CTX colourising:** CTX is a single-band camera, so its images are greyscale. `colourise-ctx.sh`
  makes `data/jezero_ctx_6m_colour.webp` (1.3 MB): hue from the Viking colour mosaic under the
  footprint (a 142 × 135 px window, ~55 KB of byte-range reads), smoothed over ~2 km; all brightness
  and detail from CTX, scaled to Viking's mean brightness there so the patch matches the globe; edges
  fading to transparent over ~2.4 km. A `DERIVED` sub-layer, "Colourise with Viking", on by default;
  switching it off shows the original greyscale. The colour is not observed at 6 m.
- **Jezero 20 m relief:** Mars 2020 Terrain Relative Navigation CTX DTM (USGS Astrogeology, from NASA
  MRO CTX stereo), 20 m/px, 1596 × 1512 px, same footprint and CRS as the CTX image, heights tied to
  MOLA. `fetch-ctx-dtm.sh` → `data/jezero_ctx_dtm_20m.tif` (5 MB, gitignored). Checked against the
  MOLA crop over 4,420 overlapping MOLA pixels: mean difference −2.9 m, std 26 m (the DTM's extra
  detail), so it blends in without a step. It's the finest terrain source: inside its footprint it
  replaces MOLA, blending over its outer ~1.2 km. The inspector reports it, with slope over a 40 m
  baseline (e.g. 7.5° at the delta front, where MOLA shows ~1°). Sub-layer "CTX 20 m relief (Jezero)".
- **Exploration Zones:** USGS CTX mosaics of NASA's candidate human Exploration Zones (2015 Human
  Landing Sites workshop; NASA MRO CTX images, block-adjusted), one 1.4–4 GB GeoTIFF per site at ~5 m.
  `fetch-ez-sites.sh` reads only each file's reduced-resolution level ~3,000 px across (~80 m/px; a
  few at ~160 m), via HTTP range reads, so all 39 sites take ~60 MB (`data/sites/`, gitignored) and
  ~2 minutes. `data/sites/sites.json` lists each site's bounds, sizes and source URL. In the page:
  38 cyan markers (Jezero keeps its own detailed data), a View → Site selector, a details card, the
  selected zone's footprint, and each zone's texture loaded only within ~2,500 km of the camera,
  under the 5 m global CTX.
- **Downloads:** only files for our sites are downloaded (disk space); global layers are streamed.
- **Jezero imagery:** Mars 2020 Terrain Relative Navigation CTX orthomosaic (Fergason et al., USGS
  Astrogeology, from NASA MRO CTX images), 6 m/px, 5322 × 5040 px, 77.16–77.70° E, 18.21–18.72° N,
  ≈30 × 30 km. If `data/` is missing, the page runs without it.
- **On-demand 463 m terrain:** the same USGS MOLA global DEM, read in the browser. Rows are fetched as
  byte ranges (the bucket sends CORS headers and allows `Range`), spread over S3's four official
  hostnames for the bucket because each request is latency-bound (~1 s) and browsers allow 6
  connections per host. Checked against the source pixels: the page's value at 17.5° N, 76.5° E
  (−2,142 m) lies between its four neighbouring posts (−2,163 to −2,135 m).
- **Place names:** IAU / USGS Gazetteer of Planetary Nomenclature, Mars centre points, via
  `fetch-names.sh` → `data/mars_names.json` (430 KB, gitignored). The gazetteer gives Jezero as
  47.5 km across, centred at 77.69° E, 18.41° N; the site marker (77.6° E, 18.4° N) is approximate.
- No Cesium ion: `baseLayer: false`, `geocoder: false`, no access token.

## Known limits

- The Jezero DEM is a 1° box, about 11% of the 200 km exploration zone. Outside it, relief is the
  ~7.4 km global grid, which smooths out anything smaller than tens of kilometres.
- On-demand terrain needs internet and takes ~10–45 s per area; it stops loading in background tabs,
  and cells within ~2° of ±180° longitude or beyond ±84° latitude aren't loaded.
- Global imagery depends on trek.nasa.gov at demo time. Mirroring the tiles locally (levels 0–5,
  ~120 MB) would remove that dependency.
- The edge feather flattens the outermost ~5 km of real relief. CTX's western edge sits about
  0.06° inside the crop, so a thin strip of CTX lies on feathered terrain.
- MOLA heights are relative to the areoid but drawn on the ellipsoid, so the 3D surface height is
  approximate. Readouts show the DEM value itself.
- Under the CTX image the relief is now 20 m (CTX DTM); elsewhere in the crop it's 463 m MOLA.
- The CTX texture is one 2.5 MB WebP. A real build should tile it.
- CesiumJS and geotiff.js load from jsDelivr. Bundle them via npm before demo day.
