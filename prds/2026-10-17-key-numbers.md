# Key-numbers register — Sol 48 / AEGIS (data + engine)

Owner: Devang. Created 17/10/2026 with spec rev 3 (`2026-10-06-data-engine-design.md`).

Only numbers that drive a veto, a cost, a limit or a model enter this file. Each one was checked
against its primary source on 17/10/2026: **coord** = checked by the coordinating agent in the
source text; **audit A/B/C** = confirmed by an independent citation audit
(`D:\NASA - P11\orchestration\out\audit-{A,B,C}.md`). Anything not listed here is
`team_assumption` in the settings file and goes through the sensitivity sweep (spec §15).

## Site and landing

| # | Quantity | Value | Source (page) | Check |
|---|---|---|---|---|
| 1 | Exploration Zone radius | ~100 km from landing site | Bussey & Hoffman 2015, NTRS 20150013826 (abstract) | coord (06/10) |
| 2 | EZ latitude band | ±50° | Bussey & Hoffman 2016, NTRS 20160001040, p. 7 | coord |
| 3 | EZ maximum elevation | < +2 km (MOLA reference) | NTRS 20160001040, p. 7 | coord |
| 4 | EZ level area | ~25 km², slopes < ~10° (area criterion, not a 463 m p90) | NTRS 20160001040, p. 7 | coord |
| 5 | Pad slope | < 30° at 2–5 m baseline | Golombek et al. 2012, Space Sci. Rev. 170:641, p. 642 + Table 3 | coord + audit A |
| 6 | Pad rock abundance | < 8 % | Golombek et al. 2012, Table 3 (p. 647), p. 691 | coord + audit A |
| 7 | Rock hazard | P(rock > 0.55 m in 4 m²) < 0.5 % | Golombek et al. 2012, p. 650 | audit A |
| 8 | MSL elevation (robotic precedent, not our veto) | < −1 km MOLA | Golombek et al. 2012, p. 642 | audit A |

## Crew, EVA and walking

| # | Quantity | Value | Source (page) | Check |
|---|---|---|---|---|
| 9 | Total time in suit | ≤ 14 h (incl. prebreathe, checkout, EVA, repress) | NASA-STD-3001 Vol. 2 Rev. C, PDF p. 205 | coord + audit B |
| 10 | EVA duration | up to 8 h (6 ± 2 h) | xEVA ConOps, NTRS 20200001071, PDF p. 6 | audit B |
| 11 | Walking slope limit | ≤ 20° | xEVA ConOps, NTRS 20200001071, PDF p. 6 | audit B |
| 12 | Walk-back distance (nominal cache leg) | ~15 km | DRA 5.0, NASA/SP-2009-566, printed p. 6 (PDF p. 20) | coord + audit B |
| 13 | Apollo 17 LRV walk-back limit (precedent) | 9.4 km | Apollo 17 press kit, NTRS 20090012049, p. 113 | coord + audit B |
| 14 | Walking speed model | W = 6·exp(−3.5·\|S + 0.05\|) km/h | Tobler 1993, TR 93-1, Fig. II (PDF p. 4) | audit B — **`team_assumption` for Mars/suit** |

## Rover

| # | Quantity | Value | Source (page) | Check |
|---|---|---|---|---|
| 15 | Power baseline | solar array + battery; daylight-only ops 6–8 h | Baird et al. 2003, NTRS 20100036509, p. 1 | coord (06/10) + audit B |
| 16 | LRV limits (precedent) | 25° moving slope, 0.30 m step, 16 km/h | Apollo 17 press kit, NTRS 20090012049 | audit B |
| 17 | LRV battery (precedent) | 2 × 36 V × 121 Ah silver-zinc ≈ 8.7 kWh | NASA NSSDC Apollo LRV page | audit B |
| 18 | Solar-array dust loss | ~0.2 %/sol (MER, Pathfinder) | DRA 5.0, printed p. 61 | audit B |

Not found in a primary source (→ `team_assumption`, swept): rover Wh/km by slope/terrain, modern
battery capacity and array area, pressurized-rover specs, Mars-gravity suit metabolic cost.

## Radiation and atmosphere

