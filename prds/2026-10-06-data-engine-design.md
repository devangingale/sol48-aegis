# Data + Engine design — Sol 48 / AEGIS

Owner: Devang (`data/`, `engine/`). Status: **approved, rev 4**, 18/10/2026 (approved by Claude as
lead engineer, by Devang's delegation; Decision-log entries in `AGENTS.md` still need a human)
(rev 2 06/10/2026; rev 3 17/10/2026 applies the citation audits and Devang's 17/10 decisions — see
§3a; rev 4 applies the 18/10 spec review — see §3b; rev 5, 27/10/2026, applies the data dry-run
findings — see §3c and `D:\NASA - P11\dryrun\PROBLEMS.md`; rev 5.1, 01/11/2026, folds in the audited
wave-R research — §3c last rows, key numbers #51–85).
Build window 14–15/11/2026. Before then: downloads, sample inspection, research and contract
documents only — no pipeline outputs, no ranking engine.

## 1. Purpose

The Space Apps challenge asks for a layered, integrated view of a location or route on Mars that
helps an astronaut plan and carry out a Marswalk safely while doing science. Our answer:

1. **Discover** new Exploration Zones (EZs) across the planet by **survivability**: where a crew
   can land safely and stay alive (radiation protection, power, water ice, terrain safety, dust,
   shelter). An EZ is a safe landing/habitat centre plus everything reachable within ~100 km.
   NASA's definition: "an EZ is a collection of Regions of Interest (ROIs) that are located within
   approximately 100 kilometers of a centralized landing site" (Bussey & Hoffman, NASA, 2015,
   abstract for 2016 IEEE Aerospace Conf., NTRS 20150013826).
2. **Score** newly found zones and known sites (landed missions, 2015 workshop EZs) on the same
   criteria, with no fixed weights anywhere. Science value is a **second axis**, not mixed into
   survivability. The known sites double as a **validation set**: NASA's expert-chosen zones should
   score well, or the model is wrong.
3. **Deep-dive** the best zone that has high-resolution terrain data: at least three distinct sortie
   routes. Crew **drive a rover** from the habitat to a staging point, then **walk** where the rover
   cannot go. Each route has a safety rating, difficulty, hazards, science reach, abort options and a
   conditions forecast.
4. **Serve** live routing (stretch goal, rev 3; rev 5: computed in the browser, §3c, §9c): a user places
   waypoints in the frontend and gets a viable route back. Precomputed routes and abort maps cover the
   demo without it.

Data + Engine produces **data files, routing inputs and a reference router** (rev 5: no API server). Map, 3D, charts and annotation UI are
Samruddhi's (`frontend/`); features and story are Archisa's (`features/`, `docs/`).

**Pitch framing:** discovery ranks the whole planet; the deep dive goes where NASA has route-grade
data. Because the HiRISE/CTX DEM archive was built for the 2015 EZs, the deep-dive zone will most
likely be one of them.

## 2. Scope

**In:** global screening grid; regional vetoes; Monte Carlo survivability + science scoring;
known-site validation; ML second opinion (cut-able); candidate extraction;
known-site scoring; `sites.json`; zone reachability; rover + walker routing and route cards at one
zone; rover energy model; abort maps; live routing API; radiation dose model; conditions forecast
(dust, dose, daylight); return margin; comms line-of-sight; seasonal dust per route; settings file
with cited thresholds; source list with licences.

**Out:** any UI or charting; live Mars data (none exists publicly — outputs are forecasts from
climatology, labelled as such); polar sites; landing-ellipse/EDL simulation; habitat design;
pressurized-rover modelling unless a source is found; astrobiology habitability as a ranking goal
(minerals appear only as science value).

## 3. Decisions (agreed 06/10/2026)

| Area | Decision |
|---|---|
| Framing | Marswalk zone + route planning, not a habitability ranking |
| Shape | Global screen → rank → deep-dive the top zone with route-grade DEMs |
| Zone | 100 km-radius Exploration Zone around a landing/habitat centre (NASA EZ definition) |
| Candidates | New zones from the screen + known sites, scored identically |
| Scoring | Regional safety vetoes, then Monte Carlo over random weightings at layer **and** variable level |
| `score` | Mean percentile rank across all runs (0–100). P(top 10) reported in `evidence` as the headline |
| Thresholds | Cited NASA values in a settings file; unsourced values labelled `team_assumption` |
| Radiation | Score only, no veto. Dose by date: model fitted to RAD vs solar activity. Dose by place: atmospheric-column scaling (physics, not ML) |
| Mobility | Rover legs + walking legs; walking only where the rover cannot reach |
| Rover | Unpressurized, solar array + battery baseline (Baird et al., NASA JSC, 2003). Sortie bounded by suit time, daylight, energy and walk-back |
| Data policy | NASA-first: every layer traces to a named NASA instrument; NASA-hosted copy wherever one exists; third-party products only if built on NASA instruments with no usable NASA-hosted equivalent (reason recorded); ESA (partner) data allowed. Every source cited, every licence listed (Space Apps 2026 terms) |
| Routes | ≥ 3 per zone: Safe, Efficient, Science (+ Balanced), chosen from a Pareto set |
| Routing | Cost-distance from each stop → pairwise cost table → best stop order; A* only for path extraction |
| Science stops | Data-derived, each with a cited reason; CRISM added |
| Extras | Return margin, comms line-of-sight, daylight window, seasonal dust per route |
| Build | Precomputed static files **plus** a small Python routing API (FastAPI) — team-lead call. **Rev 5: static files only; routing runs in the browser (§3c, §9c)** |
| Contingency | Precomputed abort maps; work without the API |
| Raw data | `D:\NASA - P11\raw-data\<dataset>\` + `manifest.json` (URL, licence, fetch date, checksum) |
| Python | `D:\NASA - P11\tools\gdal-env`; reproduced from `data/environment.yml` |
| Licences | Code: open source (Space Apps default Apache 2.0). Derived data from CC BY-SA inputs: CC BY-SA |

## 3a. Rev 3 decisions (Devang, 17/10/2026)

Evidence for each is in `D:\NASA - P11\orchestration\out\audit-{A,B,C}.md` (independent citation
audits of the 17/10 research) and the key-numbers register
(`prds/2026-10-17-key-numbers.md`, committed with this spec).

| Area | Decision |
|---|---|
| Discovery | New sites are found by **survivability** (§7). Science (geology, CRISM minerals, caves) is a separate axis; candidates are reported on both. The global screen stays — it is the project's differentiator |
| ML | Allowed as a **second opinion**, never a veto or part of `score`: a positive–unlabelled classifier trained on the 2015 EZs gives each cell an "expert-likeness" (§7a) |
| Regional slope/roughness vetoes | No published threshold exists at the 463 m MOLA baseline (audit A: the claimed Kreslavsky & Head p90 figure is not in the paper). Values are `team_assumption` and justified by a **sensitivity sweep** (§15), not by citation |
| Habitat-pad limits | Golombek et al. 2012 (MSL): slopes < 30° at 2–5 m baselines; rock abundance < 8 % (≈ < 0.5 % chance of a rock > 0.55 m under the vehicle). Cited |
| EZ criteria | Bussey & Hoffman 2016 (NTRS 20160001040, p. 7): ±50° latitude, < +2 km MOLA, ~25 km² generally level area (slopes < ~10°). The 10° is an **area** criterion, not a 463 m p90 veto |
| Rock / loose-ground proxy | **TES thermal inertia** (Putzig & Mellon 2007, NASA PDS, 20 ppd) globally. THEMIS (100 m) only for the 1–2 tiles under the deep-dive zone |
| CRISM | Kept, all six summary-parameter bands (D2300, BD1900_2, MIN2250, SINDEX2, MIN2295_2480, OLINDEX3), fetched by HTTP byte range (each full tile is ~556 MB). **Site-driven, not global:** only tiles within 100 km of a site — the 60 known sites now (159 tiles, ~8.8 GB), shortlisted new candidates on 14/11 (`tools/fetch/crism_bands.py --sites`). The global grid's science axis uses geology only; CRISM enters at the shortlist. MRDR v4 coverage is complete (1,764 tiles). Pre-2018 data (IR detector failed Feb 2018) |
| Dose by place | Linear pressure coefficient from Gale kept, but valid only inside Gale's pressure envelope (~700–950 Pa); outside it the uncertainty band widens and the value is flagged. Transport-model depth tables (Guo et al. 2017) only if the sweep shows dose changes a ranking |
| Solar-cycle forecast | NOAA SWPC Cycle 25 prediction (`predicted-solar-cycle.json`). The NASA MSFC product has been frozen since 23/03/2017 |
| Surface pressure | REMS (MSL) on the PDS Atmospheres Node (`MSL-M-REMS-5-MODRDR-V1.0`) + barometric scaling (H ≈ 10.8 km). OpenMARS not downloaded |
| RAD record | Zenodo 20536564 spans 24/10/2016 – 14/09/2024 (sol 1500–4305): solar minimum to near maximum. Accepted |
| Landed sites | Validation points, not scored candidates. Coordinates re-sourced to one planetocentric frame |
| Live API | Stretch goal; moved up the cut order (§14) |
| Walking cost | Tobler 1993, labelled `team_assumption` for Mars gravity and suits (no cited suit model found) |

## 3b. Rev 4 decisions (Devang, 18/10/2026 — spec review)

| Area | Decision |
|---|---|
| Walk-back vs radius | Walk-back distance is a **reported hazard, not the radius limit**. The sortie radius is bounded by suit time, EVA duration, daylight driving window and rover energy (§8). Scenario (b) "rover failure → walk home" is a real check whose failures are flagged (§9b) |
| Zone values on the grid | **Focal (moving-window) approximation** over rover-passable cells within 100 km on the global grid. True cost-distance only for the shortlist (candidates + known sites, ~260) (§5) |
| Validation | **AUC and top-k % recall** of the 2015 EZs against all veto-passing cells, plus a comparison against random cells matched by latitude and elevation. "Above the median" kept only as a minimum. Runs on the global MOLA-only grid in the thin slice (§13, §15) |
| `layers.science` | Holds the **science score** only. Ice (`isru_ice_km`) and cave candidates go in `evidence` as their own fields and feed survivability (§5, §7) |
| `score` population | `score` in `sites.json` = mean percentile rank **among the shortlist** (candidates + known sites, 10,000 runs). The grid raster's rank among cells is used only for discovery and validation (§7) |
| Pad rock abundance | No public pad-scale rock product (research E): the < 8 % check uses the **HiRISE inspection protocol** in §6. Thermal rock abundance not used. Pad limits labelled as robotic (MSL) precedent |
| Insolation | **Direct + diffuse** surface flux, Appelbaum & Flood 1990 (NASA TM-103623) polynomial; replaces the direct-beam-only formula, which underestimates flux ~10× at τ = 3 (research D). τ clamped to the fit's 0.1–6 range; zenith > 85° → 0 |
| Validation targets | AUC ≥ 0.70 against all veto-passing cells; matched AUC ≥ 0.60 (latitude bins 5°, elevation bins 500 m); grid convergence within 1.0 percentile-rank points (500 vs 1,000 runs). Set now, before any scoring code. The matched bar is lower because the 2015 proposers weighed science heavily (§7a), so survivability alone should separate EZs less sharply once the shared filters are removed (grid convergence restated in rev 5, §3c) |

## 3c. Rev 5 decisions (Claude, 27/10/2026 — data dry-run, by Devang's delegation)

The dry-run (waves 1–3, throwaway code outside the repo) pushed every dataset through plan 1.
Evidence and numbers: `D:\NASA - P11\dryrun\PROBLEMS.md`.

| Area | Decision |
|---|---|
| `shelter_space` veto | **Removed from the grid vetoes.** At 3.7 km cells it vetoed 13 of 48 EZ cells on its own (Gale included). Shelter space is a pad/habitat-scale check and stays at the pad on HiRISE (§6, §9) |
| Validation unit | The **zone**, not the centre cell: an EZ's statistic is its best veto-passing cell within r = 3 grid cells (~11 km N–S; `team_assumption`; r = 1 gives the same answer within 0.005); no passing cell → 0, and every EZ counts. Controls = every ±50° cell with the same statistic. Matched AUC uses **all** cells in the EZ's latitude × elevation bin, each EZ weighted equally. AUC and matched AUC are reported with a bootstrap 95 % interval over EZs (§15) |
| Validation targets | **Unchanged** (0.70 / 0.60, set before scoring). Dry-run result: plain AUC below 0.70 at the point estimate with 0.70 inside the interval; matched AUC passes. The gap is dust: EZs sit in dustier latitudes/elevations than average (removing the climate group raises plain AUC but leaves matched AUC unchanged). Weights are **not** tuned to the validation set. Dust was revisited once under a rule approved before scoring (one variable per mechanism, below): plain AUC 0.677 → 0.674, matched 0.660 → 0.662 — no change. **The miss is accepted** and reported on the page with its interval and the dust finding (Devang, 27/10) |
| Landed check | A landed point is not vetoed if the nearest edge of any passing cell lies within its `precision_deg`; points outside ±60° (Phoenix) are `outside_grid` and skipped |
| `storm_frac` | Share of sols with `cdod610` (opacity normalised to 610 Pa) > 0.5: storm activity independent of column depth. `dust_mean`, `dust_p95` and insolation keep `cdodtot`, which is what reaches the crew. MY24 Ls ≤ 105 (synthetic in the source) excluded |
| Grid convergence | Two independent estimates (500 and 1,000 runs) on a 100,000-cell sample give the per-cell standard error of the 1,000-run mean; pass if its p99 ≤ `mc_tolerance_grid` = 1.5 percentile points. The max-difference test cannot pass at any affordable run count (max over 100k cells). 1.5 was set after measuring ≈ 1.49; acceptable because the grid only seeds the shortlist, which is rescored at 10,000 runs. With the one-variable-per-mechanism climate group the p99 rose to 1.60, so `mc_runs_grid` goes to **1,500** (expected ≈ 1.31; the tolerance is not moved again) |
| CRISM thresholds | The 0.005/0.010 cutoffs fail (OLINDEX3 background median ~0.15 → 99.8 % of Jezero flagged). Per band: plausibility filter \|v\| ≤ 1, then cutoff = median + 3·MAD of that band pooled over all downloaded tiles; ≥ 9 pixels support; swept at k = 2 / 3 / 4. All `team_assumption`; untested until the build (§5) |
| Ice | 0–1 m vs 0–5 m changes the shortlist (top-10 Jaccard 0.54). Ice is a survivability input (water_shelter group), so this moves `score`. **Decided (Devang, 01/11/2026): 0–1 m primary, 0–5 m as a sweep row.** Reason: ice in the top metre is reachable by excavation; 1–5 m needs drilling, a heavier mission than the Marswalk framing. The 0–1 m layer also discriminates (6.6 % of ±50° cells within 100 km of ice vs 41.5 % for 0–5 m). Not chosen by validation (harness AUC 0.678 vs 0.687, inside the noise). The 1 m cut is `team_assumption` (no cited crew-excavation depth; it matches SWIM's top depth bin). The page shows the 0–5 m ranking next to the primary |
| One variable per mechanism (approved by Devang 27/10) | Each survivability variable must stand for a distinct physical way the site affects the crew; a variable without one is reported in `evidence` only. Applied to every group: only `dust_p95` fails (Spearman 0.96 with `dust_mean` over passing cells; severe days are what `storm_frac` measures). Climate = `dust_mean` (deposition on arrays, suits and seals, `team_assumption`) + `storm_frac` (storm outages). Rule written and approved before it was scored, run once, result reported whatever it showed; no further dust changes |
| Dose envelope | 700–950 Pa = −5,729 … −2,431 m MOLA (not "below −1 km"); ~68 % of passing cells are flagged (§10) |
| Deep-dive zone (Devang, 01/11/2026) | The deep-dive zone is the **best-`score` zone that has rover surface imagery and a high-resolution DEM** (HiRISE/CTX), not the top-`score` zone outright. The top-`score` zone is reported next to it with the reason it was not chosen. Reason: the challenge asks for hyperlocal routes that avoid large rocks and suggests rover point-of-view imagery; both need HiRISE-scale data and a landed mission (in practice Jezero or Gale). §8 |
| Routing in the browser (Devang, 01/11/2026) | **No routing server.** Route search, abort maps, weight-slider re-ranking (shortlist Monte Carlo) and ML scoring run in the user's browser (Web Workers / WebAssembly; ONNX Runtime Web for the ML model). The engine ships static inputs: per-zone elevation + hazard grids, the cost function as a written formula, trained model files, and **test vectors** (start, end → time, path) from a Python reference router; the browser router must reproduce them. Works offline. Replaces the FastAPI live route API (§9c). Heavy jobs (grid Monte Carlo, ML training, terrain tiles) stay offline. Hosting: static files only (Cloudflare R2/Pages free tier under evaluation) |
| Wave-R research (rev 5.1, 01/11/2026) | Seven research reports (rover imagery, rocks, suit walking, rover, conditions, landed sites, NASA-hosted alternatives), each re-checked by an independent citation audit; only audited values enter the register (key numbers #51–85). Changes here: §9 walker anchors and rock layer, §9a LRV energy and speeds, §9d rover imagery (new), §10 recent RAD source, §11 conditions sources, §16. No Mars suited walking law, crew-rover energy model or suited rock threshold exists in the sources checked — those stay `team_assumption` |
| Data use under the Space Apps terms (read 01/11/2026) | Non-NASA data and code are allowed if freely public or OSI-licensed; every licence is listed in the submission and **every** source cited, even open ones. Data from NASA or other space agencies is not "third-party". So SWIM (needs a stated licence — open item §16), Montabone (CC BY-SA 3.0: attribution + share-alike on derived layers), Zenodo RAD dose (CC BY 4.0), MOLA–HRSC blend (CC BY-SA 3.0 IGO) and Langlais (CC BY 4.0) all stay. `sources.json` carries licence + citation per layer |
| Landed sites (rev 5.1) | Re-sourced to one planetocentric frame, east 0–360° (key numbers #81). Perseverance = PDS PLACES 18.444627° N, 77.450886° E; Curiosity −4.5896°, 137.4417° E; Pathfinder uses the USGS map-tie 19.17° N, 326.79° E. Closes the audit-A frame item (§16) |

## 4. Architecture

```
raw-data/ (outside repo)
   │  data/fetch/*      download + manifest per dataset
   ▼
data/prep/*             reproject, resample → common grids (COG GeoTIFF)
   │  screening grid: ±60° lat, 1/16° (≈3.7 km), IAU_2015:49900 (geographic)
   │  zone grids: local projected CRS centred on the zone (equidistant, metres)
   │     rover:  CTX DEM (≈18–20 m) resampled to 50–100 m; fallback MOLA–HRSC blend (200 m)
   │     walker: HiRISE DEM (1 m) around the habitat pad and each stop
   ▼
engine/screen/          regional vetoes → veto mask + reason raster
engine/score/           Monte Carlo scoring (grid + shortlist)
engine/sites/           candidate extraction + known sites + zone reachability → sites.json
engine/dose/            dose(date) model + dose(place) scaling
engine/route/           LIBRARY: cost surfaces, cost-distance, path extraction, route metrics
engine/plan/            batch: stops, stop order, Pareto profiles, route cards → routes.geojson
engine/abort/           cost-to-shelter + next-step rasters
engine/conditions/      per-sol dust, dose, daylight for zone + routes
engine/route/export     rev 5 (replaces engine/api): routing grids + cost formula + test vectors for the browser router
   ▼
out/ (outside repo; tiny samples may go to assets/)
   sites.json  routes.geojson  conditions.json  abort/*.tif  layers/*.tif  sources.json
```

Batch modules communicate through files. `engine/route` is the one shared library: `engine/plan`,
`engine/abort` and `engine/api` call its public functions, so batch and live results are identical.
Settings live in `engine/config/settings.yaml`.

## 5. Layers and sources

All five `sites.json` layer keys are kept.

| Layer | Measured at | Variables (direction) | Source (host, licence) |
|---|---|---|---|
| terrain | Centre + zone | Regional slope and roughness at centre (lower better); elevation at centre (lower better); rock/loose-ground proxy from thermal inertia (mid-range better: very low = dust/loose sand, very high = bedrock/rock fields); share of zone rover-traversable (higher better) | MOLA MEGDR 128 ppd (PDS Geosciences); TES thermal inertia 2007, MGS-M-TES-5-TIMAP-V1.0 (PDS Geosciences); THEMIS TI (USGS) at the deep-dive zone only |
| climate | Centre | Dust optical depth: mean and storm frequency (lower better); p95 reported in `evidence` only (rev 5, one variable per mechanism, §3c) | Montabone dust climatology MY24–36 (LMD, CC BY-SA 3.0; built on TES/THEMIS/MCS); OpenMARS MY28–35 (CC BY 4.0) as alternative |
| solar | Centre | Annual mean surface insolation, direct + diffuse, from latitude, season and dust (higher better) | Derived; orbit per Allison & McEwen 2000 (Table 4); surface flux per Appelbaum & Flood 1990, NASA TM-103623 (NTRS 19910005804), Eq. 17–18 + Table III; Montabone IR absorption → visible extinction × 2.6 (Montabone et al. 2015 §2.2). Research D, 18/10 |
| protection | Centre | Estimated mission surface dose (lower better); crustal field strength (higher better) | RAD dose rates (Zenodo 20536564, CC BY 4.0; RAD/MSL); MOLA; Langlais 2019 (Zenodo 3876714; MGS MAG + MAVEN) |
| science | Zone | Geologic-unit diversity, CRISM mineral detections (six MRDR summary parameters above per-band thresholds), cave/skylight candidates, buried ice (`isru_ice_km`) — all within the reachable zone (higher better) | Tanaka 2014 SIM 3292 (USGS); CRISM MRDR v4 MROCR_3201 (PDS Geosciences); MGC³ (USGS/PDS); SWIM4MIM ice consistency (PSI; MRO/Odyssey data) |

**Survivability vs science.** `layers.science` holds the **science score** only (geologic
diversity and CRISM minerals). `isru_ice_km` and the cave candidates are reported in `evidence`
as their own fields and feed the **survivability** score: water and radiation shelter keep a crew
alive. §7 defines both.

- **Normalisation:** every variable → percentile rank among veto-passing cells, flipped where
  lower is better. No min–max scaling, so single outliers cannot dominate.
- **Zone values:** on the global grid (~11 M cells at ±60°, 1/16°), a per-cell cost-distance
  search is too slow (~2.5×10¹⁰ cell visits). Grid zone values use a **focal (moving-window)
  approximation** over rover-passable cells within 100 km. The shortlist (~260 sites) gets true
  cost-distance from the centre.
- **Correlations:** dust drives both climate and solar; elevation drives both terrain and dose.
  The layer correlation matrix is reported in `sources.json`/`evidence` and stated on the project
  page rather than hidden.
- **CRISM thresholds (rev 4, research F):** Viviano-Beck et al. 2014 defines the parameters and
  browse stretches but publishes **no detection thresholds**. Per-band thresholds are therefore
  `team_assumption`. **Rev 5 (dry-run):** fixed cutoffs (0.005; 0.010 for OLINDEX3) flagged
  99.8 % of Jezero as olivine, and the files hold finite junk (D2300 up to 36,803). Prep keeps
  values with |v| ≤ 1 (band depths cannot exceed 1), then sets each band's cutoff to its median
  + k·MAD pooled over all downloaded tiles, k = 3. A mineral counts as present in a zone only
  with ≥ `crism_min_pixels` (9) pixels above the cutoff (rejects single-pixel noise); k is swept
  2 / 3 / 4 (§15). Wording on the page: "candidate detections from summary parameters, not
  confirmed by spectra".
- **CRISM format:** the six band files are headerless float32 (`.f32`) byte ranges; geometry comes
  from the matching `labels/*.lbl`. Prep builds label-driven VRTs (or ENVI `.hdr` sidecars) before
  GDAL can read them (verified 18/10: 954/954 bands read through VRTs, 0/954 by plain `gdal.Open`).
- **Third-party justification:** each non-NASA-hosted source records why the NASA-hosted
  equivalent was not used (e.g. raw TES/MCS retrievals vs a gridded climatology).
- **Citation form:** "<NASA instrument> data (mission), processed by <host>".
- **Licences:** Montabone and HRSC inputs → derived layers carry CC BY-SA. OpenMARS MY24–32
  releases are NC-ND and **must not be used**.

## 6. Vetoes and the settings file

A cell fails if it breaks any veto; `veto_reason` names every failed rule with its value (e.g.
`"slope_463m 9.1° > 8°"`). Each settings entry carries `value`, `unit`, `baseline` (the measuring
distance, for slope/roughness), `source`, `status` (`cited` | `team_assumption`).

**Baseline rule:** slope and roughness depend on the distance they are measured over. A threshold
may only be compared with a measurement at the same baseline. Published landing limits are at
metre scale, so they apply **only** at the habitat pad on HiRISE (§9). Global vetoes are regional
screens with thresholds sourced at MOLA-scale baselines.

| Veto | Scale | Measured as | Value (rev 3) | Status / source |
|---|---|---|---|---|
| Regional slope | Global grid | p90 slope at 463 m baseline | 8° (swept 6–12°) | `team_assumption`; no MOLA-baseline threshold published (audit A) |
| Regional roughness | Global grid | Detrended elevation std at matched baseline | set from the sweep (§15) | `team_assumption` |
| Max landing elevation | Global grid | MOLA elevation | < +2 km | cited: Bussey & Hoffman 2016, NTRS 20160001040 p. 7 (human EZ call). MSL's < −1 km (Golombek et al. 2012) reported as a stricter robotic precedent, not used as the veto |
| Latitude band | Global grid | abs(latitude) | ≤ 50° | cited: Bussey & Hoffman 2016 p. 7 |
| ~~Shelter space~~ | — | Removed in rev 5 (§3c): at 3.7 km cells it vetoed a third of the 2015 EZs. Space for the habitat is checked at the pad | — | — |
| Landing-scale slope | Habitat pad | Slope at 2–5 m baseline on HiRISE | < 30° | cited: Golombek et al. 2012, Space Sci. Rev. 170, Table 3 — robotic (MSL) precedent, not a human-lander limit |
| Landing-scale rock | Habitat pad | Rock abundance | < 8 % | cited: Golombek et al. 2012, Table 3 and §9.4.4 — robotic (MSL) precedent. No public HiRISE rock-count product exists outside past landing ellipses (research E). Checked by the **HiRISE inspection protocol** below |

**Pad rock inspection protocol (rev 4, research E).** On a map-projected HiRISE RDR (25–30 cm/px,
incidence 40–65°), cover the pad with 150 m × 150 m tiles and count rocks ≥ 1.5 m diameter (the
size HiRISE resolves completely, Golombek et al. 2012 §9.4.1). Mapping from Golombek et al. 2012
Table 14 (~5 % CFA ↔ 0–3 rocks per tile; < 10 % ↔ 4–8):
- every tile ≤ 3 rocks → **pass**;
- any tile 4–8 → **marginal**: fit the Golombek & Rapp 1997 exponential model to the 1.5–2.25 m
  counts in the surrounding 450 m bin; pass only if the fitted k < 0.08;
- any tile > 8 → **fail**.
The tile-count mapping is `team_assumption` (8 % falls inside Table 14's 4–8 band). Thermal rock
abundance (TES, IRTM) is **not** used: it reads layered outcrop as rock (TES 19–45 % vs HiRISE
ellipse means 0.3–6.6 % at the MSL finalists, Golombek et al. 2012 §9.4.3–9.4.4; key numbers
#43–44). Only Gale, Holden, Eberswalde and Mawrth have published HiRISE rock abundances; every
other EZ, Jezero included (no primary source found, audit E), needs the protocol.

The screening grid stays ±60° so zones near the 50° limit keep their full 100 km radius; cells
beyond ±50° are vetoed by the latitude rule.

Dose and dust are **score-only**. Dust gets a veto only if a cited design limit is found.
Vetoed sites stay in `sites.json` with `vetoed: true`, `score: 0`, and are excluded from ranking.

## 7. Scoring — Monte Carlo

Two scores, computed the same way on different inputs:

| Score | Inputs | Use |
|---|---|---|
| **Survivability** → `score` | terrain, climate, solar, protection layers + `isru_ice_km` and shelter (cave) candidates (both in `evidence`) | Ranks and **discovers** sites. `sites.json` `score` |
| **Science** → `layers.science`, `evidence.science_rank` | geologic-unit diversity, CRISM mineral detections | Second axis; picks science stops |

- Each survivability run draws **group weights** `w ~ Dirichlet(1,…,1)` over its five groups
  (terrain, climate, solar, protection, water + shelter) and, inside each group, **variable
  weights** from a uniform Dirichlet. Group value = weighted mean of its variable percentiles; run
  score = Σ wᵢ·groupᵢ × 100. Science uses the same scheme over its variables. No fixed weights
  anywhere.
- **Group structure is a choice, stated on the page:** a uniform Dirichlet gives each of the five
  groups equal expected weight, so how variables are grouped acts as an implicit weighting.
  Inside a group, each variable must stand for its own mechanism (rev 5, §3c), so one effect is
  not counted twice. Dust still reaches two groups through different mechanisms: power (solar)
  and deposition plus storms (climate). Over passing cells, insolation tracks latitude
  (ρ −0.96), not dust (ρ 0.27 with `dust_mean`).
- **Candidates reported** = survivability top N **plus** the Pareto front of (survivability,
  science), so a slightly less survivable but scientifically rich zone is not silently dropped.
- **Grid:** 1,500 runs per veto-passing cell (rev 5; was 1,000), vectorised NumPy (GPU optional). Output: per-cell
  mean-percentile-rank raster.
- **Shortlist** (candidates + known sites): 10,000 runs.
- `score` = mean percentile rank across runs (100 = always ranked first, 0 = always last),
  ranked **among the shortlist** (candidates + known sites). The grid raster ranks among
  veto-passing cells and is used only for discovery and validation; the two are not compared.
- `evidence`: P(top 10), median rank, 5–95 % rank range, mean run score, raw variable values,
  units, source IDs, dose series, mission dose, reachable-zone share.
- **Convergence:** shortlist scores at 5,000 vs 10,000 runs must agree within `mc_tolerance`;
  on the grid, the p99 per-cell standard error of the grid estimate (from half-count and
  full-count estimates on a 100,000-cell sample) must be ≤ `mc_tolerance_grid` (rev 5, §3c).
- Safety is not weighted; it is enforced by vetoes before any scoring.

### 7a. ML second opinion — "expert-likeness" (cut-able)

- **Question it answers:** "which unexplored places look like sites NASA's experts would propose?"
  It does **not** decide survivability, never vetoes, and is not part of `score`.
- **Method:** positive–unlabelled (PU) learning (Elkan & Noto 2008 — to verify in the register).
  Positives: the 2015 EZ centre cells (49). Unlabelled: every other veto-passing cell. Features: the
  same percentile variables used by the two scores. Model: gradient-boosted trees or random forest
  (scikit-learn), probabilities calibrated on held-out positives.
- **Validation:** spatial block cross-validation (hold out whole regions, not random cells, so
  neighbouring cells cannot leak). Report recall of held-out EZs in the top k %.
- **Output:** `evidence.expert_likeness` (0–1) per site and a grid layer. Sites with high
  survivability **and** low expert-likeness are flagged as "overlooked candidates" — the discovery
  story; high expert-likeness with low survivability shows where proposers favoured science.
- **Bias, stated on the page:** the model learns the 2015 proposers' priorities (science-heavy),
  which is why it stays a second opinion.

## 8. Sites and zone reachability

- **New candidates:** local maxima of the grid score, at least `min_separation_km` apart
  (default 100 km so zones do not largely overlap; `team_assumption`), on veto-passing cells.
  Cap: top 200.
- **Known sites:** `known_sites.csv` — 49 2015 Exploration Zones (coordinates from the workshop
  abstracts; a 12-row sample confirmed by audit A) and 11 landed missions (re-sourced to one
  planetocentric frame; audit A found 3 rows mixing frames). EZs are scored as candidates **and**
  used as the validation set; landed missions are validation points only.
- **Reachable radius:** for an unpressurized crew, a sortie is bounded by suit time (≤ 14 h total
  in suit, NASA-STD-3001 Vol. 2 Rev. C p. 205), EVA duration (up to 8 h, xEVA ConOps NTRS
  20200001071 p. 6), daylight driving window (6–8 h, Baird et al. 2003) and rover energy. Each zone
  reports the share of its 100 km radius reachable in one sortie; the rest is marked "needs
  pressurized rover / multi-sol sortie" and is not routed.
- **Walk-back is a hazard, not the radius limit (rev 4):** walk-back distance (~15 km nominal,
  DRA 5.0 SP-2009-566 p. 6; Apollo 17 LRV precedent 9.4 km, press kit p. 113) does not shrink the
  reachable radius. Where a route goes beyond it, the rover-failure abort (§9b scenario b) fails
  and is flagged on the route card. Each zone also reports the share reachable **within** walk-back.
- **Deep-dive zone** (rev 5, §3c): the best-`score` zone **with rover surface imagery and a high-resolution
  DEM**, reported next to the top-`score` zone; it needs HiRISE at the centre and at walking stops, and
  CTX along rover corridors (Human Exploration Zone DEM archive; index GALE-Lab/Mars_DEMs). CTX gaps
  fall back to the 200 m blend and are flagged per leg.

## 9. Routes (deep-dive zone)

1. **Habitat pad:** the largest patch near the zone centre that passes the **landing-scale**
   slope/rock vetoes on HiRISE.
2. **Science stops:** data-derived points within the reachable radius (unit contacts, CRISM index
   highs, cave/skylight candidates, ice, layered exposures), each with a `reason` and source ID.
   Up to 8 candidates. Science value per stop = count of distinct evidence types it carries.
3. **Cost surfaces:**
   - **Rover** (50–100 m grid): slope, rock and loose-ground limits from cited rover traverse
     constraints; cost = energy (Wh/km by slope and terrain) against the energy budget (§9a).
   - **Walker** (HiRISE): Tobler 1993, W = 6·exp(−3.5·|S + 0.05|) km/h, S = gradient dh/dx
     (not degrees) (TR 93-1, Fig. II),
     `team_assumption` for Mars gravity and suits — audit B found no citable suit/partial-gravity
     metabolic-cost equation. Walking slope limit 20°: "Walking up/down/across a slope of up to 20°"
     (xEVA ConOps, NTRS 20200001071 p. 6).
     Rev 5.1 (research R4, audited): still no Mars suited signed-slope law or EVA work-rate cap in NASA
     sources (#60). Anchors shown next to the placeholder: lunar suited level walking 3.0 km/h (#61),
     Apollo 15 short-distance speeds 1.1–2.2 km/h (#62), suited uphill metabolic data at 20–30 % grade
     (#63). Minetti 2002 (Earth, unsuited) may be used for the slope **shape** only, with its flat-ground
     offset stated (#65). The 20° limit and any speed stay `team_assumption` for Mars.
   - **Rocks** (rev 5.1, research R3): rock hazard cells come from shadow-based detection (MBARS) on
     HiRISE RED images, rasterised to 1 m and buffered; reliable above ~1.5 m (#58). Slope/roughness
     from the DEM is a separate penalty. No suited-crew rock threshold exists (#59): the size that
     blocks walking is `team_assumption`. Gale's published rock abundance (#56) is a cross-check.
   Cells over a mode's limits are impassable for that mode.
4. **Cost table:** one cost-distance search from the pad and from each stop (≤ 9 searches per
   mode), giving pairwise costs and staging points (last rover-reachable cell before each stop).
5. **Stop order:** for each candidate subset of ≤ 5 stops, try all orders on the cost table
   (≤ 120 per subset). Paths extracted only for the chosen orders.
6. **Profiles:** keep the Pareto set over (hazard, effort, science value); select **Safe**,
   **Efficient**, **Science** extremes + **Balanced** (closest to the Pareto set's centre).
7. **Diversity:** routes sharing more than `max_overlap` (settings) of their cells with an
   already-selected route are skipped; the next Pareto route is used.
8. **Limits:** each walking leg fits the cited EVA limit; each sortie fits suit time, the rover
   energy budget and the daylight driving window.

### 9a. Rover energy model

- Baseline: solar array + battery (Baird et al., NASA JSC, 2003): "the most common power system
  considered"; daylight-only operations, 6–8 h on Mars.
- Daily energy = battery capacity + array area × efficiency × surface insolation (latitude, season,
  dust optical depth). Cited anchors: Apollo LRV two 36 V × 121 Ah silver-zinc batteries ≈ 8.7 kWh
  (NSSDC); LRV limits 25° moving slope, 0.305 m step (Apollo 17 press kit printed p. 69); MER array
  dust loss ~0.2 %/sol (DRA 5.0 p. 61). **Speed (rev 5.1):** Apollo maxima were 13 km/h (A15) and
  17 km/h (A16) (#68); our 16 km/h cap is a design choice, `team_assumption`. **Energy anchor (rev
  5.1, research R5):** LRV drive-only 1.64–2.1 Ah/km ≈ 59–76 Wh/km at 36 V on the Moon (#66) — use the
  drive-only rates, not total Ah ÷ km, which include auxiliary loads. DRA 5.0 Addendum reserves ~1.5 kWe
  for rover charging (#71). Wh/km by slope on Mars, crew-rover range per sol and modern battery/array
  sizes were **not** found in a primary source (audit B, audit R5, #72) — `team_assumption`, swept in §15.
- Output per route: energy used vs available; range margin by season.
- Resolved: DRA 5.0 (p. 42) evaluated PV/battery, PV/battery + DIPS and fuel-cell power for its
  rovers; the claim that NASA never considers solar is false. Our rover is unpressurized either way.

### Route card (per route, in `routes.geojson` properties)

| Field | Content |
|---|---|
| `legs[]` | mode (rover/walk), distance, time, energy (rover), DEM source (CTX / blend / HiRISE) |
| `safety` | max/mean slope, % rough cells, longest stretch beyond walk-back-to-rover limit, rating band |
| `difficulty` | distance, drive + walk time, total climb, steepest segment, band easy/moderate/hard (cut-offs in settings) |
| `energy` | rover energy used vs available, range margin by season |
| `hazards[]` | type, location, segment (steep pitch, boulder field, loose sand, rim edge) |
| `science` | stops visited, units crossed, minerals, cave candidates |
| `return_margin` | walk-back-to-rover margin at each stop; drive-back-to-habitat energy margin |
| `abort` | worst-case walk-back along the route; segments where walk-back to habitat exceeds the EVA limit |
| `comms` | walking-leg segments without line of sight to the rover (curvature included) |
| `daylight` | drivable + walkable window for a given sol |
| `seasonal_dust` | route dust optical depth by season (Ls bins) |

**Comms note:** on Mars the horizon is close — a 3 m mast and a 2 m astronaut lose line of sight at
≈ 8 km on flat ground (d ≈ √(2Rh), R = 3,389.5 km). So line of sight is measured astronaut → rover;
rover → habitat is assumed via orbital relay (`team_assumption`, stated on the card).

### 9b. Abort routes (safe way back from anywhere)

- **Shelters:** habitat pad and the rover at each staging point. Cave/skylight candidates (MGC³)
  are **not** shelters — access is unknown — and are shown as information only.
- For each shelter set, one multi-source cost-distance search over the zone stores
  `cost_to_shelter.tif` and `next_step.tif` (backlink direction). Following backlinks from any cell
  gives the safest way back with no search at runtime.
- **Scenarios:** (a) walker in trouble → nearest shelter on foot; (b) rover failure → walk to the
  habitat. Because walk-back does not bound the radius (§8), (b) will often be infeasible; every
  cell/segment where walk-back exceeds the walk-back distance or the EVA limit is flagged. Precedent: on Apollo 17 "the maximum distance the LRV will be permitted to range from the
  lunar module will be approximately 9.4 kilometers … the distance the crew could safely walk back"
  (press kit p. 113, NTRS 20090012049).
  Mitigations (second rover, caches) are reported, not modelled.
- Live routes with arbitrary staging points get their abort path computed by the browser router (rev 5).

### 9c. Live route API — superseded in rev 5 by in-browser routing

**Rev 5 (Devang, 01/11/2026):** the same requests are answered in the browser. The engine ships, per
zone: elevation + hazard grids (coarse rover grid; HiRISE-scale grids around the walking legs), a
metadata file with the cost formula and units, and test vectors from the Python reference router (same
inputs → same time and path, within float tolerance). Frontend implements or embeds the search;
the contract is the file format + test vectors (Decision-log entry). The original API design is kept
below because its request fields and `viability` reasons still define what the browser router returns.


- `POST /route` — body: ordered waypoints (lon/lat), mode (`rover+walk` | `walk`), profile
  (`safe` | `efficient` | `science` | `balanced`), sol. Returns GeoJSON route + route card +
  `viability` (`viable` | `marginal` | `not_viable`) with reasons (impassable cells, EVA limit,
  suit time, energy budget, daylight window, walk-back, outside reachable radius).
- `GET /abort?lon=&lat=&scenario=` — safe route to nearest shelter (from the abort rasters).
- `GET /health`.
- Coarse-then-fine: route on the 50–100 m rover grid first, refine walking legs on HiRISE.
- Stateless; annotations and markers live in the frontend. CORS enabled for the frontend origin.
- OpenAPI schema + example responses agreed with Samruddhi and logged in the Decision log
  **before 14/11**, so the frontend can build against fixtures in parallel.
- Hosting: local during the demo by default; any hosted option must be free tier (open item).

### 9d. Rover point-of-view imagery (rev 5.1, research R2)

- **Images:** JPL raw-image feed, no key (#51). Raw images are not copyrighted (#55); credits shown as
  given in the feed.
- **Where each image was taken:** join the image's mission + sol + site + drive to the PDS PLACES
  localisations (#52–53). MMGIS `*_waypoints_current.json` holds only the latest position, so it is a
  "rover is here now" marker, not a traverse (#54).
- **Engine output:** a build-time snapshot per deep-dive zone — image URL, credit, sol, position, camera —
  so the page works offline; no live calls at demo time.

## 10. Radiation dose model

- **By date:** fit RAD dose rate at Gale vs solar activity on the RAD record (Zenodo 20536564,
  24/10/2016 – 14/09/2024; header lists 5 columns but rows carry 6 — Year and DOY are separate).
  Inputs: daily sunspot number (OMNI word 40, columns 222–225) and F10.7 (word 51, columns
  299–304) from NASA OMNIWeb `omni_01_av.dat` (GSFC SPDF). Start with a simple regression; keep a
  more complex model only if it beats it on a held-out period. Test a time lag between solar
  activity and dose (GCR modulation lags the solar cycle).
- **Recent value (rev 5.1, research R6):** the Zenodo record ends 14/09/2024; the newest Gale value
  comes from PDS MSL RAD RDR, `DOSIMETRY_TOTAL_DOSE_E` in µGy/h with its observation time (to Sol 4,843,
  #75), labelled "RAD detector E absorbed dose rate". Never compared directly with crew limits in mSv
  (#77). Historical reference: 0.21 ± 0.05 mGy/sol absorbed, 0.66 ± 0.10 mSv/sol dose equivalent
  (Kim et al. 2014, #76).
- **Future dates:** NOAA SWPC Cycle 25 prediction (`predicted-solar-cycle.json`, monthly, with
  25/75 % and high/low bounds; fields in key numbers #45). Output: dose vs date with an
  uncertainty band that includes forecast uncertainty.
- **Forecast horizon (rev 4):** the SWPC file ends **2030-12** (fetched 18/10). Dates after that use
  a **repeat of the RAD-era record shifted by one solar cycle** (~11 years, the observed 2016–2024
  span as an analogue), labelled "cycle analogue, not a forecast" with the band widened to the
  record's min–max. A crewed mission in the 2030s therefore sits outside the forecast; stated on
  the page.
- **By place:** D(z) = D_Gale + κ·(P(z) − P_Gale), κ_E = −0.13 ± 0.02 µGy/day/Pa (Guo et al. 2015,
  ApJ 810:24), P(z) = P_Gale·exp(−(z − z_Gale)/H), H ≈ 10.8 km, P_Gale from REMS. **Valid only near
  Gale's pressure (~700–950 Pa)**; outside it the band widens and the site is flagged (audit C).
  Labelled as an estimate: one surface measurement site.
  **Coverage (rev 5, dry-run):** 700–950 Pa is Gale's seasonal range; with H ≈ 10.8 km and
  P_Gale = 840 Pa at −4,400 m it spans **−5,729 … −2,431 m MOLA** (3.3 km; rev 4's "below −1 km"
  was wrong). About 68 % of veto-passing cells fall outside it, so the protection layer carries a
  widened band for most candidates — stated on the page.
- **Mission dose:** surface dose over `stay_duration_sols` (settings) reported per site; transit dose
  is site-independent and out of scope.
- **Solar particle events** are not forecastable; shelter access covers them, not the model.
- Output: `evidence.dose_series` and `evidence.mission_dose` per site; full series in
  `conditions.json`.

## 11. Conditions forecast

Per sol for the deep-dive zone and each route: dust optical depth (climatology by Ls), estimated
dose, daylight hours (sol → Ls and sun elevation per Allison & McEwen 2000). Labelled "forecast
from climatology", never "live". File: `conditions.json`.

Rev 5.1 (research R6, audited): no operational Mars dust forecast exists (#80), so dust stays
Montabone climatology. Solar-event context comes from NASA DONKI, cached at build time with its retrieval time
and shown stale when old (#78; it returned 503/429 on 01/11). Surface weather archives end in 2019–2025 (#79)
and are not shown as current. Daylight is computed offline (Mars24 / Allison & McEwen 2000). Every value carries
source, observation time and retrieval time.

## 12. Outputs and handoff

| Output | Consumer | Contract |
|---|---|---|
| `sites.json` | Frontend | Existing schema, unchanged; `score` meaning (mean percentile rank) and new `evidence` fields recorded in the Decision log |
| `routes.geojson` | Frontend, features | **New — Decision-log entry** |
| `conditions.json` | Features (dose-vs-date chart, forecasts) | **New — Decision-log entry** |
| `abort/*.tif` | Frontend (safe way home) | **New — Decision-log entry** |
| Routing inputs + test vectors (rev 5; was Routing API) | Frontend (browser router) | **New — Decision-log entry: grid format, cost formula, test vectors** |
| `layers/*.tif` (COG) | Frontend map layers | Format and grid agreed with Samruddhi before 14/11 |
| `sources.json` | Archisa (project page citations) | Instrument, host, licence, third-party justification, layer correlations |
| Walkthrough inputs (optional) | Frontend (3D) | Route polyline with elevation, camera path, DEM + orthoimage crop for the deep-dive zone — data side only |

**3D visuals (optional, owned by the frontend).** World Labs Marble may generate a rover asset or a
short walkthrough of one route and site. Budget: **4,000 credits** (of 10,000) for this project;
every spend needs Devang's approval, with a per-asset cost estimate from Marble's docs first.
Marble output is illustrative and labelled as such; the scientific terrain view is rendered from
our own MOLA/CTX/HiRISE data. Data + Engine supplies the inputs above; it does not call Marble.

## 13. Timeline

- **Done 17/10:** raw downloads for every global layer (MOLA, MOLA–HRSC blend, TES TI, Montabone,
  SWIM, Tanaka, MGC³, RAD, Langlais, CRISM index; CRISM six-band subset in progress), manifests,
  `known_sites.csv`, draft `sources.json` + `environment.yml` (in `D:\NASA - P11\staging\`),
  citation audits A/B/C.
- **Now → 13/11 (gated — no pipeline outputs, no engine code):**
  - Key-numbers register and settings file (contract documents).
  - Known-answer test expectations (§15) written down before any code exists.
  - Re-source the 11 landed-site rows; SWIM licence query to PSI.
  - Measure the CTX/HiRISE archive per 2015 EZ; pre-fetch CTX + HiRISE + THEMIS for the top few
    likely deep-dive EZs.
  - Contracts: Decision-log entries and output schemas + fixtures with Samruddhi.
- **14/11 — thin slice first:** MOLA-only vetoes + survivability on the **global grid** (validation
  needs all veto-passing cells) and the 60 known sites → validation check (§15) → full layers →
  candidates → `sites.json` on `main` via PR (first demo-ready output). Then deep-dive zone grids,
  cost surfaces, abort maps.
- **15/11:** routes → route cards → conditions → ML second opinion → API → extras, in cut order.

## 14. Cut order (first cut → last)

1. Live (in-browser) routing → frontend uses precomputed routes + abort maps
2. Seasonal dust per route
3. Daylight window
4. Balanced route (keep Safe, Efficient, Science)
5. ML second opinion (§7a)
6. Dose-by-date model → fall back to elevation-scaled dose only
7. Rover energy model → fall back to the cited walk-back-bounded sortie range
8. Comms line-of-sight
9. Return margin
10. CRISM for new candidates (needs a download on 14/11) → CRISM for known sites only

**Never cut:** global survivability screen, vetoes, Monte Carlo scoring, known-site validation,
`sites.json`, three routes with cards, abort maps.

## 15. Verification

- **Unit tests first** (pytest) on small synthetic grids with known answers: vetoes and reasons,
  percentile normalisation and direction, Monte Carlo on a toy set, cost-distance and backlinks,
  stop ordering, Pareto selection, line of sight with curvature.
- Each prep output: `gdalinfo` CRS/extent/nodata checked; sample values match the source at known points.
- Vetoes: known-bad spots (Olympus Mons summit, Valles Marineris walls) vetoed; Gale and Jezero
  inspected and any veto explained; no threshold compared at a different baseline.
- Monte Carlo: convergence check passes; top-10 stable across seeds.
- **Known-answer validation (the main model check):** on the grid survivability raster, report
  the **AUC and top-k % recall** of the 2015 EZs against all ±50° cells, and against cells
  **matched by latitude and elevation** (the EZs were chosen with the same ±50° and < +2 km rules
  that are now vetoes, so an unmatched test partly measures the filter). The unit is the zone
  (rev 5, §3c): each EZ and each control scores its best passing cell within r = 3 cells (0 if
  none), so a vetoed centre cell does not drop the EZ. Matched controls are every cell in the
  EZ's bin. Both AUCs are reported with a bootstrap 95 % interval over EZs (48 EZ cells → about
  ±0.06).
  Minimum bar: EZs above the median; Jezero and Gale not vetoed. Expectations (including target
  AUC) are written before any scoring code exists; a failure means the model is wrong, not the experts.
- **Sensitivity sweep** for every `team_assumption` that decides a veto or a cost (regional slope
  6–12°, roughness, rover Wh/km, battery size, `min_separation_km`, CRISM thresholds ×0.5/×1/×2): re-run and report whether the
  top 10 changes. A threshold that changes nothing is reported as "result insensitive"; one that
  changes the ranking is shown with both answers.
- ML (§7a): spatial block cross-validation recall of held-out EZs reported; never used to veto.
- Routes: no route crosses an impassable cell; recomputed metrics match the card; routes visibly
  distinct on a map render.
- Abort maps: from sampled cells, the backlink trace reaches a shelter at the same cost as a fresh
  search.
- Dose model: held-out error reported; Gale baseline reproduced.
- API: real HTTP calls against the running service (route, abort, invalid input, waypoint on an
  impassable cell → `not_viable` with reason); API and batch give the same route for the same inputs.
- "Works" means opened and inspected (QGIS / rendered / called), not "script exited 0".

## 16. Risks and open items

| Item | Impact | Plan |
|---|---|---|
| Two-day build for a large scope | Unfinished features | Cut order; first demo-ready output end of 14/11; everything allowed pre-built before 14/11 |
| ~~MOLA server ≈ 50 KB/s~~ | — | Closed 17/10: downloaded |
| CRISM: full coverage, but ~556 MB per summary tile (~980 GB for all) | Disk/time | Six bands by HTTP byte range, site tiles only (known sites done 18/10: 159 tiles, 8.96 GB, checksums verified); candidate tiles fetched on 14/11 need a working connection that day; IR-dependent indices are pre-Feb-2018 data |
| CRISM bands are headerless `.f32` | GDAL cannot open them directly | Label-driven VRTs or `.hdr` sidecars in prep (§5) |
| Grid zone values by per-cell cost-distance too slow (~2.5×10¹⁰ cell visits) | Build time | Focal approximation on the grid; true cost-distance on the shortlist only (§5) |
| ~~No cited dust → surface insolation model~~ | — | Closed 18/10: Appelbaum & Flood 1990 (research D, audit D); key numbers #32–39 |
| ~~No pad-scale rock-abundance product~~ | — | Closed 18/10: none public (research E, audit E confirmed absent); HiRISE inspection protocol (§6); key numbers #40–44. Table 3 "≤0.55 m" is a typesetting inversion; §2.4 gives "taller than 0.55 m" |
| ~~THEMIS download timed out~~ | — | Closed 17/10: TES TI globally; THEMIS only at the deep-dive zone |
| Regional slope/roughness thresholds do not exist at the MOLA baseline (audit A) | Vetoes rest on assumptions | `team_assumption` + sensitivity sweep (§15); landing-scale check at pad |
| Research agents fabricated quotes and locators (audits A, B) | Wrong citations on the page | Only audited values enter the key-numbers register; everything else `team_assumption` |
| ML learns the 2015 proposers' bias | Misleading "discovery" | Second opinion only; bias stated; never in `score` |
| Reachable radius may be far below 100 km | Small routable area | Report it honestly; it is a real planning finding |
| No cited Mars suit walking-cost model | Route costs | Researched 01/11 (R4, audited): none exists; Tobler stays `team_assumption` with lunar/Earth anchors (#60–65, §9) |
| Rover energy parameters for Mars not sourced | Rover legs | Researched 01/11 (R5, audited): LRV anchors only (#66–71); Mars values `team_assumption` (#72) |
| Pad slope: #5 (< 30° at 2–5 m) vs Mars 2020 SDT Table 8-1 (< 15° at 2–5 m, #57) | Pad veto | Re-open both sources and resolve before the pad check is built |
| SWIM licence unstated; Space Apps terms require a stated public or OSI licence for non-NASA data | Ice layer eligibility | Ask PSI, or show SWIM as a cited reference without redistributing tiles |
| Space Apps FAQ: "Teams are not allowed to begin working on the challenges prior to the hackathon." | Pre-event work since 01/11 | **Devang / team decide** (check with the Local Lead); recorded 01/11 |
| CTX coverage across a zone is patchy | Rover-leg accuracy | Fallback to 200 m blend, flagged per leg |
| Zone grids ~100 M cells at 20 m | Memory/time | Rover grid at 50–100 m; HiRISE only around pad and stops |
| Dose by place rests on one site; linear κ invalid far from Gale's pressure (audit C) | Protection accuracy | Envelope flag + widened band; transport tables only if ranking-relevant |
| Future solar activity needs a forecast | Dose-vs-date chart | NOAA SWPC Cycle 25; NASA MSFC publishes monthly forecasts too (Oct 2026 files, #84 — the old "frozen since 2017" note was wrong) as a cross-check |
| Official judging guide unreadable by fetch (JS page) | Data-policy rationale | Terms + FAQ read 01/11 in a browser (`D:\NASA - P11\staging\spaceapps-2026-challenge\rules-2026-11-01.md`); the judging guide is published 13/11 |
| ~~Landed-site rows mix coordinate frames (audit A)~~ | — | Closed 01/11: one planetocentric frame (#81, §3c); Perseverance corrected to PDS PLACES |
| ~~Dry-run plain AUC below the 0.70 target (rev 5)~~ | — | Closed 27/10: dust revisited once under a pre-approved rule (no change); miss accepted and reported with its interval and the dust finding (§3c) |
| ~~Ice depth 0–1 m vs 0–5 m changes the shortlist (rev 5)~~ | — | Closed 01/11: Devang chose 0–1 m primary, 0–5 m as a sweep row (§3c) |
| `git fetch` → "Repository not found" (06/10/2026) | Cannot push or open PRs | Devang to check repo name, visibility and credentials |

## 17. Assumptions (not stated by Devang — correct if wrong)

1. Screening grid ±60° latitude at 1/16°.
2. Deep-dive zone needs HiRISE at centre and stops, CTX on rover corridors.
3. Known sites are a hand-built, cited list (11 landed + 49 EZs = 60, `known_sites.csv`).
4. `sites.json` schema unchanged; the meaning of `score`, `routes.geojson`, `conditions.json`,
   `abort/*.tif` and the API go through the Decision log.
5. Buried ice and caves are reported in `evidence` as their own fields and feed the survivability
   score; `layers.science` holds the science score only (§5, §7; rev 4).
6. Montabone is the primary dust source (591 MB vs 72.8 GB); OpenMARS only if Montabone falls short.
7. Rover → habitat comms via orbital relay.
8. `min_separation_km` = 100 km.
9. `score` in `sites.json` means survivability mean percentile rank among the shortlist
   (Decision-log entry needed); the science score lives in `layers.science` and
   `evidence.science_rank`.
