# Marswalk (sol48) — Handoff

NASA Space Apps 2026 · Challenge *Interplanetary Survival Guide: Martian Map*.
A rule-based planner for walks by astronauts outside the base (EVAs) on Mars. It uses real NASA/USGS data and
no machine learning. Jezero Crater is the high-detail region; outside Jezero you can click anywhere between
50° S and 50° N and get an estimate.

Last updated: 2026-10-17. Full reasoning for every choice: `AGENTS.md` (decision log). API contract:
`docs/API.md`. Output field guide: `outputs/SCHEMA.md`.

---

## 1. How to run (Windows, Python 3.11)

```
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install --use-feature=truststore -r requirements.txt   # truststore needed on this network
.venv\Scripts\python run_all.py          # batch: regenerates every file in outputs/ and figures/
.venv\Scripts\python -m pytest           # 215 tests (-m "not slow" skips the real-data ones)
.venv\Scripts\python run_server.py       # API + 3D view at http://localhost:8000/ (loads data once, ~5 s)
```

| Page | URL |
|---|---|
| 3D view (CesiumJS, default) | http://localhost:8000/ → `/test/cesium.html` (options `?view=jezero\|gale\|mars`, `&autodemo=1`, `&debug=1`, `&offline=1` = local imagery only) |
| 2D test page (Leaflet) | http://localhost:8000/test/test.html |
| Live API docs | http://localhost:8000/docs |
| Offline demo (no server, no internet) | run `scripts\save_demo.py`, then double-click `demo/offline_demo.html` |

Screenshot check of the 3D page (headless Edge): `.venv\Scripts\python scripts\screenshot_3d.py out.png [url] [seconds]`.
Headless browsers need `?timerloop=1` in the URL, or Cesium stops after the first frame.

---

## 2. Project rules (from the user)

- Work in small phases. After each phase: run it, show the key numbers and plots, explain simply, then **stop and wait for "go"**.
- The user is a beginner, so explain each new idea in 1–2 plain sentences.
- Ask before downloading anything over 500 MB, installing heavy tools, or deleting files.
- **Raw data is read-only.** Never move, edit or delete it. Paths are listed once in `backend/io_utils.py` (`RAW`).
- Never invent data or numbers. Label anything unknown.
- This is rule-based analysis. Don't call it "AI" or "a trained model".
- Every threshold lives in `config/settings.yaml` with its value, unit, source (or "team assumption") and reason. Undecided values are `null`, and the code refuses to run with them.
- Every output carries provenance.

---

## 3. Data (project root, read-only)