| # | Quantity | Value | Source (page) | Check |
|---|---|---|---|---|
| 19 | Dose–pressure coefficient | κ_E = −0.13 ± 0.02 µGy/day/Pa (valid ~700–950 Pa) | Guo et al. 2015, ApJ 810:24, §3 | audit C |
| 20 | Gale reference pressure | P₀ = 840 Pa | Guo et al. 2015, §3.1 | audit C |
| 21 | Gale baseline dose (detector E) | D₀ = 267.17 ± 16.29 µGy/day | Guo et al. 2015, §3.2 | audit C |
| 22 | Gale elevation | z ≈ −4.4 km MOLA | Guo et al. 2015 / MSL | audit C |
| 23 | Scale height | H ≈ 10.8 km | **computed**: RT/(Mg), T ≈ 210 K, M = 43.34 g/mol, g = 3.72 m/s² | audit C (arithmetic) |
| 24 | RAD record | 24/10/2016 – 14/09/2024, sol 1500–4305 | Zenodo 20536564 file contents | coord |
| 25 | OMNI daily sunspot number | word 40, columns 222–225 | SPDF `omni2.text` + live `omni_01_av.dat` | coord + audit C |
| 26 | OMNI F10.7 | word 51, columns 299–304 | same | coord + audit C |
| 27 | Solar-cycle forecast | NOAA SWPC `predicted-solar-cycle.json`; NASA MSFC frozen since 23/03/2017 | solarscience.msfc.nasa.gov/predict.shtml | coord (MSFC); SWPC endpoint still to fetch with a browser User-Agent |

## Data products

| # | Quantity | Value | Source | Check |
|---|---|---|---|---|
| 28 | TES thermal inertia valid range | 5–5000 tiu (0 = unmapped) | Putzig & Mellon 2007, PDS MGST_9001 | coord |
| 29 | CRISM MRDR coverage | 1,764 tiles × 4 products | PDS MROCR_3201 `index.tab` | coord |
| 30 | CRISM SU tile layout | 60 float32 bands, band-sequential, missing = 65535 | tile label T1390_MRRSU_30N058_0327_4.LBL | coord (byte-range read matched GDAL) |

## Derived

| # | Quantity | Value | Basis |
|---|---|---|---|
| 31 | Astronaut–rover line-of-sight on flat ground | ≈ 8 km (3 m mast, 2 m astronaut) | d ≈ √(2Rh₁) + √(2Rh₂), R = 3,389.5 km |

## Insolation (added 18/10/2026; research D, audit D)

| # | Quantity | Value | Source (page) | Check |
|---|---|---|---|---|
| 32 | Mars obliquity | 25.1919° (+0.0126° T) | Allison & McEwen 2000, Planet. Space Sci. 48:215, Table 4 (NTRS 20000097895 PDF p. 26; journal pp. 226–227) | audit D |
| 33 | Orbital eccentricity | 0.09340 | same, Table 4 | audit D |
| 34 | Semi-major axis | 1.52368 AU | same, Table 4 | audit D |
| 35 | Ls of perihelion | 250.999° | same, Table 4 | audit D |
| 36 | Dust IR absorption (9.3 µm) → visible extinction | × 2.6 (= 1.3 × 2.0) | Montabone et al. 2015, Icarus 251:65, §2.2 | audit D |
| 37 | Solar constant used by the flux model | 1371 W/m² at 1 AU | Appelbaum & Flood 1990, NASA TM-103623 (NTRS 19910005804), p. 4, Eq. 1 | audit D |
| 38 | Global horizontal flux | G_h = G_ob·cos z·f(z,τ,al)/(1 − al) | same, Eq. 17 | audit D |
| 39 | Net flux polynomial f | Eq. 18, 72 coefficients (Table III, p. 14); valid τ 0.1–6, z 0–85°, al 0.1–0.4; mean error 0.7 % (max ~7 % at z ≥ 80°, τ > 5) | same, p. 7 + Table III | audit D (20 coefficients spot-checked) + coord (polynomial reproduces Table I(a) f(0°, τ 0.3/1/3, al 0.1) = 0.848/0.728/0.457) |

## Pad rocks (added 18/10/2026; research E, audit E)

