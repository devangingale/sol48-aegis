# Marswalk — EVA planner for Mars (feature by Archisa)

Marswalk plans astronaut walks outside the base (**EVA**s). Click a start and a goal on a 3D Mars globe and it returns:

- **Up to 3 different routes**, each with walking time, distance, climb and steepest slope.
- **Whether the walk fits the time budget**: the round trip plus stops must fit 6.4 h (8 h minus a 20 % reserve).
- **Radio gaps** along the route, where the walker loses line of sight to the base.
- **Dust and daylight conditions** for the chosen season.

It is **rule-based analysis of real NASA/USGS data**, not machine learning. Every threshold is written down in
`config/settings.yaml` with its source, or marked "team assumption".

- **Jezero Crater** (Perseverance's landing site) is the **high-detail region**. It uses the 20 m CTX terrain and the 1 m HiRISE terrain, and was checked against 182 real Perseverance stops.
- **Anywhere else** between 50° S and 50° N you get an **estimate only** from the 200 m whole-Mars terrain. Those routes are labelled as estimates and are never presented as safe.

> Status: working end to end on Archisa's machine (215 tests pass). This folder is a self-contained copy of the
> project. It does not touch `data/`, `engine/` or `frontend/`. Nothing here produces `sites.json` yet (see
> "How this fits the team plan" below).

---

## Quick start (Windows, Python 3.11)

Run everything from **this folder** (`features/marswalk/`):

```
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install --use-feature=truststore -r requirements.txt
.venv\Scripts\python run_server.py
```
Then open **http://localhost:8000/** for the 3D view. `--use-feature=truststore` is only needed on networks with SSL
inspection; drop it if pip works without it.

**The server needs the data files** (next section). Without them it cannot start, but you can still see the demo:

- **No data, no server, no internet:** double-click **`demo/offline_demo.html`**. It holds saved real answers and
  a map inside one file.
- **Saved API answers:** `demo/*.json` holds raw API responses, useful for building UI against.

Other commands:
```
.venv\Scripts\python run_all.py              # rebuild every output file in outputs/ (needs the data)
.venv\Scripts\python -m pytest -m "not slow" # fast tests
.venv\Scripts\python -m pytest               # all tests (needs the data)
```

---

## Data you need to download (not in git: about 18 GB)

Put these files **directly in this folder** (paths are set in `backend/io_utils.py`, `RAW`). They are git-ignored.
The raw data is treated as read-only: the code never edits it.

| Dataset | File / folder | Size | Credit |
|---|---|---|---|
| CTX DEM 20 m (Jezero) | `M20_JezeroCrater_CTXDEM_20m.tif` | 87 MB | Mars 2020 TRN CTX DEM, NASA/JPL/USGS |
| HiRISE DTM 1 m (Jezero) | `JEZ_hirise_soc_006_DTM_MOLAtopography_DeltaGeoid_1m_Eqc_latTs0_lon0_blend40.tif` | 1.8 GB | USGS Astrogeology |
| MSR HiRISE mosaics v003 | `MSR_TRN_HiRISE_soc_003_USGS_release_aug2024_mosaics/` | 2.2 GB | USGS, https://doi.org/10.5066/P13CPYYU |
| HiRISE photo | `ESP_088206_1985_RED.JP2` | 220 MB | NASA/JPL/University of Arizona |
| Perseverance path + stops | `rover_path_full.geojson`, `rover_points_full.geojson` | <1 MB | NASA/JPL |
| Geologic map | `sim3464_database/` | 490 MB | Sun & Stack (2020), USGS SIM 3464 |
| Dust (13 Mars years) | `krigedcdod_v2/` (+ `griddedcdod_v2/` for cross-checks) | 0.7 + 0.7 GB | Montabone et al. 2015, 2020 (CC BY-SA 3.0) |
| Whole-Mars DEM 200 m | `Mars_HRSC_MOLA_BlendDEM_Global_200mp_v2.tif` | 11.4 GB | USGS HRSC+MOLA blend v2 |
| Whole-Mars colour 925 m | `Mars_Viking_ClrMosaic_global_925m.tif` | 0.8 GB | Viking colour mosaic, NASA/JPL/USGS |

**Download command for the global DEM.** It resumes if the connection drops; run it again until the file is
11,384,463,908 bytes, then remove `.part`:
```
curl.exe -L -C - --retry 20 -o Mars_HRSC_MOLA_BlendDEM_Global_200mp_v2.tif.part https://planetarymaps.usgs.gov/mosaic/Mars/HRSC_MOLA_Blend/Mars_HRSC_MOLA_BlendDEM_Global_200mp_v2.tif
```

**Optional files.** The global DEM and the Viking colour mosaic are optional. Without them Marswalk works only
inside Jezero, with a plainer colour map.

---

## What's in this folder

| Path | What |
|---|---|
| `backend/` | All logic: terrain/slope, routing, science stops, dust, sun, radio, whole-Mars tier, 3D heights and imagery |
| `backend/api.py` | HTTP API (FastAPI) |
| `backend/service.py` | What each API endpoint does |
| `frontend/cesium.html` | **3D view** (CesiumJS 1.146, stored locally in `frontend/vendor/`, so it works offline) |
| `frontend/test.html` | 2D test page (Leaflet) |
| `config/settings.yaml` | Every threshold, with its unit, source and reason; most are still `proposed` |
| `config/science_priority.csv` | Science priority per geologic unit: **empty, to be filled by the team** |
| `docs/API.md` | **API contract** for anyone building UI: every endpoint, field and unit |
| `demo/` | Offline demo + saved responses |
| `figures/` | PNG charts (terrain, validation, dust, sun, radio) |
| `tests/` | pytest suite |
| `AGENTS.md` | Decision log: why every choice was made, with numbers |
| `HANDOFF.md` | Short summary of everything done so far and what is still open |
| `route_planner_v2.py`, `science_stops.py`, … | Original first scripts, kept as reference |

### API at a glance (full contract in `docs/API.md`)

| Endpoint | Returns |
|---|---|
| `GET /api/info` | Data tiers, defaults, settings summary |
| `GET /api/point?lon=&lat=` | Elevation, slope, walking class, geologic unit, dust/sun at one point |
| `POST /api/route` | Up to 3 route alternatives + Safest, times, profiles, radio gaps, conditions |
| `POST /api/explore` | Everything reachable within an EVA time budget (rings + suggested stops) |
| `GET /api/overlay.png` | Map image for a lon/lat box: walking classes, slope, elevation or realistic colour |
| `GET /api/heightmap` | Terrain heights for one 3D tile |
| `POST /api/elevations` | Heights for a list of points |
| `GET /api/dust_calendar` | Dust season table (13 years of history, **not a forecast**) |
| `GET /api/validation` | Comparison with Perseverance's stops |

Live docs: http://localhost:8000/docs once the server is running.

---

## Key results (Jezero demo)

- **Terrain from orbit underestimates steepness.**
  - The 20 m terrain hides steep patches the rover actually met (r = 0.54 against rover tilt); the 1 m terrain agrees much better (r = 0.81–0.85).
  - So every route is planned at 20 m and then re-checked at 1 m. A route that looks "94 % easy" at 20 m is only 39 % easy at 1 m.
- **The demo EVA fits the budget.** Walking takes 5.29 h, plus 3 stops of 20 min, for 6.29 h, inside the 6.4 h budget. On the way it crosses all 5 geologic units, including the delta.
- **Direct radio to the base is not viable.** Only 3.9 % of the route has line of sight. The team chose an orbital relay plus 5 pre-placed masts, which gives 66 % contact.
- **Daylight is not the limit.** The 10.4 h window holds every EVA option; the time budget is the limit.
- **Dust:** global dust storms happened in 3 of 13 recorded Mars years. Bins are GO / CAUTION / NO-GO by season.

---

## How this fits the team plan (`AGENTS.md` at the repo root)

- **Where it lives:** in `features/` (Archisa's folder). It touches no other folder.
- **`sites.json`:** Marswalk does **not** produce `sites.json` yet. Its slope, walking-class and dust results could
  feed the `terrain` and `climate` layers of the scoring engine. That needs agreement with Devang (engine) and a
  Decision-log entry before anything changes.
- **Frontend:** Samruddhi can use `docs/API.md` or the saved `demo/*.json` responses directly.
- **Large data:** none is committed. The nested `.gitignore` here plus the root one block it.
- **CSV exception:** `config/science_priority.csv` (399 bytes, a template, not data) was added on purpose despite
  the root `*.csv` rule, because the code reads it.

## Open decisions (shown as PENDING in the app)
- **Science priorities:** fill `config/science_priority.csv`. Until then SCIENCE routes and stop selection are skipped.
- **Proposed settings:** about 25 values in `config/settings.yaml` are `status: proposed`. Examples:
  - the 20 % time reserve
  - the dust thresholds
  - mast count and antenna heights
- **Citations:** a few are still TODO (links/DOIs), listed in `backend/io_utils.py`.
