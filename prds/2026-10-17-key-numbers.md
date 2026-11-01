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

## Still to verify before use

- ~~Viviano-Beck et al. 2014~~ — no detection thresholds exist (#49); ~~Elkan & Noto 2008~~ — #50.
- ~~NOAA SWPC JSON field names~~ — fetched 18/10 (#45–46).
- ~~IR-to-visible dust ratio~~ and ~~Mars orbital constants~~ — verified 18/10 (#32–36).