| # | Quantity | Value | Source (page) | Check |
|---|---|---|---|---|
| 40 | HiRISE rock size fully resolved | ≥ 1.5 m diameter | Golombek et al. 2012, §9.4.1, p. 689 | audit E |
| 41 | Rock count ↔ CFA class | ~5 % CFA: 0–3 rocks per 150 m tile; < 10 %: 4–8 per tile (4–56 of 1.5–2.25 m per 450 m bin) | Golombek et al. 2012, Table 14, p. 690 | audit E |
| 42 | Rock size-frequency model | F_k(D) = k·exp(−q(k)·D), q(k) = 1.79 + 0.152/k | Golombek & Rapp 1997, JGR 102(E2):4117 (body text; constants quoted in Golombek et al. LPSC 2003 abs. 1778) | audit E |
| 43 | HiRISE ellipse mean rock abundance, MSL finalists | Eberswalde 6.6 / 5.4 %, Gale 5.8 / 3.9 %, Holden 5.0 / 0.3 %, Mawrth 5.6 / 3.3 % (method 1 / method 2) | Golombek et al. 2012, §9.4.3, p. 691 | audit E |
| 44 | Thermal rock abundance at the same sites | TES 45 / 19 / 35 / 27 %; IRTM 10 / 10 / 11 / 14 % — outcrop reads as rock; not used as a veto | Golombek et al. 2012, §9.4.4, p. 691 | audit E |

Note on #6/#7: Table 3 prints "at least one ≤0.55 m high rock" — a typesetting inversion; §2.4
(p. 650, "taller than 0.55 m") and §9.4.4 (p. 691) give the intended meaning (audit E).

## Solar-cycle forecast (added 18/10/2026)

| # | Quantity | Value | Source | Check |
|---|---|---|---|---|
| 45 | SWPC prediction fields | monthly `time-tag` (YYYY-MM); `predicted_ssn`, `predicted_f10.7`; bands `low75 < low < low25 < predicted < high25 < high < high75` for both `_ssn` and `_f10.7` (ordering as observed in the values, not documented) | services.swpc.noaa.gov/json/solar-cycle/predicted-solar-cycle.json | coord (fetched 18/10: 57 rows, 2026-04 → 2030-12) |
| 46 | Forecast horizon | ends **2030-12** | same | coord |

## CRISM and ML (added 18/10/2026; research F)

| # | Quantity | Value | Source | Check |
|---|---|---|---|---|
| 47 | MRDR SU storage | `PC_REAL` 32-bit, 60 bands, `BAND_SEQUENTIAL`, `MISSING_CONSTANT` 65535, no scale/offset | tile label `t0273_mrrsu_50s190_0327_4.lbl` | coord (read locally 18/10) |
| 48 | SU band numbers (1-based) | OLINDEX3 16, BD1900_2 28, MIN2250 39, D2300 42, SINDEX2 44, MIN2295_2480 46 | same label, `BAND_NAME` | coord |
| 49 | CRISM detection thresholds | **none published** — Viviano-Beck et al. 2014 (JGR Planets 119:1403, doi 10.1002/2014JE004627) gives formulas and browse display stretches only | research F | research F (paraphrase; thresholds are therefore `team_assumption`) |
| 50 | PU learning | SCAR assumption p(s=1\|x,y=1) = p(s=1\|y=1) = c; c estimated by e₁ = mean g(x) over held-out labelled positives | Elkan & Noto 2008, KDD '08 pp. 213–220, doi 10.1145/1401890.1401920, §2 p. 214 | research F (verbatim quotes) |

**Not entered (audit E):** Jezero "< 5 %" ellipse rock abundance — NOT-FOUND in any primary
source; Golombek et al. 2012 Mars Journal 7:1–22 — UNREACHABLE. Audit E's own "Jezero thermal rock
abundance 12–18 %" cites atmospheric papers and is not used.

## Wave R research (added 01/11/2026)

Reports `D:\NASA - P11\orchestration\out\research-R{2,3,4,5,6,8,10}-*.md`; each checked by an independent
citation audit (`audit-R*.md`, same folder). **audit Rn** = confirmed there; the audit's must-fix corrections
(values, page numbers, titles) are already applied below. Lunar, Earth and robotic values are precedents and stay
`team_assumption` when used for Mars crews.

### Rover imagery and positions (R2)

| # | Quantity | Value | Source | Check |
|---|---|---|---|---|
| 51 | Raw-image feed | `https://mars.nasa.gov/rss/api/?feed=raw_images&category={mars2020\|msl}&feedtype=json`; no key; no published quota; fields include sol, site, drive, credit | JPL raw-image API (requests 01/11/2026) | coord re-test + audit R2 |
| 52 | Rover positions | M2020: PDS PLACES `best_interp.csv` (pds-geosciences.wustl.edu, `mars2020_rover_places/data_localizations/`); MSL: PDS PLACES `localized_interp.csv` (planetarydata.jpl.nasa.gov, `msl_places/data_localizations/`); M2020 rows carry planetocentric **and** planetodetic latitude | PDS PLACES bundles + SIS | audit R2 |
| 53 | Image ↔ position join | mission + `sol` + `site` + `drive` | PLACES SIS; raw-image API fields | audit R2 |
| 54 | MMGIS `*_waypoints_current.json` | **one feature = latest rover position only**, not a traverse; traverses come from PLACES | mars.nasa.gov/mmgis-maps (M20, MSL) | coord re-test + audit R2 |
| 55 | Raw-image use | "Raw images from NASA are not copyrighted." | NASA Raw Images FAQ | coord + audit R2 |

