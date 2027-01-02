# Plan 1 — Discovery and survivability scoring → `sites.json` — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the raw global datasets into a ranked, validated `sites.json` of new and known
Exploration Zones, scored by survivability (with science as a second axis), no fixed weights.

**Architecture:** `data/prep` resamples every source onto one screening grid (±60°, 1/16°) and writes
one float32 GeoTIFF per variable. `engine/screen` vetoes cells, `engine/score` turns variables into
percentiles and runs the Monte Carlo, `engine/sites` extracts candidates, scores the shortlist,
computes reachability, validates against the 2015 EZs and writes `sites.json`. Modules talk only
through those files and the function signatures below.

**Tech Stack:** Python 3.14 in `D:\NASA - P11\tools\gdal-env` (GDAL 3.13.3, NumPy 2.5, SciPy 1.18,
scikit-image, xarray, pyshtools, PyYAML, pytest).

**Status:** **approved 18/10/2026** (Claude, as lead engineer by Devang's delegation); updated
27/10/2026 for spec rev 5 (data dry-run findings, `D:\NASA - P11\dryrun\PROBLEMS.md`). Execution
still waits for the 14/11 build window.

**Spec:** `prds/2026-10-06-data-engine-design.md` (rev 5) and `prds/2026-10-17-key-numbers.md`.
Later plans: Plan 2 routes + abort maps (§9), Plan 3 dose-by-date + conditions (§10–11),
Plan 4 ML second opinion + live API (§7a, §9c).

## Global Constraints

- **Do not start before 14/11/2026** (build window). Before then the gate allows downloads,
  inspection and contract documents only.
- Edit only `data/`, `engine/`, `prds/` and `.gitignore`. Never `frontend/`, `features/`, `docs/`.
- Branch `data/discovery-scoring`; PRs only; humans merge; **no commit without Devang's OK**;
  **no `Co-Authored-By` trailer** (Devang's rule).
- `sites.json` schema is fixed by `AGENTS.md`: `site_id` str, `score` 0–100, `layers` with exactly
  `terrain`, `climate`, `science`, `solar`, `protection`, `vetoed` bool, `veto_reason` str,
  `evidence` object.
- Data root: env var `AEGIS_ROOT`, default `D:/NASA - P11`. Raw inputs `${AEGIS_ROOT}/raw-data`,
  outputs `${AEGIS_ROOT}/out` (never in the repo). Large files are never committed.
- Screening grid: lon 0–360° E, lat −60…+60°, 1/16° cells → 1920 rows × 5760 cols, row 0 at +60°.
  CRS `IAU_2015:49900`. Cell centre: lat = 60 − (r + 0.5)/16, lon = (c + 0.5)/16.
- Missing data is NaN in every prepared raster; a NaN variable is excluded from that cell's
  percentile, never treated as zero.
- Every threshold is read from `engine/config/settings.yaml`; none is hard-coded.
- Run tests with `"D:/NASA - P11/tools/gdal-env/python.exe" -m pytest data engine -q` from the
  repo root (`-m` puts the root on `sys.path`; `data/` and `engine/` are packages).

## Review Focus

1. **Longitude seam:** a candidate or 100 km disk at 359.9° E must see cells at 0.1° E. Expect
   wrap-around in focal statistics, candidate separation and reachability (tests in Tasks 5, 9, 11).
2. **High latitude distortion:** at 50° a cell is ~2.4 km wide, not 3.7 km; a 100 km disk must use
   true distance, not a fixed cell radius (tests in Tasks 5, 9).
3. **All-NaN or single-valued variable** (e.g. CRISM gap across a whole region): percentiles must
   return NaN for missing cells and 0.5 for ties, never crash or divide by zero (test in Task 7).
4. **Known site in a vetoed or NaN cell:** it stays in `sites.json` with `vetoed: true`, `score: 0`
   and every failed rule named, and validation reports it rather than silently dropping it
   (tests in Tasks 6, 12).
5. **Settings typo** (missing required key, missing `source` on a `cited` entry, unknown status):
   loading fails loudly with the key name (tests in Task 1).

---

### Task 1: Environment, packages and settings

**Files:**
- Create: `data/environment.yml`, `data/__init__.py`, `data/prep/__init__.py`, `data/tests/__init__.py`,
  `engine/__init__.py`, `engine/config/__init__.py`, `engine/config/settings.yaml`,
  `engine/config/settings.py`, `engine/tests/__init__.py`, `engine/tests/test_settings.py`
- Modify: `.gitignore` (add `!data/known_sites.csv`)

**Interfaces:**
- Produces: `load_settings(path: Path | None = None) -> dict[str, Setting]`;
  `Setting` dataclass `(key, value, unit, baseline, source, status)`; `paths() -> Paths` with
  `raw: Path`, `out: Path`, `layers: Path` (= `out/layers`).

- [ ] **Step 1:** Copy `D:\NASA - P11\staging\environment.yml` to `data/environment.yml` and add
  `libgdal-netcdf`, `pytest`, `pyyaml`, `scipy`, `scikit-image`, `scikit-learn`, `pyshtools`,
  `xarray` with the versions `micromamba list -p "D:/NASA - P11/tools/gdal-env"` reports.
  Dry-run findings: `libgdal-netcdf` is missing today; `python -I` drops `GDAL_DATA`/`PROJ_DATA`
  (set them in `engine/config/settings.py` before importing `osgeo`) and numpy exits 127 under
  `-I` in gdal-env (run without `-I` or fix the env, then re-test); matplotlib `savefig` crashes
  (write PNGs with GDAL or PIL).
- [ ] **Step 2:** Write `engine/config/settings.yaml`. Each key has `value, unit, baseline, source,
  status`. Values from the key-numbers register (#), else `team_assumption`:
  `lat_max_deg 50 (#2)`, `elev_max_m 2000 (#3)`, `slope_p90_max_deg 8 (ta)`,
  `roughness_max_m 25 (ta)`, `pad_slope_max_deg 30 (#5)`, `pad_rock_max_pct 8 (#6)`,
  `zone_radius_km 100 (#1)`, `min_separation_km 100 (ta)`, `candidate_cap 200 (ta)`,
  `mc_runs_grid 1500 (dry-run: 1,000 gave p99 standard error 1.60 with the two-variable climate
  group; spec rev 5 §3c)`, `mc_runs_shortlist 10000`, `mc_tolerance 0.5 (pct-rank points)`,
  `mc_tolerance_grid 1.5 (ta; p99 per-cell standard error, pct-rank points — spec rev 5 §3c)`,
  `validation_match_bins {lat_deg: 5, elev_m: 500} (ta)`,
  `validation_zone_radius_cells 3 (ta; ~11 km N–S, spec rev 5 §3c)`,
  `validation_auc_min 0.70 (ta)`, `validation_auc_matched_min 0.60 (ta)` — validation targets set
  here before any scoring code (spec rev 4 §15; unchanged in rev 5),
  `top_k 10`, `rover_slope_max_deg 25 (#16, LRV)`, `walk_back_km 15 (#12)`,
  `ti_optimum_tiu 300 (ta)`, `storm_tau_ir 0.5 (ta)`,
  `ir_to_vis 2.6 (cited: Montabone et al. 2015 §2.2, research D)`,
  `solar_constant_wm2 1371 (cited: Appelbaum & Flood 1990, the flux model's own value)`,
  `surface_albedo 0.2 (ta; fit valid 0.1–0.4)`,
  `ice_ci_min 0.5 (ta)`, `dose_kappa -0.13 (#19)`, `dose_p0_pa 840 (#20)`, `dose_d0 267.17 (#21)`,
  `z_gale_m -4400 (#22)`, `scale_height_m 10800 (#23)`, `dose_p_valid [700, 950] (#19)`,
  `stay_duration_sols 500 (ta)`, `crism_abs_max 1.0 (ta; plausibility filter)`,
  `crism_mad_k 3 (ta — Viviano-Beck 2014 publishes no thresholds, key numbers #49; the fixed
  0.005/0.010 cutoffs failed in the dry-run, spec rev 5 §3c)`, `crism_min_pixels 9 (ta)`,
  `ice_depth "0_1m" (ta — Devang, 01/11/2026: excavatable depth; "0_5m" is the sweep row; spec rev 5 §3c)`.
- [ ] **Step 3: Write the failing tests** in `engine/tests/test_settings.py`:
  `test_loads_all_keys` (every key above present, `status in {"cited","team_assumption"}`);
  `test_cited_requires_source` (a temp YAML with `status: cited, source: ""` raises
  `SettingsError` whose message contains the key); `test_unknown_status_rejected`;
  `test_missing_required_key` (YAML without `lat_max_deg` → `SettingsError` naming it);
  `test_paths_default` (`paths().raw == Path("D:/NASA - P11/raw-data")` when `AEGIS_ROOT` unset).
- [ ] **Step 4:** Run `python -m pytest engine/tests/test_settings.py -q` → FAIL (module missing).
- [ ] **Step 5:** Implement `engine/config/settings.py` (PyYAML `safe_load`, dataclass, validation).
- [ ] **Step 6:** Run the tests → PASS.
- [ ] **Step 7:** Commit `data/environment.yml engine/config engine/__init__.py engine/tests data/__init__.py data/prep/__init__.py data/tests/__init__.py .gitignore` — "data: environment, settings and loader".

### Task 2: Screening grid and resampling

**Files:** Create `data/prep/grid.py`, `data/prep/resample.py`, `data/tests/test_grid.py`

**Interfaces:**
- Produces: `GRID` (namedtuple `rows=1920, cols=5760, res=1/16, lat_top=60.0, lon_left=0.0`);
  `cell_of(lat: float, lon_east: float) -> tuple[int, int]`; `centre_of(r: int, c: int) -> tuple[float, float]`;
  `cell_area_km2() -> np.ndarray` (rows,); `write_layer(arr: np.ndarray, name: str, meta: dict) -> Path`
  (float32 COG at `paths().layers / f"{name}.tif"`, NaN nodata, `meta` stored as tags);
  `read_layer(name: str) -> np.ndarray`;
  `warp_to_grid(src: str, resampling: str, src_nodata: list[float] | None = None) -> np.ndarray`.

- [ ] **Step 1: Failing tests:** `test_cell_of_corners` (`cell_of(59.97, 0.03) == (0, 0)`,
  `cell_of(-59.97, 359.97) == (1919, 5759)`); `test_cell_of_wraps_negative_lon`
  (`cell_of(0, -0.03) == cell_of(0, 359.97)`); `test_roundtrip` (`centre_of(*cell_of(18.0, 77.0))`
  within 1/32° of input); `test_warp_known_value` (synthetic 0.25° GeoTIFF with value 7 in the
  cell containing 18° N 77° E → `warp_to_grid(..., "average")` is 7 at `cell_of(18.0, 77.0)` and NaN
  where the source is nodata); `test_write_read_roundtrip`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement with `gdal.Warp(format="MEM", outputBounds=(0, -60, 360, 60),
  width=5760, height=1920, dstSRS="IAU_2015:49900", dstNodata=nan)`. For sources in −180…180,
  warp the two halves separately (west half shifted by +360°) and paste them; the synthetic test
  includes a −180…180 source.
- [ ] **Step 4:** Run → PASS. **Step 5:** Commit — "data: screening grid and resampling".

### Task 3: Terrain variables from MOLA and TES

**Files:** Create `data/prep/terrain.py`, `data/tests/test_terrain.py`

**Interfaces:**
- Consumes: `warp_to_grid`, `write_layer`.
- Produces layers `elevation_m`, `slope_p90_deg`, `roughness_m`, `ti_tiu`, `ti_dev` and functions
  `slope_deg(dem: np.ndarray, px_m: np.ndarray | float) -> np.ndarray`,
  `block_p90(a: np.ndarray, k: int = 8) -> np.ndarray`, `block_detrended_std(dem, k=8) -> np.ndarray`.

- [ ] **Step 1: Failing tests:** `test_slope_of_plane` (a 16×16 plane rising 463 m per 463 m pixel
  → 45.0° ± 0.1 everywhere inside); `test_block_p90` (8×8 block of 0…63 → 56.7 ± 0.1);
  `test_detrended_std_plane_is_zero` (tilted plane → < 1e-6); `test_ti_zero_is_nan`
  (TES value 0 → NaN in `ti_tiu`); `test_ti_dev` (`ti_dev = |ln(ti) − ln(300)|`, so 300 → 0).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. MOLA: read the 16 `megt*.lbl` tiles (PDS driver), mosaic rows covering
  ±60° at native 128 ppd (463 m), compute slope with true east–west pixel size
  `463.08·cos(lat)` m, then 8×8 blocks → 1/16° (`block_p90`, block mean elevation,
  `block_detrended_std` = std of residual after least-squares plane fit). Process in latitude
  strips of 256 rows to bound memory. TES: `global_ti_night_2007.lbl`, 0 and −32768 → NaN,
  `warp_to_grid(..., "average")`.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5: Verify on real data:** run `python -m data.prep.terrain`; open `slope_p90_deg.tif`
  and `elevation_m.tif` in QGIS; Olympus Mons summit (18.65° N, 226.2° E) elevation > 20,000 m;
  Valles Marineris wall cells (≈ −8.5° N, 290.5° E) slope_p90 > 15°.
- [ ] **Step 6:** Commit — "data: terrain variables (MOLA slope/roughness, TES TI)".

### Task 4: Climate, solar and protection variables

**Files:** Create `data/prep/climate.py`, `data/prep/solar.py`, `data/prep/protection.py`,
`data/tests/test_climate_solar_protection.py`

**Interfaces:**
- Produces layers `dust_mean`, `dust_p95`, `storm_frac`, `insolation_wm2`, `dose_ugy_day`,
  `dose_out_of_envelope` (0/1), `crustal_b_nt`; functions
  `dose_at(z_m: np.ndarray, s: dict) -> tuple[np.ndarray, np.ndarray]` (dose, out_of_envelope),
  `daily_mean_insolation(lat_deg: np.ndarray, ls_deg: float, tau_vis: np.ndarray) -> np.ndarray`.

- [ ] **Step 1: Failing tests:** `test_dose_at_gale_equals_d0` (`dose_at(-4400)` → 267.17, not
  out-of-envelope); `test_dose_rises_with_elevation` (`dose_at(0) − dose_at(-4400)` ≈ +36.5 ± 1.0,
  flagged out-of-envelope since P(0) ≈ 559 Pa < 700); `test_insolation_polar_night` (lat −60°,
  Ls 90° → 0); `test_insolation_dust_attenuates` (τ 1.0 < τ 0.1 at the same lat/Ls);
  `test_storm_frac` (series [0.2, 0.6, 0.7, 0.1] with threshold 0.5 → 0.5).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
  - Climate: `xarray` over all 13 `dustscenario_MY*.nc` (extract `krigedcdod_v2.tar.gz` to
    `${AEGIS_ROOT}/out/tmp/montabone`), masked where `cdodrel` is NaN; drop MY24 sols with
    Ls ≤ 105 (synthetic MY25/26 mean, per the file's title attribute). Per cell: mean and 95th
    percentile of `cdodtot`; `storm_frac` = fraction of sols with **`cdod610`** above
    `storm_tau_ir` (spec rev 5 §3c); bilinear 3° → 1/16°. Write the input variable and threshold
    into each layer's COG tags. Native Mars rasters take `IAU_2015:49900` (traditional GIS axis
    order), never WGS84.
  - Solar: for each of the 669 sols use that sol's `Ls` from the file, declination
    `asin(sin 25.19° · sin Ls)`, heliocentric distance `1.52368·(1 − 0.0934²)/(1 + 0.0934·cos(Ls − 251°))`
    AU (Allison & McEwen 2000, Table 4), `solar_constant_wm2` at 1 AU, hourly zenith z,
    τ_vis = `ir_to_vis`·τ_IR clamped to [0.1, 6]. Global horizontal flux (direct + diffuse) per
    Appelbaum & Flood 1990 (NASA TM-103623) Eq. 17: `G_h = G_ob·cos z·f(z, τ, al)/(1 − al)`, with
    `f` the Eq. 18 polynomial and the 72 Table III coefficients copied from
    `D:\NASA - P11\orchestration\out\research-D-insolation.md` §1.2 into
    `engine/config/appelbaum_flood_1990.yaml`; z > 85° → 0; annual mean.
    Extra failing tests: `test_af_table_values` (f(0°, τ, 0.1) = 0.8485, 0.7275, 0.4566 ± 0.001
    for τ 0.3, 1, 3 — the source's Table I values 0.848, 0.728, 0.457);
    `test_af_monotonic` (f falls with z and with τ); `test_diffuse_exceeds_direct_when_dusty`
    (at τ 3, z 0: G_h > 5 × direct beam `G_ob·exp(−τ)`).
  - Protection: `dose_at` per spec §10 with `elevation_m`; Langlais: parse the `.sh.gz` (header
    line `2018 134`, then `n m g h`), `pyshtools.SHMagCoeffs.from_array(..., r0=3393.5e3)`,
    `expand(a=3393.5e3, lmax=134)` → |B| (nT), `warp_to_grid(..., "average")`.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5: Verify:** `dust_mean` values fall within 0.05–2.0 everywhere valid; `storm_frac` is
  highest in the southern mid-latitudes; `crustal_b_nt` is strongest over Terra Cimmeria/Sirenum
  (≈ −40°, 180° E); `insolation_wm2` peaks in the low southern latitudes (perihelion summer).
- [ ] **Step 6:** Commit — "data: dust, insolation, dose and crustal-field variables".

### Task 5: Water, shelter and science variables (zone values)

**Files:** Create `data/prep/zone.py`, `data/prep/water_science.py`, `data/tests/test_zone.py`

**Interfaces:**
- Produces: `disk_focal(a: np.ndarray, radius_km: float, op: str) -> np.ndarray` with
  `op in {"mean","max","count","nunique","frac"}` using true great-circle distance and longitude
  wrap; layers `ice_dist_km`, `cave_count_zone`, `unit_diversity_zone`; function `crism_zone(...)`
  (site-level, see Step 3).

- [ ] **Step 1: Failing tests:** `test_disk_wraps_seam` (single 1 at col 0 → `disk_focal(…,"max")`
  is 1 at col 5759 on the same row); `test_disk_radius_true_distance` (at lat 50° the disk spans
  more columns than at the equator by ≈ 1/cos 50°); `test_disk_nan_ignored` (NaN cells excluded
  from mean); `test_ice_distance` (one ice cell → distance at a cell 10 columns east on the
  equator ≈ 10·3.70 km ± 0.5).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. `disk_focal`: per row, precompute the column half-width for each row
  offset from the haversine radius at that latitude; roll along columns (wrap) — no cell-radius
  constant. Inputs: SWIM `SWIM4MIM_Ci_0_1.tif` (or `max(Ci_0_1, Ci_1_5)` when `ice_depth` is
  `"0_5m"`) ≥ `ice_ci_min` → ice mask; values ≤ 0 are "no ice", not NaN (the file holds no −30
  pixels; exact 0 = neutral evidence, dry-run D2) → exact great-circle nearest-ice distance with
  `scipy.spatial.cKDTree` on unit vectors (planar EDT gave 22,763 km in the dry-run); MGC³ CSV
  `miscellaneous/Mars_Cave_Catalog_shapefile.csv` (columns `longitude, latitude`) → point counts →
  `disk_focal("count")`; Tanaka `sim3292_database.zip` unit polygons → `gdal.Rasterize` on the grid →
  `disk_focal("nunique")`. CRISM is **not** a grid layer (tiles exist only near sites): implement
  `crism_zone(lat: float, lon_east: float, radius_km: float) -> dict[str, float]` returning, per
  band, the fraction of valid CRISM pixels within the disk above that band's cutoff, plus
  `crism_types` (bands with ≥ `crism_min_pixels` pixels above the cutoff) — reading each
  `crism_mrdr_su_bands/<band>/<tile>.f32` (float32, no scale/offset, key numbers #47–48)
  reshaped by its label `LINES × LINE_SAMPLES`, 65535 → NaN, |v| > `crism_abs_max` → NaN (log
  the share removed), georeferenced from the label's map projection keywords. Cutoff per band =
  median + `crism_mad_k`·MAD of that band pooled over all downloaded tiles, computed once and
  written to `out/crism_cutoffs.json`. Read the label-driven VRTs with
  `GDAL_VRT_RAWRASTERBAND_ALLOWED_SOURCE` set to the raw-data root (not `ALL`); label radii differ
  (3,379.7–3,396.2 km), so count pixels after warping to one Mars CRS; take tile bounds from the
  label's centre longitude and size (the index's west/east columns break at 180°); deduplicate
  overlapping tile edges. A disk touching a tile that was never downloaded returns NaN, not 0.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5: Verify:** `crism_zone(18.4, 77.5, 100)` (Jezero) has D2300 > 0 and
  MIN2295_2480 > 0 (known Fe/Mg clays and carbonates) and OLINDEX3 well below 1 (the fixed cutoff
  flagged 99.8 %); Deuteronilus (41° N, 23° E) `ice_dist_km` 80–100 km with
  the primary `0_1m` (and < 50 km on the `0_5m` sweep row; dry-run: 88 vs 2.8 km).
- [ ] **Step 6:** Commit — "data: zone values for ice, caves, geology and CRISM".

### Task 6: Vetoes with reasons

**Files:** Create `engine/screen/__init__.py`, `engine/screen/vetoes.py`, `engine/tests/test_vetoes.py`

**Interfaces:**
- Consumes: `read_layer`, `load_settings`.
- Produces: `RULES: list[Rule]` (`name`, `layer`, `op`, `setting_key`);
  `apply_vetoes(layers: dict[str, np.ndarray], s: dict) -> tuple[np.ndarray, np.ndarray]`
  (`passed` bool grid, `fail_bits` uint16 grid — bit i = RULES[i] failed);
  `reason_at(fail_bits_value: int, values: dict[str, float], s) -> str`
  (e.g. `"slope_p90_463m 9.1° > 8°; elevation 2310 m > 2000 m"`; `""` if none).

  Rules: latitude, elevation, slope_p90_463m, roughness. **No `shelter_space` rule** (spec rev 5
  §3c: at 3.7 km cells it vetoed 13 of 48 EZ cells on its own).

- [ ] **Step 1: Failing tests:** on a 3×3 synthetic stack: `test_latitude_rule` (|lat| 51° fails,
  49° passes); `test_elevation_rule`; `test_no_neighbour_rule` (centre passes slope itself while a
  neighbour fails slope → centre passes); `test_reason_names_every_rule` (two failed
  rules → both names and both values in the string); `test_nan_slope_fails_closed`
  (NaN slope → fails with reason `"slope_p90_463m no_data"`).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement (vectorised).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5: Verify:** run on real layers; Olympus Mons summit and Valles Marineris walls fail;
  print the pass rate within ±50° (dry-run without `shelter_space`: 68.4 %).
- [ ] **Step 6:** Commit — "engine: regional vetoes with named reasons".

### Task 7: Percentile normalisation

**Files:** Create `engine/score/__init__.py`, `engine/score/normalise.py`, `engine/tests/test_normalise.py`

**Interfaces:**
- Produces: `VARIABLES: dict[str, VarSpec]` (`layer`, `group`, `higher_is_better`, `axis`
  ∈ {"survivability","science"}); `percentile(values: np.ndarray, valid: np.ndarray,
  higher_is_better: bool) -> np.ndarray` (float32 in [0,1], NaN outside `valid` or where value NaN).

  `VARIABLES` (group → variables, ↓ = lower better): **terrain** slope_p90_deg↓, roughness_m↓,
  elevation_m↓, ti_dev↓ · **climate** dust_mean↓, storm_frac↓ (`dust_p95` is produced by Task 4
  but goes to `evidence` only: one variable per mechanism, spec rev 5 §3c) · **solar**
  insolation_wm2↑ · **protection** dose_ugy_day↓, crustal_b_nt↑ · **water_shelter**
  ice_dist_km↓, cave_count_zone↑ — all axis survivability; **science** unit_diversity_zone↑
  (grid and shortlist), crism_types↑ (shortlist only, from `crism_zone`) — axis science. Layer key
  for `sites.json` (spec rev 4): `layers.science` holds the science score only; water_shelter
  variables (`ice_dist_km`, `cave_count_zone`) are reported in `evidence` as their own fields.

- [ ] **Step 1: Failing tests:** `test_percentile_order` ([1,2,3] higher-better → [0, 0.5, 1]);
  `test_lower_is_better_flips`; `test_ties_get_mean_rank` ([5,5,5] → [0.5,0.5,0.5]);
  `test_all_nan_returns_nan` (no crash); `test_excludes_invalid` (vetoed cells NaN and do not shift
  others' ranks).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement with `scipy.stats.rankdata(method="average")`
  on valid finite values, `(rank − 1)/(n − 1)`, n = 1 → 0.5.
- [ ] **Step 4:** Run → PASS. **Step 5:** Commit — "engine: percentile normalisation".

### Task 8: Monte Carlo scoring

**Files:** Create `engine/score/montecarlo.py`, `engine/tests/test_montecarlo.py`

**Interfaces:**
- Consumes: `VARIABLES`, `percentile`.
- Produces: `McResult` dataclass (`mean_pct_rank`, `p_top_k`, `median_rank`, `rank_p5`,
  `rank_p95`, `mean_score` — each `np.ndarray` over items); `run_mc(pcts: dict[str, np.ndarray],
  axis: str, n_runs: int, top_k: int, seed: int) -> McResult` where each array is 1-D over items
  (cells or sites) and NaN variables are dropped per item with weights renormalised.

- [ ] **Step 1: Failing tests:** `test_dominant_item_ranks_first` (item better on every variable →
  `mean_pct_rank` 100, `p_top_k` 1.0); `test_symmetric_items_tie` (two mirror-image items →
  equal `mean_pct_rank` within 1.0 over 5,000 runs); `test_reproducible_seed`;
  `test_nan_variable_renormalises` (item missing one variable still scored, not 0);
  `test_convergence` (5,000 vs 10,000 runs agree within `mc_tolerance`);
  `test_convergence_grid` (`mc_runs_grid`/2 and `mc_runs_grid` runs with different seeds on a
  100,000-cell sample; per-cell standard error of the full-count mean = |Δ|/√3; its p99 ≤
  `mc_tolerance_grid`, spec rev 5 §3c — dry-run at 1,000 runs: 1.49 with three climate
  variables, 1.60 with two; 1,500 runs expected ≈ 1.31).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement: per run draw group weights `Dirichlet(1,…,1)` over the axis's
  groups and variable weights `Dirichlet(1,…,1)` within each group; score = Σ w·group × 100;
  rank items (1 = best); `mean_pct_rank = 100·(1 − mean((rank − 1)/(n − 1)))`. Batch runs in
  chunks of 50 to bound memory; for the grid (~11 M cells, ~3 M valid) use float32 and
  `np.argpartition` for top-k.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5: Verify timing:** `mc_runs_grid` (1,500) grid runs on the real valid cells finish in
  < 60 min on this machine (dry-run: 1,000 runs took 31 min on 6.3 M cells → ~46 min expected); if not,
  record the measured time and use `mc_runs_grid` = the largest count that
  passes `test_convergence` against 1,000 on a 100,000-cell sample.
- [ ] **Step 6:** Commit — "engine: Monte Carlo survivability and science scoring".

### Task 9: Candidate extraction

**Files:** Create `engine/sites/__init__.py`, `engine/sites/candidates.py`, `engine/tests/test_candidates.py`

**Interfaces:**
- Produces: `haversine_km(lat1, lon1, lat2, lon2) -> float | np.ndarray` (R = 3389.5 km);
  `extract_candidates(score: np.ndarray, passed: np.ndarray, min_sep_km: float, cap: int)
  -> list[tuple[int, int]]` (greedy: highest score first, skip any within `min_sep_km` of a kept one).

- [ ] **Step 1: Failing tests:** `test_separation` (two peaks 50 km apart → one kept with
  min_sep 100); `test_separation_across_seam` (peaks at 359.9° and 0.1° E on the equator are
  ~12 km apart → one kept); `test_cap`; `test_only_passed_cells`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit — "engine: candidate extraction".

### Task 10: Known sites

**Files:** Create `data/known_sites.csv` (copy of `D:\NASA - P11\staging\known_sites.csv`),
`engine/sites/known.py`, `engine/tests/test_known.py`

**Interfaces:**
- Produces: `KnownSite` dataclass (`site_id`, `name`, `kind` ∈ {"ez","landed"}, `lat`, `lon_east`,
  `frame`, `precision_deg`, `source_url`, `status`); `load_known_sites(path: Path) -> list[KnownSite]`;
  `site_id` = `"ez-"` / `"landed-"` + slug of name.

- [ ] **Step 1: Failing tests:** `test_counts` (49 ez + 11 landed); `test_lon_range` (all 0–360);
  `test_every_row_has_source`; `test_ids_unique`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement (`csv.DictReader`). **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit — "data: cited known-site list (49 EZs, 11 landed)".

### Task 11: Shortlist reachability

**Files:** Create `engine/sites/reach.py`, `engine/tests/test_reach.py`

**Interfaces:**
- Produces: `reachable_share(passable: np.ndarray, r: int, c: int, radius_km: float) -> float`
  (share of the disk's cells reachable from the centre through passable cells, 8-connected,
  `skimage.graph.MCP_Geometric` on a window extracted with column wrap).
  Passable = `slope_p90_deg ≤ rover_slope_max_deg` (25°, LRV precedent, #16).

- [ ] **Step 1: Failing tests:** `test_open_plain_is_one`; `test_wall_halves_zone`
  (impassable column through the centre's east side → share ≈ 0.5 ± 0.05);
  `test_window_wraps_seam` (centre at col 2 reaches cells at col 5758).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit — "engine: zone reachability for shortlisted sites".

### Task 12: Shortlist scoring, validation and `sites.json`

**Files:** Create `engine/sites/build.py`, `engine/sites/validate.py`, `engine/sites/write.py`,
`engine/run_screen.py`, `engine/tests/test_sites_json.py`, `engine/tests/test_validate.py`

**Interfaces:**
- Consumes: everything above.
- Produces: `build_sites(...) -> list[dict]` (one dict per site in contract shape);
  `validate(sites: list[dict], grid_pct: np.ndarray, passed: np.ndarray) -> ValidationReport`
  (`ez_median_pct: float`, `ez_above_median: bool`, `ez_auc: float`,
  `ez_recall_top_k: dict[str, float]` (keys `"5"`, `"10"`, `"20"` %), `ez_auc_matched: float`
  (AUC against **all** cells in the EZ's latitude × elevation bin, `validation_match_bins`, each
  EZ weighted equally — no sampling), `ez_auc_ci95`, `ez_auc_matched_ci95: tuple[float, float]`
  (bootstrap over EZs, 5,000 draws), `jezero_vetoed: bool`, `gale_vetoed: bool`,
  `landed_checked: list[str]`, `failures: list[str]`).
  **Validation unit = zone (spec rev 5 §3c):** each EZ cell and each control cell takes the best
  grid score among passing cells within `validation_zone_radius_cells` (disk, longitude wrapped;
  0 if none). EZ cells are deduplicated (two Gale rows share a cell → 48). Controls = every ±50°
  cell. Landed points outside the grid (Phoenix, 68° N) → `"outside_grid"`, skipped; `write_sites_json(sites, path) -> None`;
  `main()` in `engine/run_screen.py` writes `${AEGIS_ROOT}/out/sites.json` and
  `${AEGIS_ROOT}/out/validation.json`; `validation.json` also carries `layer_correlations`
  (Spearman matrix of the five layer values over veto-passing cells — spec §5 requires it reported,
  not hidden).

  Per site: `score` = survivability `mean_pct_rank` (10,000 runs) ranked **among the shortlist**
  (spec rev 4 §7); `layers.<key>` = equal-weight mean of that layer's variable percentiles × 100;
  `layers.science` = science-axis `mean_pct_rank` only; `evidence` = `p_top_k`, `median_rank`,
  `rank_p5`, `rank_p95`, `science_rank`, `ice_dist_km`, `cave_count_zone`, `dust_p95`,
  `raw` (variable → value + unit + source id), `dose_out_of_envelope`, `reachable_share`,
  `kind` (new/ez/landed), `frame`, `precision_deg`, `pareto` (true if on the
  survivability × science front). Vetoed sites: `vetoed: true`, `score: 0`, `veto_reason` from
  `reason_at`, excluded from ranking. Landed sites: `evidence.validation_only: true`.

- [ ] **Step 1: Failing tests:** `test_schema_exact` (every site has exactly the six contract keys,
  `layers` exactly the five names, `score` in 0–100, types as in `AGENTS.md`);
  `test_vetoed_site_has_reason_and_zero`; `test_validation_flags_low_ez` (synthetic: EZs at the
  bottom → `ez_above_median` False and a message in `failures`); `test_auc_perfect_and_random`
  (EZs on the top cells → `ez_auc` 1.0; EZs on random cells → ≈ 0.5 ± 0.05);
  `test_auc_matched_removes_filter_effect` (synthetic grid where score depends only on latitude
  and EZs sit at low latitude → `ez_auc` high, `ez_auc_matched` ≈ 0.5);
  `test_science_key_excludes_water_shelter` (`ice_dist_km`, `cave_count_zone` in `evidence`, not
  in `layers.science`); `test_landed_checked_within_precision`
  (a landed point is "not vetoed" if the nearest edge of any passed cell lies within
  `precision_deg` of it; its own passing cell is distance 0); `test_zone_unit_keeps_vetoed_ez`
  (EZ centre vetoed, passing neighbour 2 cells away → EZ counted with the neighbour's score);
  `test_outside_grid_skipped` (lat 68° → `"outside_grid"`, no IndexError).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Thin slice first:** run `python -m engine.run_screen --layers terrain` (only
  terrain variables) on the **global grid** plus the 60 known sites (validation needs all
  veto-passing cells) and check `validation.json`; then the full run.
  Between candidate extraction and shortlist scoring, `run_screen` writes
  `${AEGIS_ROOT}/out/candidates.csv` (`name, lat, lon_east`) and stops; fetch their CRISM tiles with
  `python -I "D:/NASA - P11/tools/fetch/crism_bands.py" --sites "${AEGIS_ROOT}/out/candidates.csv"`,
  then rerun with `--resume-shortlist`. Without a connection, run on with CRISM NaN for new
  candidates (cut-order item 10) and say so in `validation.json`.
- [ ] **Step 6: Verify:** `validation.json` → `ez_above_median: true`, `ez_auc` and
  `ez_auc_matched` at or above the targets written in settings before any scoring code
  (`validation_auc_min`, `validation_auc_matched_min`), Jezero and Gale not vetoed.
  If not, stop and report to Devang with the failing variables — the model is wrong, not NASA.
  Dry-run reference (27/10, `D:\NASA - P11\dryrun\PROBLEMS.md`): plain AUC 0.674 (95 % CI
  0.611–0.734) with the rev 5 model, matched AUC 0.662 passing; the gap is the dust variables.
  **Devang accepted this miss (27/10):** if the build reproduces it (plain AUC below 0.70 with
  0.70 inside its interval, matched AUC ≥ 0.60), record it in `validation.json` `failures` with
  the interval and continue; stop only for a result outside that, or a matched-AUC fail. Do not
  change weights or variables to meet the target.
  Open `sites.json` and confirm a vetoed site's reason reads correctly.
- [ ] **Step 7:** Commit — "engine: shortlist scoring, validation and sites.json".

### Task 13: Sensitivity sweep

**Files:** Create `engine/score/sweep.py`, `engine/tests/test_sweep.py`

**Interfaces:**
- Produces: `sweep(param: str, values: list[float]) -> SweepReport` (`param`, `values`,
  `top_k_sets: list[list[str]]`, `jaccard_vs_base: list[float]`, `insensitive: bool` = all
  Jaccard ≥ 0.8); `main()` writes `${AEGIS_ROOT}/out/sweep.json` for `slope_p90_max_deg`
  [6, 7, 8, 9, 10, 11, 12], `roughness_max_m` [15, 20, 25, 35, 50], `min_separation_km`
  [75, 100, 150], `ti_optimum_tiu` [150, 300, 600], `crism_mad_k` [2, 3, 4]
  (science axis and Pareto front only; survivability unaffected), `ice_depth` ["0_1m", "0_5m"]
  (survivability; dry-run top-10 Jaccard 0.54). For veto parameters, also recompute grid
  percentiles and scores on the validation path so `ez_passing_count` and the AUC per value are
  real (the dry-run reused the slope-8° scores, so newly passing cells were NaN and the count
  stuck at 32).

- [ ] **Step 1: Failing test:** `test_insensitive_when_topk_unchanged` (a stub scorer returning the
  same top-k for every value → `insensitive` True, all Jaccard 1.0).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement (re-run vetoes + shortlist MC per value; the
  grid is not recomputed, so the shortlist is fixed and the sweep cannot surface new candidates —
  state this in `sweep.json` and on the page). **Step 4:** Run → PASS.
- [ ] **Step 5: Verify:** `sweep.json` written; each `team_assumption` in the settings file gets
  "insensitive" or both answers recorded for the project page.
- [ ] **Step 6:** Commit — "engine: sensitivity sweep"; open the PR `data/discovery-scoring` → `main`
  with `validation.json` and `sweep.json` summaries in the description.