| Dataset | File | Use |
|---|---|---|
| CTX DEM 20 m | `M20_JezeroCrater_CTXDEM_20m.tif` | Main Jezero terrain; in memory (90 MB) |
| HiRISE DTM 1 m | `JEZ_hirise_soc_006_…_blend40.tif` | Walker-scale check of routes (±150 m corridor); 3D heights when zoomed in |
| MSR HiRISE soc_003 mosaics | `MSR_TRN_HiRISE_soc_003_…/` | Covers only the west end of the route; its confidence (FOM) map flags bad DTM pixels |
| HiRISE image | `ESP_088206_1985_RED.JP2` | Real photo layer in 3D |
| Perseverance path and stops | `rover_path_full.geojson`, `rover_points_full.geojson` | Validation (182 unique stops) |
| Geologic map | `sim3464_database/` | Map units for science stops |
| Dust | `krigedcdod_v2/` (analysis), `griddedcdod_v2/` (cross-check) | Dust calendar and storm rule |
| Global DEM 200 m | `Mars_HRSC_MOLA_BlendDEM_Global_200mp_v2.tif` (11.4 GB, downloaded with the user's OK) | Whole-Mars tier; read in windows |
| Viking colour 925 m | `Mars_Viking_ClrMosaic_global_925m.tif` (0.8 GB, downloaded with the user's OK) | Realistic colour in 3D |
| SWIM products | `SWIMProducts/` | Browse PNGs only, so not used |

The old scripts (`calculate_slope.py`, `route_planner_v2.py`, `science_stops.py`, …) are kept untouched as
reference. New code is in `backend/`.

---

## 4. What has been done

### Batch analysis (phases 0–8) → `outputs/`, `figures/`
| Phase | Result |
|---|---|
| 0 Inventory | Checked every file's coverage, projection and gaps → `outputs/inventory.json` |
| 1 Terrain | Slope uses the true east–west pixel size for each row. NoData pixels get slope = NaN. Walking classes: easy <5°, medium 5–<15°, hard 15–<20°, no-go ≥20°. Roughness is kept as an information layer only. |
| 2 Validation | Compared against 182 rover stops. CTX underestimates slope (r = 0.54, bias −1.35°); HiRISE agrees much better (r = 0.81–0.85). The elevation match is not independent validation. |
| 3 Routing | Time cost = 3D distance ÷ class speed, plus a Naismith climb penalty. Three options: FASTEST, SAFEST (hard cells blocked) and SCIENCE (needs team priorities). Every route is re-planned on HiRISE 1 m: the CTX route that looks "94 % easy" is only 39 % easy at 1 m. |
| 4 Science stops / EVA plan | One candidate per map unit; stops are labelled by feature type. Time budget = 8 h × (1 − 0.2 reserve) = 6.4 h. **Team decision:** a closer goal (77.3400 E, 18.4837 N) and 3 stops gives 5.29 h walking + 1 h of stops = 6.29 h, which fits. |
| 5 Dust | Uses the kriged grid cell nearest Jezero (cdod610), one status per 30° Ls bin from its 90th percentile: GO < 0.3 ≤ CAUTION < 0.6 ≤ NO-GO. The storm rule finds the global storms of MY25, 28 and 34 (3 of 13 years). There is also a dust table for the whole planet (`dust_global.npz`). |
| 6 Sun | Uses marstime with WEST longitude, checked against the Perseverance landing time. Demo sol: MY39 Ls 90 (16 Apr 2027). The 10.4 h daylight window is not the limit; the time budget is. |
| 7 Radio | Direct line of sight covers only 3.9 % of the route. **Team decision:** orbital relay plus 5 masts gives 66 % contact. |
| 8 Export | Everything is in lon/lat. PNG + bounds and COG layers, `eva_plan.json` with go/no-go checks and PENDING decisions, `SCHEMA.md` (a test checks every field is documented). |

### Interactive API (phases A–E) — FastAPI, `backend/api.py` (thin) + `backend/service.py`
- Data is loaded once in `AppData` (`backend/context.py`). The batch run and the API share the same pure functions; all 12 outputs were checked identical to the batch baseline.
- Routing uses vectorised costs and scipy Dijkstra: an 8 km route takes about 0.1 s, a 20 km route about 1.2 s.
- Endpoints:

| Endpoint | What it does |
|---|---|
| `/api/info` | Data and settings summary |
| `/api/point` | Information for one point |
| `POST /api/route` | Route between two points (details below) |
| `POST /api/explore` | Reachable area within the budget, with rings and suggested stops |
| `/api/overlay.png` | Map overlay image |
| `/api/heightmap` | Terrain heights for the 3D view |
| `POST /api/elevations` | Heights for a list of points |
| `/api/dust_calendar` | Dust season table |
| `/api/validation` | Rover validation results |
| `/layers` | Overlay PNGs |

- `POST /api/route` options:
  - CTX planning, optionally refined on HiRISE.
  - Radio gaps along the route.
  - `fits_daylight`.
  - Dust and sun conditions.
  - Up to 3 **alternatives** A/B/C, found by penalising earlier routes.
  - An `alternatives_summary`: quickest, shortest, least climb, gentlest, best radio.
- Bad input returns HTTP 400 `{"error": ...}`.
- A click on no-go ground is snapped to walkable ground within 300 m, with a warning.
- An LRU cache keeps the last responses.
- The demo backup is `demo/offline_demo.html` plus `demo/*.json`.

### Whole-Mars tier (latitudes within ±50°)
- `sources.GlobalDem` reads small windows of the 200 m DEM and `terrain.LocalGrid` turns each one into a metre grid. Routes across the 180° longitude line work.
- The +180° no-data column is filled from the column next to it.
- Answers carry `data_tier`:
  - `jezero_high_detail`.
  - `global_estimate`: labelled "ESTIMATE ONLY". FASTEST route only, slope ranges instead of classes, no science stops, no 1 m refinement.
- Speeds measured: global point 0.02 s, routes about 0.2 s, overlays about 0.2 s.

### 3D view — `frontend/cesium.html` (CesiumJS 1.146, stored locally, works offline)
- The globe is a sphere with R = 3,396,190 m, not Cesium's flattened `Ellipsoid.MARS` (that would shift latitudes by about 0.3°).
- Terrain comes from `/api/heightmap` (`backend/heights.py`):

| Tile spacing | Height source |
|---|---|
| ≤ 15 m | HiRISE 1 m |
| ≤ 400 m | CTX 20 m |
| Otherwise | Global 200 m DEM |

- The height slider defaults to true scale (×1).
- **Realistic look** (user chose option A + C):

| Layer | Source | Notes |
|---|---|---|
| `color` | Local Viking colour mosaic × relief shading | Works offline |
| `photo` | The real HiRISE photo | Coloured with a fixed Mars tan; the Viking colour turned it purple |
| Online, when reachable | NASA Trek Viking 232 m and Esri OnMars global CTX photos (~5 m) | Esri is used from zoom level 6, with a light `tan` wash (40 %) over the grey photos |
| Analysis colours | Walking classes / slope | A switch, off by default; drawn per pixel up to 400 m/px |

- All route, explore and point features are unchanged: route chooser table, radio gaps, science labels.
- Bugs fixed while building it:
  - A tile ending exactly at +180° was one pixel too wide.
  - Views partly outside a raster stretched the data.
  - A provider `minimumLevel` above about 2 made the globe black. Use the layer option `minimumTerrainLevel` instead.
- `scripts/screenshot_3d.py` takes real screenshots for checking. Verified screenshots so far:
  - Jezero routes A/B/C plus Safest ("Done in 1.47 s").
  - The colour globe.
  - Gale in 3D.

---

## 5. Open items

### Team decisions still pending (shown as PENDING in `eva_plan.json`)
- Science priorities in `config/science_priority.csv`. Without them SCIENCE routes are skipped and no stops are selected.
- About 25 settings marked `status: proposed` in `config/settings.yaml`, for example:
  - the 20 % reserve
  - SAFEST weights
  - dust thresholds
  - antenna heights and the 5 masts
  - alternatives settings
  - global-tier speed limits (`global_tier.time_uses_walker_slope_limits`)
- MY36 dust event (17 sols, Ls 313–323): currently classed as not a global storm. TODO: check the literature.

### Documentation TODOs
- Citations still marked TODO (links/DOIs): CTX DEM, HiRISE DTM, rover path, SIM 3464 DOI, Viking mosaic.

### 3D view
- Horizontal seam in the Gale view: **checked 2026-10-17, it is in the online Esri CTX photo mosaic** (a brightness step between its source images or its zoom levels). It stays after 150 s of loading, does not move when the Trek→CTX switch changes from level 6 to 3, and disappears with `?offline=1`. Our terrain is fine. Left as is (outside data); the switch stays at level 6.

### Known limits (stated, not hidden)
- The crater-rim horizon is not modelled for the sun.
- Orbiter pass times are not modelled.
- The global tier is an estimate only.
- cdod610 is normalised to 610 Pa.

---

## 6. Gotchas for whoever continues
- Git Bash rewrites `/vsicurl/` paths, and its `tar` mistakes `C:` for a host name. Use Python's `tarfile` instead.
- marstime longitude is **west**-positive.
- Cesium providers: never set `minimumLevel` above about 2. Use the layer `minimumTerrainLevel` instead.
- Headless screenshots: add `?timerloop=1` to the URL and start Edge with `--remote-allow-origins` (the script already does this).
- `tile_cache_size` belongs under `api:` in `settings.yaml`.
- A test fails if an API field is missing from `docs/API.md` or an output field is missing from `outputs/SCHEMA.md`.