### Rocks (R3)

| # | Quantity | Value | Source | Check |
|---|---|---|---|---|
| 56 | Gale ellipse HiRISE rock abundance | mean 5.8 ± 1.4 %, max 15 % (second fit 3.9 ± 3.0 %); 450 m cells sampled every 150 m | Golombek et al. 2012, Table 13 p. 683; §9.4.3 p. 691; Fig. 9 p. 690 | audit R3 |
| 57 | MSL as-flown EDL terrain constraints | slope < 2° at 2–10 km; < 15° at 2–5 m; rocks < 0.55 m — robotic precedent. **Conflicts with #5 (< 30° at 2–5 m): resolve before either is used as a pad veto** | Mars 2020 SDT report, Table 8-1, p. 116 | audit R3 |
| 58 | Shadow-based rock detection (MBARS) | HiRISE ≤ ~25 cm/px; boulders > 1.5 m cast detectable shadows at most incidence angles; 90 % / 76 % detection in two test images; manual calibration band 1.5–2.5 m | Hood et al. 2022 (MBARS), §2.1, §4.2, §4; code DOI 10.5281/zenodo.6902208 | audit R3 |
| 59 | Suited-crew rock/obstacle threshold | **NOT FOUND** → `team_assumption` | NASA spacesuit standards searched | audit R3 |

### Suit walking (R4)

| # | Quantity | Value | Source | Check |
|---|---|---|---|---|
| 60 | Mars suited signed-slope walking law; EVA work-rate cap | **NOT FOUND** — NASA-STD-3001 Vol. 2 Rev. F requires metabolic rates be measured/displayed, gives no numeric ceiling ([V2 11037], PDF p. 236) | research R4 | audit R4 |
| 61 | Apollo/analog level walking | 3.0 km/h mean speed; 15.4 mL/kg/min (359.4 kcal/h) — lunar | Chappell et al., NASA/TM-2010-216138, Table 4, printed p. 13 | audit R4 |
| 62 | Apollo 15 short-distance speeds | 1.1, 1.6, 2.2 km/h — lunar | NASA ALSJ "Lunar Gaits" (Apollo 15 section) | audit R4 |
| 63 | Suited uphill metabolic spread (weight conditions) | 8.7 mL/kg/min at 20 % grade, 17.0 at 30 %; walking at PTS − 0.7 m/s, 3 min trials | Norcross et al., NASA/TP-2010-216125, §3.2.3 printed p. 37; §2.3.1 printed p. 5 | audit R4 |
| 64 | Crew aerobic fitness (not an EVA limit) | VO₂max ≥ 36.5 mL/kg/min | NASA-STD-3001 Vol. 1 Rev. C [V1 4002], PDF p. 33 | audit R4 |
| 65 | Earth signed-slope cost shape (unsuited) | Minetti 2002 polynomial; fit gives 2.50 J/kg/m on the flat vs measured mean 1.64 ± 0.50 — **document the offset if the curve is used** | Minetti et al., J Appl Physiol 93:1039, Fig. 1 p. 1041; Table 2 p. 1042 | audit R4 |

### Rover (R5)

