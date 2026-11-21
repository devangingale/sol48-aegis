# Handoff: Sol 48 / AEGIS frontend

**Every new session reads this file first, then `AGENTS.md`.** Update it at the end of each session:
add to the progress log, move finished items out of "Next steps", and record new decisions and gotchas.

Last updated: 2026-10-18, by Samruddhi (`sam-k26`) with Claude Code.

## Status at a glance
- **Branch:** `frontend/cesium-jezero-smoke` (pushed). This is a smoke-test / demo branch, kept off
  `main` on purpose; PR #4 was opened and closed unmerged. Open a PR to `main` only when the demo is
  ready. **Only humans merge.** `main` is untouched at `e6a66b5`.
- **What exists:** a Cesium Mars globe demo viewer in `frontend/cesium-jezero-smoke/` (`index.html`
  plus fetch scripts). Jezero and all 38 other NASA candidate Exploration Zones have imagery, terrain,
  details, camera presets and a guided tour.
- **What doesn't exist yet:** the PRD product features (ranking from `sites.json`, weight sliders,
  presets, veto greying, evidence panel). See Next steps.
- **Untracked:** `poc-qgis/` (Devang's Jezero DEM POC). The page reads from it, so it must be on
  `main` for the demo to work for others.

## How to run
```sh
cd "<repo root>"
python3 -m http.server 8766 --bind 127.0.0.1
# open http://127.0.0.1:8766/frontend/cesium-jezero-smoke/
```
The data in `frontend/cesium-jezero-smoke/data/` is gitignored. On a fresh clone, run the fetch
scripts in this order (all NASA/USGS sources, site windows only):

| Script | What it gets | Size |
|---|---|---|
| `fetch-ctx.sh`, `colourise-ctx.sh` | Jezero CTX 6 m image, grey and colour | 3.8 MB |
| `fetch-ctx-dtm.sh` | Jezero 20 m CTX elevation | 5 MB |
| `fetch-mola-global.sh` | Global MOLA relief, ~7.4 km | 5.5 MB |
| `fetch-names.sh` | IAU place names | 0.4 MB |
| `fetch-ez-sites.sh`, `colourise-ez-sites.sh` | 39 zones, 80 m grey and colour, `sites.json` | 109 MB |
| `fetch-ez-detail.sh` | 40 m colour per zone, 4 parts each | 179 MB |
| `fetch-ez-hires.sh` | 30 × 30 km at 5 m per zone (centre patch) | 186 MB |
| `fetch-ez-dem.sh` | 200 m HRSC+MOLA per zone, 20 m for Gale and Hadriacus | 75 MB |

Total about 564 MB. The scripts use the QGIS.app Python (GDAL, numpy, Pillow) if `python3` lacks them.
`frontend/cesium-jezero-smoke/README.md` documents every layer and script in detail.

## Rules and constraints (from the user and AGENTS.md)
- **NASA data only.** No Cesium ion, no third-party map services. NASA Mars Trek (JPL) streaming
  is accepted. The Esri-hosted global CTX layer is allowed only as an optional, clearly labelled
  layer that is off by default.
- **Download only what our sites need.** Never bulk or global downloads; the disk is tight (about
  25 GB free on 2026-10-18). Prefer windowed / range reads; state the size before downloading.
- **Ownership:** this person owns `frontend/` only. Don't edit other owners' folders.
- **Git:** branch `<area>/<task>`; never push to `main`; agents open PRs, humans merge. Commits end
  with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. No large data in git.
- **Data contract:** the engine emits `sites.json` (see `AGENTS.md`); the frontend will consume it.
  Don't change the schema without a Decision log entry.
- **Honesty in the UI:** label source vs derived data (SOURCE / DERIVED badges); don't fabricate values.

## Decisions taken (need human approval before going into the AGENTS.md Decision log)
1. Renderer: **CesiumJS 1.146** from jsDelivr, `Ellipsoid.MARS`, `baseLayer: false`, no ion.
2. Data tier "Option A": coarse global layer plus detailed sites; **100 km exploration radius**
   per site (NASA's human exploration distance).
3. Sites: Jezero plus the **38 other NASA candidate human Exploration Zones** (2015 workshop), from
   USGS CTX EZ mosaics.
4. Default look: Viking colour globe; CTX imagery coloured with Viking ("Colourise CTX with Viking",
   on by default) to avoid grey/colour seams.

## Architecture (frontend/cesium-jezero-smoke/index.html, one file, ~2,300 lines)
**Terrain:** `CustomHeightmapTerrainProvider`, 65 × 65 tiles built in the browser by `height()`.
The finest source wins, each feathered into the next:
1. Jezero 20 m CTX DTM;
2. Jezero 463 m MOLA crop (`poc-qgis`);
3. selected zone: 20 m HiRISE DTM (Gale, Hadriacus) and 200 m HRSC+MOLA, mipmapped by tile spacing;
4. on-demand 463 m MOLA cells (range reads from USGS S3, max 64 in memory; skipped inside a zone
   with 200 m data);
5. global MOLA ~7.4 km.

The exaggeration slider is a GPU multiply (`scene.verticalExaggeration`); tiles aren't rebuilt.

**Imagery, bottom to top:**
1. Viking colour (Trek, streamed);
2. THEMIS (optional);
3. zone images, selected zone only: 40 m colour quads, then the 5 m centre patch (edges feathered
   2 km), then the **5 m stream** (`ZoneStreamProvider`);
4. global CTX (Esri, optional);
5. Jezero 6 m patch.

**5 m stream:**
- A module worker reads the zone's USGS CTX GeoTIFF (+ `.ovr` overviews) tile by tile with merged
  parallel range requests. geotiff.js is used only for the file structure and decoders; its own
  reader took about 30 s per tile.
- Colour = colour40 × ctx ÷ ctx40, so it matches the 40 m layer exactly at 40 m scale.
- Tiles are declared 256 px but drawn at 512–1024 px, levels 10–12 (10–5 m/px).

**Overlays and UI:**
- Overlays: IAU names with declutter, lat/lon grid, dashed zone footprints, 100 km rings, white box
  for the 5 m patch.
- Elevation colour: planet-wide `ElevationRamp` globe material over the imagery. Range is this view
  (auto-stretched), the selected site, or the whole planet. Has an opacity slider.
- Site UI: site selector, camera presets (overview, top-down, low, orbit, globe), a zone card
  computed from our data (area, elevation range, relief, slope, IAU features, distance to Jezero),
  terrain inspector, guided tour per site (6 steps for zones).

**Debug handle:** `window.smoke` = `{ viewer, ezSites, updateEzImagery, tour, ... }`.

## Gotchas learned (read before debugging)
- **Hidden / background Chrome tabs throttle timers** to about once a minute and pause rendering.
  In automated tests, render with a MessageChannel yield loop and `viewer.render()`, never
  `setTimeout` waits. Keep each JS call under 45 s.
- **ImageBitmaps from workers must be pre-flipped:** `createImageBitmap(imageData, { imageOrientation: 'flipY' })`.
  WebGL ignores UNPACK_FLIP_Y for bitmaps, and unflipped tiles show as mirrored "slabs".
- **Cesium picks the imagery level from the terrain's geometric error.** With 65-post heightmaps
  that's coarse (about 40 m/px at a 2 km view). Draw oversized tiles to get real detail.
- **Worker source lives in template strings:** no backticks or `${` inside them (it breaks the page).
- **Temporal dead zone:** `bind(id, fn)` runs `fn` immediately, so it must not reference
  `let`/`const` declared later. Wrap or move it.
- **Pages fetch `sites.json` with `cache: 'no-cache'`;** the fetch scripts rewrite it.
- **zsh doesn't word-split `$var`.** Pipe ids through `xargs` for the fetch scripts.
- **USGS S3 is about 1–2 MB/s from here.** One stalled request can take minutes; scripts retry.

## Progress log
- **2026-10-04:** Cloned the repo, installed hooks, set git identity. QGIS headless 3D failed;
  chose Cesium. Jezero smoke test passed (DEM + hillshade drape, 100 km ring).
- **2026-10-05 to 10-17:**
  - Mission-planning UI (BAGIS-style layout).
  - Jezero CTX 6 m drape (colourised) and 20 m CTX DTM.
  - Whole-planet Viking imagery and MOLA relief; on-demand 463 m terrain.
  - Place names, grid, inspector, fly-to and orbit.
  - THEMIS layer and optional Esri CTX; label declutter; polar cleanup.
  - All 39 Exploration Zones as sites; camera presets for every site.
- **2026-10-18:**
  - Zone cards, preload, 100 km rings and guided tour for every site.
  - 40 m and 5 m zone imagery; planet-wide elevation colour gradient.
  - 200 m HRSC+MOLA terrain for all zones; 20 m DTMs for Gale and Hadriacus.
  - Whole-zone 5 m streaming. Fixed the mirrored-tile bug (which also affected the Esri layer).
  - Latest commit `29f42ff`.

- **2026-11-07 (Codex takeover, F-1-BOOT-MODULES):** Verified boot fix `1641b4d`; extracted CSS and application entry point, added config, engine staging links, worker files, antimeridian handling, lazy Esri layers, camera-driven imagery updates, and smoke/unit harness. Reused partial module files from the prior quota-limited worker. Verification and known test limitations are recorded in `orchestration/out/build-F-1-BOOT-MODULES.md`; latest task commits are recorded there.

## Known issues
- At 3× exaggeration, steep chaos terrain can still show slight steps where terrain tiles of
  different detail meet. It looks cleanest at 1×.
- The 5 m stream needs internet (about 2 s per fresh tile; opening a zone's file takes about 6 s).
- Only Jezero, Gale and Hadriacus have about 20 m terrain; the other 36 zones are 200 m.
- The 5 m centre patches (186 MB) are now mostly redundant with the stream. They're kept as an
  offline fallback; deleting them would save space.
- CesiumJS comes from a CDN; bundle it via npm before demo day.
- Mars Trek, USGS S3 and jsDelivr must be reachable on demo day. Test the venue network, or cache.

## Next steps
1. **PRD features (the actual product), consuming the engine's `sites.json`:**
   - clickable markers;
   - top-3 highlighting and vetoed sites greyed out with `veto_reason`;
   - 5 layer toggles (terrain, climate, science, solar, protection);
   - weight sliders with live re-ranking, and three presets;
   - ranked list and evidence panel;
   - hero 3D view and a 60-second tour.

   Agree a sample `sites.json` with Devang first (`assets/` for a tiny sample).
2. Get human approval for the decisions above, then add them to the `AGENTS.md` Decision log.
3. Devang: put `poc-qgis/` on `main` (or move the Jezero crop into the frontend data scripts).
4. Bundle CesiumJS via npm; decide hosting for the data (about 564 MB, not in git).
5. Optional: find more 20 m DTMs (USGS / PDS) for other zones; remove the 5 m centre patches if
   the stream proves reliable.
6. Before demo day: test on the presentation laptop and network; open the PR to `main`.

- **2026-11-07 (F-1-FINISH):** Removed the unused duplicate layer/site module copies; their live runtime logic remains in frontend/cesium-jezero-smoke/js/main.js with pointer comments because extraction crosses camera/tour callbacks. README now maps every js/ and workers/ file as live or F-stage stub. Verification: no-data and engine-staged Playwright runs each had 0 console errors and 0 failed requests; 4 coordinate cases passed; final camera shots are in orchestration/out/fe-shots/F-1-BOOT-MODULES/after-finish-*.png.
