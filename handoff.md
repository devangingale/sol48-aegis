# Handoff — 2026-10-04

Session: Samruddhi (`sam-k26`) with Claude Code. Area: `frontend/` (Map + 3D).
`main` is unchanged at `e6a66b5`. The smoke test is committed on the local branch
`frontend/cesium-jezero-smoke`, pushed, along with this file. It is a smoke test / POC branch,
kept off `main` on purpose; PR #4 was opened and then closed unmerged. `poc-qgis/` is untracked.

## Local setup done
- Cloned `devangingale/sol48-aegis` into this folder.
- Ran `sh scripts/install-hooks.sh`; the pre-push hook blocks `git push` to `main`.
  It does not cover pushes made through the GitHub MCP tools or the web UI.
- Repo-local git identity: `sam-k26` / `220354170+sam-k26@users.noreply.github.com`.
- `poc-qgis/` (Devang's Jezero DEM + hillshade POC) is present but **untracked**. Devang should
  push it or agree where it lives; it is not in the ownership table in `AGENTS.md`.

## Decisions (need human approval before they go in the AGENTS.md Decision log)
1. **Renderer: CesiumJS.** A full Mars globe with 3D for selected sites and a high-level 2D view
   elsewhere. CesiumJS 1.133+ is needed for `Ellipsoid.MARS`; the smoke test used 1.146.0.
2. **NASA data only, no third-party map services.** Cesium ion (including "Cesium Mars") is
   **not** used: the rules require data from NASA itself, and precompiled third-party tiles
   could cause problems. All terrain and imagery must come from NASA sources (e.g. PDS).
3. **Data tier: "Option A — demo minimum".** Coarse global layer plus detailed 3D per site.
4. **Each detailed site covers a 100 km radius** (NASA's exploration-zone distance for human
   exploration), tiled as a 200 × 200 km box.

## Storage estimates (from resolution × Mars area, not measured)
| Part | Served | Working disk |
|---|---|---|
| Global MOLA 463 m terrain | ~1–2 GB | ~3 GB |
| Global Viking colour 232 m imagery | ~2 GB | ~17 GB |
| Per site: CTX DTM 20 m + CTX ortho 6 m, 200 × 200 km | ~0.4 GB | ~2 GB |
| **5 sites total** | **~5–7 GB** | **~30 GB** |

- Large data must not go in git (`AGENTS.md`); tiles need object storage + CDN (e.g. Cloudflare R2).
- CTX DTMs are per stereo pair (~30 × 100 km), so a 200 km box may have gaps; fall back to HRSC or MOLA.

## Tools evaluated
- **QGIS 3.44 headless 3D render: failed.** Its Python API has no offscreen 3D capture, and
  `Qgs3DMapCanvas` cannot be given settings from Python. Not pursued further.
- **GMT / GRASS / PyVista / rayshader / Blender:** can render static snapshots, but not in the
  browser, so they don't fit the demo.
- **Leaflet:** 2D only, no terrain. Rejected.
- **MapLibre terrain:** possible, but needs terrain-RGB tiles and assumes Earth's radius.
- **CesiumJS:** chosen (see Decisions).

## Smoke test: Jezero on a Cesium Mars globe — PASSED
A standalone page (`index.html`, 188 lines) that:
- loads `poc-qgis/jezero_dem_poc.tif` and `jezero_hillshade_poc.tif` in the browser with geotiff.js 3.0.5;
- feeds the DEM to a `CustomHeightmapTerrainProvider` on `Ellipsoid.MARS`;
- drapes a rainbow elevation ramp × hillshade as a `SingleTileImageryProvider`;
- draws the 100 km exploration-zone ring and the DEM coverage box, clamped to terrain;
- has Globe / Jezero buttons, a vertical-exaggeration slider and the 2D/3D toggle;
- uses `baseLayer: false` and `geocoder: false`, so no Cesium ion requests are made.

Verified in Chrome: 3D crater relief, overhead ring + box, full globe, 2D mode, no console errors.
Network: 2 requests to the local server (the GeoTIFFs), 33 to `cdn.jsdelivr.net` (library code), 0 to Cesium ion.

**Where it is:** `frontend/cesium-jezero-smoke/` on branch `frontend/cesium-jezero-smoke`
(commit `6fbbd48`), pushed; no open PR. It reads `../../poc-qgis/`, so serve the repo root:
`python3 -m http.server 8765 --bind 127.0.0.1`, then open
`http://127.0.0.1:8765/frontend/cesium-jezero-smoke/`. Re-verified in Chrome from this location.

## Findings to act on
1. **POC DEM covers ~11% of the exploration zone.** Its 1° box is ~59 km wide; the zone is
   200 km across. Site data from Devang must cover the full 200 × 200 km box.
2. **Background tabs don't render.** Chrome pauses WebGL rendering in hidden tabs, which left
   the automated tab black. This likely explains the mockup's "half-painted" map too. Test in a visible tab.
3. **Heights are approximate.** MOLA heights are relative to the areoid but drawn on the ellipsoid. Relief is correct.
4. **Library loaded from a CDN.** Bundle CesiumJS via npm before demo day so the page has no CDN dependency.
5. **Edge streaks fixed.** Cesium smears a single-tile drape's edge pixels; a 1 px transparent border fixes it.

## Next steps
1. Approve the decisions above, then add them to the `AGENTS.md` Decision log.
2. Devang: push or relocate `poc-qgis/`; deliver site data covering 200 × 200 km per site.
3. Pick the final list of sites (Jezero is one).
4. Keep iterating on `frontend/cesium-jezero-smoke`; open a new PR to `main` only when the demo
   is ready. This is a deliberate exception to the ~4 hour branch rule. Later: bundle CesiumJS via npm.
   The page needs `poc-qgis/` on `main` to work for others.
5. Find NASA-sourced global layers (MOLA global DEM, Viking colour mosaic) and a Mars-aware tiler.
6. Fill in section 2 of `prds/rough-scope.md` (draft exists from this session; not committed).