| # | Quantity | Value | Source | Check |
|---|---|---|---|---|
| 66 | LRV drive energy (drive-only) | 1.9 / 2.1 / 1.64 Ah/km (Apollo 15 / 16 / 17) ≈ 68 / 76 / 59 Wh/km at 36 V nominal. **Not** total Ah ÷ km (1.86 / 3.32 / 2.17 — includes auxiliary loads) | NASA TM X-68725, Table 4-IX, printed p. 4-102 | audit R5 |
| 67 | LRV traverses | A15 27.9 km, 52.0 Ah, 9.2 km/h; A16 26.7 km, 88.7 Ah, 7.7 km/h; A17 33.8 km, 73.4 Ah, 7.6 km/h | same | audit R5 |
| 68 | LRV maximum speeds reached | 13 km/h (Apollo 15), 17 km/h (Apollo 16). A 16 km/h cap is a **design choice** (`team_assumption`), not a record | Apollo 17 Press Kit, printed p. 68 (PDF p. 112) | audit R5 |
| 69 | LRV limits | 25° up/down slope; 0.305 m step; walk-back limit ~9.4 km; battery 2 × 36 V × 121 Ah ≈ 8.7 kWh (NSSDC) | Apollo 17 Press Kit printed p. 69 (PDF p. 113); NSSDC LRV page | audit R5 |
| 70 | Mars DRA walk-back distance | ~15 km radial | NASA/SP-2009-566, printed p. 6 | audit R5 |
| 71 | Charging allowance for unpressurised rovers | ~1.5 kWe (with misc. loads) | NASA/SP-2009-566 Addendum, §3.7.2, printed p. 120 | audit R5 |
| 72 | Mars crew-rover range per sol, Wh/km on flat/slope, array and battery size | **NOT FOUND** → `team_assumption` | DRA 5.0 + Addendum; Baird et al. 2003 | audit R5 |
| 73 | Rover resistance model terms | rolling (internal/external), grade, obstacle, acceleration | Darnell & Wessel, NASA TN D-7462, Tables IX and X, printed pp. 36–37 | audit R5 |
| 74 | Robotic precedent only | Curiosity top speed 4 cm/s on flat hard ground; Perseverance drivers avoid tilt > 30°, designed not to tip up to 45° | NASA Curiosity / Perseverance pages | audit R5 |

### Conditions and radiation (R6)

| # | Quantity | Value | Source | Check |
|---|---|---|---|---|
| 75 | Gale surface dose, recent | PDS MSL RAD RDR, one ASCII product per sol; `DOSIMETRY_TOTAL_DOSE_E` (and B) absorbed dose rate in **µGy/h** — absorbed, not effective dose; archive starts 20/11/2011; catalogue to 22/03/2026, directory to **Sol 4,843** (listing 29/07/2026) | PDS `MSL-M-RAD-3-RDR-V1.0`; RAD RDR SIS | audit R6 + audit R10 |
| 76 | Gale dose reference (historical) | 0.21 ± 0.05 mGy/sol absorbed; 0.66 ± 0.10 mSv/sol dose equivalent (~300 sols near solar-cycle-24 maximum) | Kim et al. 2014, "Comparison of Martian surface ionizing radiation measurements from MSL-RAD with Badhwar-O'Neill 2011/HZETRN model calculations", JGR Planets 119(6):1311–1321, doi 10.1002/2013JE004549, Fig. 8 | audit R6 |
| 77 | Crew dose limits (not Mars-specific alarms) | career < 600 mSv [V1 4030] PDF p. 40; design-reference SPE 250 mSv [V1 4031] PDF p. 42 | NASA-STD-3001 Vol. 1 Rev. C | audit R6 |
| 78 | DONKI API | registered key 1,000 requests/h; DEMO_KEY 30/h and 50/day per IP; research/prototype quality, no SLA found; returned 503/429 on 01/11 | api.nasa.gov authentication page; CCMC DONKI | audit R6 |
| 79 | Surface-weather archive ends | MEDA ATS index Sol 1619 (09/09/2025); REMS 07/08/2012–31/07/2019; MCS DDR to 31/07/2025; InSight weather API last updated 30/03/2021 | PDS / NMSU indexes; api.nasa.gov | audit R6 |
| 80 | Operational Mars dust forecast | **NOT FOUND** (NASA, PDS, CCMC checked) — dust stays climatology, never called a forecast | research R6 | audit R6 |

### Landed sites — one planetocentric frame (R8)

East longitude 0–360°. Replaces the mixed-frame rows flagged by audit A. Frame wording as the source states it.

| # | Site | Lat (pc) | Lon (E) | Precision | Source; note | Check |
|---|---|---|---|---|---|---|
| 81a | Viking 1 | 22.27 | 312.05 | 0.01° | NASA NSSDCA | audit R8 |
| 81b | Viking 2 | 47.64 | 134.29 | 0.01° | NASA NSSDCA | audit R8 |
| 81c | Mars 3 | −45.0 | 202.0 | 1° | NASA SP-4524 (45° S, 158° W); frame unstated → planetocentric `team_assumption` | audit R8 |
| 81d | Pathfinder | 19.17 | 326.79 | 0.01° | USGS map-tie (PIA01124: 19.17° N, 33.21° W) for cartography. The TM radiometric fix 19.07 / 326.48 (NASA/TM-20260002020, physical PDF p. 17) is an inertial "declination" solution — not used | audit R8 |
| 81e | Spirit | −14.5692 | 175.4729 | 0.0001° | WUSTL Analyst's Notebook; MOLA IAU 2000 | audit R8 |
| 81f | Opportunity | −1.9462 | 354.4734 | 0.0001° | same | audit R8 |
| 81g | Phoenix | 68.2188 | 234.2508 | 0.0001° | same; IAU 2000 areocentric | audit R8 |
| 81h | Curiosity | −4.5896 | 137.4417 | 0.0001° | NAIF/MEX planetodetic −4.643851° converted (a = 3396.19, b = 3376.20 km); matches PDS PLACES −4.5895° | audit R8 |
| 81i | InSight | 4.50238 | 135.62343 | ±0.0005° (3σ) | InSight landing-site paper, Table 5 | audit R8 |
| 81j | Perseverance | **18.444627** | 77.450886 | 0.0001° | PDS PLACES `best_interp.csv` landing row (planetocentric; planetodetic 18.346169); NTRS 20210024644 18.44463°. **R8's 18.2426 was wrong** (~12 km south: the source was already planetocentric) | coord + audit R2 + audit R8 |
| 81k | Zhurong | 25.066 | 109.925 | 0.001° | Liu et al. 2022, Nature Astronomy, doi 10.1038/s41550-021-01519-5; also NASA GISS Mars24 list; frame assumed planetocentric (IAU/IAG 2000) | audit R8 + audit R10 |

### NASA-hosted alternatives checked (R10)

Space Apps terms (read 01/11/2026) allow non-NASA data that is public or open-licensed, if licensed and cited,
and do not count other space agencies' data as third-party. These are therefore options, not required swaps.

| # | Quantity | Value | Source | Check |
|---|---|---|---|---|
| 82 | Crustal field map (alternative to Langlais 2019) | PDS `MGS-M-ER-5-FIELD-MAP-V1.0`, `LILLIS_ER_MAP.TAB` (3.3 MB); older MGS/ER model | pds-ppi.igpp.ucla.edu | audit R10 |
| 83 | Hi-res DEM index (alternative to the UCLA list) | PDS 2023 HiRISE exploration-zone DEM collection `collection_data.csv` (`mars_mro_hirise_explorationzones_day_2023-20250127`) | pds.nasa.gov | audit R10 |
| 84 | NASA MSFC solar-cycle forecast | monthly; `oct2026ssn-prd.txt` (sunspot + Ap) and `oct2026f10-prd.txt` / `oct2026f10-prd75.txt` (F10.7) under nasa.gov/wp-content/uploads/2026/10/. **MSFC is not frozen** | nasa.gov | audit R10 |
| 85 | NASA-hosted global DEM finer than MOLA 128 ppd | **NOT FOUND**; local PDS CTX/HiRISE DTMs only | research R10 | audit R10 |

| 86 | Habitat-pad slope veto (R11, resolves #5 vs #57) | **< 15° at 2 m and 5 m baselines** — `team_assumption`, robotic precedent, not a human-lander limit; **#5 (< 30° at 2–5 m, MSL final) kept as sweep row**. #57's 15° is the as-flown MSL label in the M2020 SDT table and conflicts with MSL's final 30°; InSight < 15° at 1–5 m (touchdown stability), MER < 15° at 3 m | Golombek et al. 2017 (InSight) §2.7; Anderson et al. 2003 ¶[4]; Golombek et al. 2012 p. 642, Table 3 p. 647, §2.3 pp. 649–650; Mustard et al. 2013 Table 8-1 p. 116 | audit R11 |

**Not entered (wave R):** NASA "Mars Rover Photos" API status — research R2 saw HTTP 404, audit R2 saw 429/403;
disputed and not needed (we use #51). Mars-Bench and BoulderNet boulder datasets — ML benchmarks, not used.
MCS DDR V6.2 dust profiles — dated orbital observations only, not a climatology.

## Still to verify before use

- ~~Viviano-Beck et al. 2014~~ — no detection thresholds exist (#49); ~~Elkan & Noto 2008~~ — #50.
- ~~NOAA SWPC JSON field names~~ — fetched 18/10 (#45–46).
- ~~IR-to-visible dust ratio~~ and ~~Mars orbital constants~~ — verified 18/10 (#32–36).
