# Marswalk API — contract for the frontend

A local, offline HTTP API for planning human walks (EVAs) **anywhere on Mars** (latitudes within ±50°),
with high detail in Jezero Crater. Everything is JSON (except the overlay image).
**All coordinates are `lon, lat` in degrees** (east-positive longitude, Mars 2000 sphere).

## Data tiers — read this first
Every answer carries a `data_tier` block. **Show it to the user**: it says how far the answer can be trusted.

| `data_tier.id` | Where | Terrain data | What you get |
|---|---|---|---|
| `jezero_high_detail` | all request points inside the Jezero map (`/api/info → tiers[0].bounds_lonlat`) | CTX 20 m (+ HiRISE 1 m refinement) | Walking classes, FASTEST / SAFEST / SCIENCE, science stops, validated against Perseverance (`confidence: "validated"`). |
| `global_estimate` | anywhere else | HRSC+MOLA 200 m | **Estimate only** (`confidence: "estimate_only"`): FASTEST route only, slope ranges instead of walking classes, no science stops, no 1 m refinement, and a warning that begins `ESTIMATE ONLY`. 200 m pixels hide every slope a walker meets: **never present these routes as safe.** |

`data_tier` fields: `id`, `label` (text for a badge), `dem`, `resolution_m`, `confidence`, `walking_classes` (bool),
`science_stops` (bool), `hirise_refinement` (bool), `caveat` (one sentence to show next to the result).

The tier is chosen per request: Jezero only if **all** points (start, goal, base) are inside the Jezero map.

| | |
|---|---|
| Start the server | `.venv\Scripts\python run_server.py` (loads data once, ~5 s) |
| Base URL | `http://localhost:8000` |
| Interactive docs | `http://localhost:8000/docs` (try every endpoint in the browser) |
| Test page | `http://localhost:8000/test/test.html` |
| Map images | `GET /api/overlay.png` renders an image for any view (below). Fixed Jezero images: `/layers/<name>.png` + `<name>.json` — see `outputs/SCHEMA.md` |
| CORS | open (`*`), so a page on any local port may call the API |
| Offline backup | `demo/offline_demo.html` (double-click, no server) and `demo/*.json` (saved responses) |

## Conventions

| Topic | Rule |
|---|---|
| Coordinates | GeoJSON order `[lon, lat]`. Leaflet wants `[lat, lon]` — swap when drawing. Use a plain lon/lat map (`L.CRS.EPSG4326`), not Web Mercator. |
| Longitude | Requests may use −180…180 or 0…360 (283 = −77). Answers use −180…180, **except** that a route or ring crossing the ±180° line keeps counting past it (e.g. 179.98 → 180.02) so lines never jump across the map. |
| Latitude limit | Outside Jezero, points beyond ±50° latitude are refused (NASA human-landing band; the global map is unreliable near the poles). |
| Times | `_h` = **Earth hours**. `_lmst` = Mars local clock `"HH:MM"` (24 Mars hours per sol; 1 Mars hour = 1.0275 Earth hours). UTC as ISO 8601. |
| Units in names | `_km`, `_m`, `_deg`, `_km2`, `_percent` (0–100), `_seconds`. |
| Terrain classes | `0 easy` (<5°), `1 medium` (5–15°), `2 hard` (15–20°), `3 no-go` (≥20°), `255`/`null` no data. |
| Dust status | `"GO"`, `"CAUTION"`, `"NO-GO"` — historical climatology (13 Mars years), **not a forecast**. |
| `dem` values | `"ctx_20m"` (20 m CTX DEM), `"hirise_1m_corridor"` (re-planned on the 1 m HiRISE DTM) or `"global_200m"` (whole-Mars DEM, estimate only). |
| Route options | `"fastest"`, `"safest"`, `"science"` (science only once the team sets priorities > 1). |
| Errors | HTTP **400** with `{"error": "<plain-English message>"}` — show it to the user as is. |
| Numbers that are not measured | Thresholds come from `config/settings.yaml`; `/api/info → settings` lists each with its source or "team assumption". |

---

## `GET /api/info`
Everything the UI needs at startup. No parameters.

```json
{
  "name": "Marswalk API", "version": "1.0",
  "coordinates": "lon/lat in degrees, east-positive longitude, Mars 2000 sphere",
  "map": {"bounds_lonlat": [76.998, 17.581, 78.582, 19.290], "bounds_order": "[west, south, east, north]",
          "dem": "ctx_20m", "resolution_m": 20.0, "size_px": [4456, 5067]},
  "hirise": {"available": true, "resolution_m": 1.0,
             "coverage": {"type": "Polygon", "coordinates": [[[77.2229, 18.3068], "..."]]}},
  "seasons": {"ls_bins": [[0, 30], "...", [330, 360]], "dust_history_mars_years": [24, "...", 36],
              "sun_mars_years": "any Mars year (sun is computed, not looked up)",
              "default": {"mars_year": 39, "ls": 90}},
  "defaults": {"eva_limit_h": 8, "reserve_fraction": 0.2,
               "start": {"lon": 77.4509, "lat": 18.4447}, "goal": {"lon": 77.34, "lat": 18.4837}},
  "limits": {"max_straight_km": 20, "snap_radius_m": 300},
  "route_options": {"fastest": "quickest walk under our cost rules", "safest": "..."},
  "science_route_available": false,
  "terrain_classes": {"0": "easy", "1": "medium", "2": "hard", "3": "no-go"},
  "settings": [{"key": "terrain.slope_easy_max", "value": 5, "unit": "deg",
                "source": "Slopes along Apollo EVAs, Acta Astronautica (2024) ...",
                "reason": "...", "status": "agreed"}]
}
```

| Field | Meaning |
|---|---|
| `clickable_bounds_lonlat` | Where clicks are accepted [west, south, east, north]: the ±50° band of the whole planet if the global DEM is installed, else the Jezero map. Clicks outside → 400. |
| `tiers[]` | The available data tiers: all `data_tier` fields plus `bounds_lonlat`. Draw `tiers[0].bounds_lonlat` (Jezero) as the "high detail here" box. |
| `overlay` | How to get map images: `endpoint`, `layers` (legend per layer: `where`, `colours` / `ramp` [{`value`, `rgb`}], `note`, `unit`), `max_width_px`, `response_headers`. |
| `map.bounds_lonlat` | Extent of the Jezero high-detail map [west, south, east, north]. |
| `map.resolution_m`, `map.size_px` | CTX DEM cell size (m) and size (width, height in pixels). |
| `hirise.available`, `hirise.coverage` | Where 1 m refinement is possible (GeoJSON Polygon, lon/lat). Draw it as a dashed outline. |
| `seasons.ls_bins` | The 12 dust seasons (Ls ranges, degrees). |
| `seasons.dust_history_mars_years` | Mars years in the dust record. |
| `seasons.default` | Season used when a request has no `season`. |
| `defaults` | EVA limit (h), reserve fraction, demo start / goal. |
| `limits.max_straight_km` | Longest allowed start→goal straight line (km). |
| `limits.snap_radius_m` | Clicks on no-go / no-data ground are moved up to this far (m). |
| `route_options` | Options this server will return, with a one-line description. |
| `science_route_available` | `false` until the team sets science priorities. |
| `terrain_classes` | Class code → name. |
| `settings[]` | Every threshold: `key`, `value`, `unit`, `source`, `reason`, `status` (`agreed` / `proposed`). |

---

## `GET /api/point?lon=..&lat=..[&base_lon=..&base_lat=..]`
What is at one location.

```
GET /api/point?lon=77.31&lat=18.42
```
```json
{"lon": 77.31, "lat": 18.42, "elevation_m": -2330.5, "slope_deg": 21.3,
 "terrain_class": 3, "terrain_class_name": "no-go", "walkable": false,
 "geologic_unit": {"symbol": "cr", "name": "Crater rim unit", "priority": null, "reason": ""},
 "inside_hirise": true, "dem": "ctx_20m",
 "nearest_walkable": {"lon": 77.3103, "lat": 18.42017, "moved_m": 28.3,
                      "requested": {"lon": 77.31, "lat": 18.42},
                      "message": "point moved 28 m to walkable ground (clicked on no-go terrain)"}}
```

| Field | Meaning |
|---|---|
| `elevation_m` | Height (m, MOLA geoid); `null` = no data. |
| `slope_deg` | Slope (degrees) on the 20 m DEM. |
| `terrain_class`, `terrain_class_name` | Walking class (see conventions). |
| `walkable` | `true` unless no-go or no data. |
| `geologic_unit` | USGS SIM 3464 unit here: `symbol`, `name`, team `priority` (1–5 or `null`), `reason`; `null` outside the map. |
| `inside_hirise` | Point lies inside the 1 m DTM coverage. |
| `nearest_walkable` | Only if not walkable: snapped point (`lon`, `lat`, `moved_m`, `requested`, `message`), or `null` + `note` if nothing within the snap radius. |
| `line_of_sight` | Only with `base_lon` + `base_lat` (Jezero tier): `base`, `visible` (bool), `distance_km`, `dem`. |
| `data_tier` | Which data answered (see "Data tiers"). |
| `slope_scale_m` | Global tier only: the slope is measured over this many metres (200), so it is far gentler than what a walker feels. On the global tier `terrain_class` is `null`, `geologic_unit` is `null`, and `walkable` only says whether the ground is steep even at 200 m. |

---

## `POST /api/route`
Plan a walk from `start` to `goal` and back.

Request body:
```json
{"start": {"lon": 77.4509, "lat": 18.4447},
 "goal":  {"lon": 77.3400, "lat": 18.4837},
 "eva_limit_h": 8,
 "season": {"mars_year": 39, "ls": 90},
 "refine_hirise": true,
 "base": null}
```

| Field | Required | Meaning |
|---|---|---|
| `start`, `goal` | yes | `{lon, lat}`; snapped to walkable ground within 300 m if needed. |
| `eva_limit_h` | no | Hard EVA limit (Earth hours, 0–24]. Budget = limit × (1 − reserve). Default 8. |
| `season` | no | `{mars_year, ls}` for dust + sun. Default from `/api/info → seasons.default`. |
| `refine_hirise` | no | `true` = re-plan on the 1 m DTM (≈ 4–6 s instead of < 1 s). Falls back to 20 m with a note if impossible. |
| `base` | no | Radio base `{lon, lat}` for line of sight. Default = start. |
| `alternatives` | no | How many clearly different routes to offer (0–5, default 3; 0 = none). See "Choosing between routes". |

Response (shortened; full example: `demo/team_route_refined.json`):
```json
{
  "request": {"...": "the request as received"},
  "start": {"lon": 77.4509, "lat": 18.4447, "moved_m": 0.0, "requested": {"lon": 77.4509, "lat": 18.4447}},
  "goal":  {"lon": 77.34, "lat": 18.4837, "moved_m": 0.0, "requested": {"...": "..."}},
  "straight_line_km": 6.79, "eva_limit_h": 8, "reserve_fraction": 0.2, "budget_h": 6.4,
  "options": {
    "safest": {
      "option": "safest", "found": true, "dem": "hirise_1m_corridor", "note": "avoids hard ...",
      "route": {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[77.4509, 18.4447], "..."]},
                "properties": {"option": "safest", "dem": "hirise_1m_corridor", "distance_km": 7.848, "...": "..."}},
      "stats": {"distance_km": 7.848, "elev_gain_m": 233.2, "elev_loss_m": 61.0, "max_slope_deg": 15.0,
                "class_percent_by_distance": {"easy": 79.9, "medium": 20.1, "hard": 0.0},
                "nogo_cells_on_route": 0, "time_out_h": 2.79, "time_back_h": 2.5, "time_round_trip_h": 5.29,
                "budget_h": 6.4, "fits_eva": true, "slack_h": 1.11,
                "turnaround_index": 2380, "turnaround_km": 7.848, "turnaround_is_goal": true,
                "turnaround_lonlat": [77.34, 18.4837], "hard_cells_blocked": true},
      "walk_back_limit": {"km": 7.848, "lonlat": [77.34, 18.4837], "is_goal": true},
      "profile": {"km": [0, 0.003, "..."], "elev_m": [-2567.0, "..."], "slope_deg": ["..."], "class": ["..."],
                  "t_out_h": ["..."], "t_home_h": ["..."]},
      "science": {"stops": {"type": "FeatureCollection", "features": []},
                  "candidates": {"type": "FeatureCollection", "features": [{"type": "Feature",
                     "geometry": {"type": "Point", "coordinates": [77.4448, 18.4462]},
                     "properties": {"selected": false, "stop": null, "unit_symbol": "Nle",
                                    "unit_name": "Lower etched unit", "priority": null, "reason": "",
                                    "along_route_km": 0.57, "crossed_m": 1021, "detour_m": 0,
                                    "near_feature": "small crater", "source": "Sun & Stack (2020), USGS SIM 3464 ..."}}]},
                  "timeline": {"events": [], "at_goal_h": 2.79, "total_h": 5.29, "budget_h": 6.4, "limit_h": 8,
                               "fits_budget": true, "fits_hard_limit": true},
                  "stops_vs_time": [{"stops": 0, "total_h": 5.29, "fits_budget": true, "fits_hard_limit": true}, "..."],
                  "max_stops_within_budget": 3, "priorities_missing_for": ["Nle", "Njf", "Aeb", "NHjf2", "Nue"]},
      "line_of_sight": {"dem": "hirise_1m_corridor", "los_percent_of_route_distance": 4.1,
                        "blind_stretches": [{"from_km": 0.16, "to_km": 0.42, "length_m": 258}, "..."],
                        "longest_blind_m": 7071, "per_point_los": [1, 1, 0, "..."], "note": "..."},
      "ctx_route_seen_at_1m": {"ctx_route_seen_by_hirise": {"easy": 43.7, "medium": 52.1, "hard": 3.4, "no-go": 0.7},
                               "no_data_percent": 0.0, "max_slope_deg": 31.8,
                               "hard_or_nogo_stretches": [{"from_km": 0.123, "to_km": 0.132, "worst": "no-go"}, "..."]},
      "fits_daylight": true, "search_seconds": 0.2
    },
    "fastest": {"...": "same structure"}
  },
  "conditions": {
    "season": {"mars_year": 39, "ls": 90, "from": "default settings"},
    "dust": {"ls": 90, "ls_bin": [90, 120], "status_13_years": "GO", "p90_13_years": 0.119,
             "years_nogo": [], "years_caution": [], "normal_year_MY35": {"status": "GO", "p90": 0.115},
             "storm_year_MY34": {"status": "GO", "p90": 0.116}, "global_storm_years": "3 of 13",
             "variable": "cdod610", "note": "historical climatology (13 Mars years), not a forecast"},
    "sun": {"mars_year": 39, "target_ls": 90, "ls": 89.97, "utc_when_ls_reached": "2027-04-16T22:08+00:00",
            "max_elevation_deg": 83.0, "noon_lmst": "11:45", "daylight_earth_h": 13.57,
            "sunrise_lmst": "05:09", "sunset_lmst": "18:20", "window_earth_h": 10.4,
            "window_start_lmst": "06:41", "window_end_lmst": "16:48",
            "window_start_utc": "2027-04-16T14:53+00:00", "window_end_utc": "2027-04-17T01:17+00:00",
            "sun_azimuth_at_start_deg": 61.3, "sun_azimuth_at_end_deg": 298.9, "min_elevation_deg": 20}
  },
  "line_of_sight_base": {"lon": 77.4509, "lat": 18.4447, "is_start": true},
  "hirise": {"ran": true, "seconds": 3.7, "window_mpx": 18.3,
             "corridor": {"window_m": [6899, 2680], "cell_m": 3, "corridor_halfwidth_m": 150,
                          "cells_in_corridor": 298691, "nodata_1m_pixels": 0, "seconds": 3.7},
             "checks": {"safest": {"...": "same as ctx_route_seen_at_1m"}}},
  "warnings": [], "notes": ["SCIENCE route not available: ..."],
  "search_area_cells": [370, 714],
  "timing_seconds": {"line_of_sight": 0.84, "hirise_refinement": 3.7},
  "compute_seconds": 5.0, "cached": false
}
```

### Top-level fields
| Field | Meaning |
|---|---|
| `request` | The request as the server understood it (defaults filled in). |
| `data_tier` | Which data answered and how far to trust it (see "Data tiers"). **Global tier:** `options` contains only `fastest`; `science` is `null`; `stats.class_percent_by_distance` is `null`; `profile` has no `class`; `hirise` is `null`; the first warning starts with `ESTIMATE ONLY`. |
| `start`, `goal` | Points actually used: `lon`, `lat`, `moved_m` (0 = exactly your click), `requested`, and `message` if moved. |
| `straight_line_km` | Straight distance start→goal (km). |
| `eva_limit_h`, `reserve_fraction`, `budget_h` | Hard limit, safety reserve, usable budget (h). |
| `options` | One entry per route option (below). |
| `conditions` | Dust + sun for the season (below). |
| `line_of_sight_base` | Radio base used: `lon`, `lat`, `is_start`. |
| `hirise` | `null` if not requested; else `ran` (bool), `seconds`, `window_mpx` (million pixels read), `corridor` {`window_m`, `cell_m`, `corridor_halfwidth_m`, `cells_in_corridor`, `nodata_1m_pixels`, `seconds`}, `checks` {option: as `ctx_route_seen_at_1m`}, or `note` explaining why it was skipped. |
| `warnings` | Things the user must see (snapped points, does not fit, dust season, daylight). |
| `notes` | Background information (e.g. science route unavailable, refinement skipped). |
| `search_area_cells` | Size of the searched grid (rows, cols). |
| `timing_seconds` | `line_of_sight`, `hirise_refinement` (s, or `null`). |
| `compute_seconds` | Total server time (s). |
| `cached` | `true` if answered from memory (identical earlier request). |

### Each `options.<option>`
| Field | Meaning |
|---|---|
| `option`, `found` | Option name; `false` = no route — then only `explanation` (plain English) is present. |
| `dem`, `note` | Terrain model used; one-line description (+ fallback note if refinement failed for this option). |
| `route` | GeoJSON Feature (LineString, lon/lat); `properties` = `option`, `dem` + all `stats`. |
| `stats.distance_km`, `elev_gain_m`, `elev_loss_m` | 3D length; total climb and descent (m). |
| `stats.max_slope_deg`, `class_percent_by_distance` | Steepest slope on the route; % of distance easy / medium / hard (`null` on the global tier). |
| `slope_percent_by_distance` (inside `stats`) | % of distance per slope range, as plain numbers on every tier: `below_5_deg`, `5_to_15_deg`, `15_to_20_deg`. Use this (not class names) on the global tier. |
| `stats.nogo_cells_on_route` | Always 0 unless start/goal sit on no-go ground. |
| `stats.time_out_h`, `time_back_h`, `time_round_trip_h` | Walking time out, back on the same path, total (Naismith climb penalty included). |
| `stats.budget_h`, `fits_eva`, `slack_h` | Budget, whether the walk alone fits, spare time (negative = over). |
| `stats.turnaround_index`, `turnaround_km`, `turnaround_lonlat`, `turnaround_is_goal` | **Walk-back limit**: furthest route point you can reach and still return within the budget. |
| `stats.hard_cells_blocked` | `true` if the route was found with hard cells forbidden (SAFEST tries this first). |
| `walk_back_limit` | Same as the turnaround fields: `km`, `lonlat`, `is_goal` — draw a marker if `is_goal` is false. |
| `profile` | Arrays, one value per route vertex (same order as the coordinates): `km`, `elev_m`, `slope_deg`, `class`, `t_out_h` (time to reach it), `t_home_h` (time from it back to start). |
| `science.stops` | Selected stops (FeatureCollection; empty until team priorities exist). |
| `science.candidates` | One Point per geologic unit on/near the route; properties `selected`, `stop`, `unit_symbol`, `unit_name`, `priority`, `reason`, `along_route_km`, `crossed_m`, `detour_m` (0 = on the route), `near_feature`, `source`. |
| `science.timeline` | `events[]` {`stop`, `symbol`, `along_km`, `arrive_h`, `leave_h`, `detour_h`}, `at_goal_h`, `total_h`, `budget_h`, `limit_h`, `fits_budget`, `fits_hard_limit`. |
| `science.stops_vs_time[]` | For 0…max stops: `stops`, `total_h`, `fits_budget`, `fits_hard_limit`. |
| `science.max_stops_within_budget`, `science.priorities_missing_for` | How many 20-min stops fit; units still without a team priority. |
| `line_of_sight` | Radio contact with the base: `dem`, `los_percent_of_route_distance`, `blind_stretches[]` {`from_km`, `to_km`, `length_m`}, `longest_blind_m`, `per_point_los` (1/0 per vertex — draw the 0 stretches red), `note`. |
| `ctx_route_seen_at_1m` | Only when refined: how the 20 m route looks on the 1 m DTM: `ctx_route_seen_by_hirise` {class: %}, `no_data_percent`, `max_slope_deg`, `hard_or_nogo_stretches[]` {`from_km`, `to_km`, `worst`}. |
| `fits_daylight` | Walk + planned stops fit inside the sun window. |
| `search_seconds` | Search time for this option (s). |

### Choosing between routes: `alternatives` and `alternatives_summary`
Besides the named `options`, every answer offers up to 3 **clearly different paths** so the user can pick.
They are keyed `"A"`, `"B"`, `"C"` (`"D"`, `"E"` if asked for). Route A is always the quickest. Each next route
is found by making the ground near the earlier routes more expensive (`alternatives.penalty`, within
`alternatives.buffer_m`) and is kept only if at most `alternatives.max_overlap` of it runs near an earlier one.
That penalty is only used to FIND the routes: **every number shown is the real walking time.**

Each `alternatives.<letter>` has exactly the same fields as an `options.<option>` entry (route, stats, profile,
science, line_of_sight, walk_back_limit, fits_daylight …), plus:

| Field | Meaning |
|---|---|
| `label` | Text for the list, e.g. `"Route A (quickest)"`, `"Route B"`. |
| `overlap_with_earlier` | Share (0–1) of this route that runs within `buffer_m` of an earlier route; 0 for Route A. |

`alternatives` is `{}` when `alternatives: 0` is requested or no route exists. On the global tier the alternatives
are estimates like everything else there. With `refine_hirise`, the alternatives stay on the 20 m map (a note says so).

`alternatives_summary` (or `null`) tells which route wins on what — show these as badges in the chooser:

| Field | Meaning |
|---|---|
| `quickest` | Letter with the shortest round-trip time. |
| `shortest` | Letter with the shortest distance. |
| `least_climb` | Letter with the least total climb. |
| `gentlest` | Letter with the lowest steepest slope. |
| `best_radio_contact` | Letter with the highest share of direct radio contact with the base. |
| `table[]` | One row per route for a comparison table: `route` (letter), `distance_km`, `round_trip_h`, `elev_gain_m`, `max_slope_deg`, `fits_eva`, `radio_percent`, `overlap_with_earlier`. |

UI suggestion: list Route A/B/C (plus `options.safest`, which avoids hard slopes) in one table, draw all lines thin,
and draw the selected one thick with its radio gaps, walk-back point and science candidates (see the test page).

### `conditions`
| Field | Meaning |
|---|---|
| `season` | `mars_year`, `ls`, `from` (`"request"` or `"default settings"`). |
| `dust` | Dust history **for the 3° grid cell under the start point**: `grid_cell` {`lat`, `lon`, `size_deg`}, `ls`, `ls_bin`, `status_13_years`, `p90_13_years`, `years_nogo`, `years_caution`, `normal_year_MY35` {`status`, `p90`}, `storm_year_MY34` {`status`, `p90`}, `global_storm_years`, `variable`, `note`; `null` if the calendar is missing. |
| `sun` | `mars_year`, `target_ls`, `ls`, `utc_when_ls_reached`, `max_elevation_deg`, `noon_lmst`, `daylight_earth_h`, `sunrise_lmst`, `sunset_lmst`, `window_earth_h`, `window_start_lmst`, `window_end_lmst`, `window_start_utc`, `window_end_utc`, `sun_azimuth_at_start_deg`, `sun_azimuth_at_end_deg` (0 = north, 90 = east), `min_elevation_deg`. |

---

## `POST /api/explore`
Everywhere you can walk to **and back** within the EVA budget, as rings, plus suggested science stops.

```json
{"start": {"lon": 77.4509, "lat": 18.4447}, "eva_limit_h": 8}
```
Response (shortened; full example: `demo/explore_landing_site.json`):
```json
{"request": {"...": "..."}, "start": {"lon": 77.4509, "lat": 18.4447, "moved_m": 0.0, "requested": {"...": "..."}},
 "eva_limit_h": 8, "reserve_fraction": 0.2, "budget_h": 6.4,
 "reachable_area_km2": 295.71, "farthest_reach_km": 10.84,
 "rings": {"type": "FeatureCollection", "features": [
   {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": ["..."]},
    "properties": {"max_round_trip_h": 1, "is_budget": false, "area_km2": 7.72}}, "..."]},
 "suggested_stops": [{"rank": 1, "unit_symbol": "Njf", "unit_name": "Jezero floor unit", "priority": null,
                      "reason": "", "lon": 77.450813, "lat": 18.436366, "near_feature": "", "straight_km": 0.5,
                      "time_out_h": 0.14, "time_back_h": 0.15, "round_trip_h": 0.29, "round_trip_with_stop_h": 0.62}],
 "stop_minutes": 20, "search_area_cells": [1151, 1150], "reaches_search_edge": false,
 "warnings": [], "notes": ["Round trip = quickest way out + quickest way back ..."],
 "compute_seconds": 3.1, "cached": false}
```

| Field | Meaning |
|---|---|
| `start`, `eva_limit_h`, `reserve_fraction`, `budget_h` | As in `/api/route`. |
| `data_tier` | As in `/api/route`. On the global tier the rings are estimates (200 m cells), `suggested_stops` is empty and the first warning starts with `ESTIMATE ONLY`. |
| `reachable_area_km2`, `farthest_reach_km` | Total reachable area; farthest reachable straight-line distance from the start. |
| `rings` | Nested polygons (Polygon or MultiPolygon, lon/lat), smallest first. Properties: `max_round_trip_h` (round trip ≤ this many hours), `is_budget` (the outer, budget ring), `area_km2`. Draw largest first. |
| `suggested_stops[]` | Up to 5, best first: `rank`, `unit_symbol`, `unit_name`, `priority`, `reason`, `lon`, `lat`, `near_feature`, `straight_km`, `time_out_h`, `time_back_h`, `round_trip_h`, `round_trip_with_stop_h`. One per geologic unit, ≥ 0.5 km from the start. |
| `stop_minutes` | Stop length used in `round_trip_with_stop_h`. |
| `search_area_cells` | Size of the searched grid (rows, cols). |
| `reaches_search_edge` | `true` if the reachable area touches the map edge (it may continue beyond). |
| `warnings`, `notes`, `compute_seconds`, `cached` | As in `/api/route`. |

---

## `GET /api/overlay.png?west=..&south=..&east=..&north=..[&width=768][&layer=auto]`
A PNG that exactly covers the requested lon/lat box — place it as an image overlay with those bounds and
re-request it when the user pans or zooms. One image of all Mars is not practical, so the image is made per view.

| Parameter | Meaning |
|---|---|
| `west`, `south`, `east`, `north` | View box in degrees. `east` may be smaller than `west` to cross the ±180° line. |
| `width` | Image width in pixels (16…1024; larger values are reduced). Height follows the box shape. |
| `layer` | `auto` (default) or force `walking_classes`, `slope_deg`, `elevation`; or a realistic layer: `color`, `tint`, `tan`, `photo` (below). |

What `auto` shows:

| Layer (`X-Layer` header) | When | Meaning |
|---|---|---|
| `walking_classes` | where the Jezero 20 m map has data, ≤ 400 m per pixel (drawn over the slope ramp, so tiles partly covering Jezero show both) | easy / medium / hard / no-go colours |
| `slope_deg` | elsewhere, data ≤ 500 m per pixel | slope from the 200 m DEM as a colour ramp — **no class labels** |
| `elevation` | zoomed out | shaded relief tinted by height |

Realistic layers (for a "satellite view"; all local, work offline):

| Layer | Meaning |
|---|---|
| `color` | Viking colour mosaic of Mars (925 m, NASA/JPL/USGS) × relief shading from the 200 m DEM. Opaque everywhere: use as the base map. |
| `tint` | Viking colour only (regional colour). |
| `tan` | A plain natural Mars tan — the 3D page puts it at ~40 % opacity over the grey CTX photos. |
| `photo` | The real HiRISE photo (0.5 m) of part of Jezero, in a natural Mars tan; transparent elsewhere and when zoomed out (> 60 m per pixel). |

Sharper online imagery the 3D page adds when the internet is reachable (not served by this API; both allow CORS):
NASA Trek Viking colour 232 m — `https://trek.nasa.gov/tiles/Mars/EQ/Mars_Viking_MDIM21_ClrMosaic_global_232m/1.0.0/default/default028mm/{z}/{y}/{x}.jpg`
(256 px tiles), and the global CTX photo mosaic ~5 m — `https://astro.arcgis.com/arcgis/rest/services/OnMars/CTX/MapServer/tile/{z}/{y}/{x}`
(512 px tiles; credit "NASA/JPL/MSSS/Caltech Murray Lab/Esri"). Both use the same lon/lat grid as ours (2 × 1 tiles at level 0).

Response headers (readable from the browser): `X-Layer`, `X-Data-Tier`, `X-Resolution-M` (metres per data pixel),
`X-Bounds-Lonlat` (the box drawn). Colours and ramps: `/api/info → overlay.layers`. Errors are JSON with HTTP 400.

---

## 3D terrain: `GET /api/heightmap` and `POST /api/elevations`
Used by the 3D globe (CesiumJS, `frontend/cesium.html`). Heights are metres above the Mars areoid (MOLA), from the
20 m CTX DEM where it has data (tiles ≤ 400 m between points) and the 200 m whole-Mars DEM elsewhere, interpolated
bilinearly. **Use a spherical Mars of radius 3,396,190 m** (`new Cesium.Ellipsoid(R, R, R)`): all our data is on the
Mars 2000 sphere — Cesium's built-in `Ellipsoid.MARS` is flattened and would shift latitudes by up to ~0.3°.

`GET /api/heightmap?west=..&south=..&east=..&north=..&width=65&height=65` → binary body: `width × height` float32
little-endian heights, row 0 = north edge, points include the tile edges (feed it to
`Cesium.CustomHeightmapTerrainProvider`). Headers: `X-Data-Tier`, `X-Resolution-M` (spacing between points), `X-Size`.
Bad box → HTTP 400 JSON.

`POST /api/elevations` with `{"points": [[lon, lat], ...]}` (≤ 5000) →

| Field | Meaning |
|---|---|
| `heights_m` | One height per point (m above the areoid), `null` only if nothing is known there. |
| `reference` | Text: which data was used. |

Use it to place lines and markers on the 3D surface (route points already carry heights in `profile.elev_m`).
For a vertical exaggeration *k*, multiply heights by *k* (`scene.verticalExaggeration = k` does the same for the terrain).

## `GET /api/dust_calendar` and `GET /api/validation`
Precomputed results, unchanged from `outputs/dust_calendar.json` and `outputs/validation.json`; every field is described in `outputs/SCHEMA.md`.

## Errors (HTTP 400) — examples
| Situation | `error` |
|---|---|
| Outside Jezero and no global DEM installed | `point is outside the Jezero map (lon 76.998..78.582 E, lat 17.581..19.290 N) and the whole-Mars DEM is not installed (see README: global DEM download).` |
| Too close to a pole | `latitude 60.00 is outside the supported band (+/-50 deg): too close to the poles for a human landing site, and the global map is not reliable there.` |
| No walkable ground nearby | `goal is not walkable (terrain is steeper than 20 deg (no-go)) and there is no walkable ground within 300 m. Please pick another place.` |
| Too far | `start and goal are 20.7 km apart; the limit is 20 km straight-line (longer than one EVA anyway). Pick a closer goal.` |
| Same place | `start and goal are the same place (less than 50 m apart).` |
| Bad request body | `invalid request: start.lat: Field required` |

When no route exists, the answer is **HTTP 200** with `found: false` and an `explanation`, e.g.
`"The goal is enclosed by steep (>= 20 deg) slopes or missing data: the walkable ground around it is only 0.05 km2. Pick a goal outside that enclosure."`

## Performance (this laptop, real data)
| Request | Time |
|---|---|
| `/api/point` | ~0.05 s |
| `/api/route` (20 m), up to 20 km | 0.3–1.2 s |
| `/api/route` with `refine_hirise` (demo route) | ~5 s; skipped with a note above 25 million pixels |
| `/api/explore` (8 h EVA) | ~3 s |
| Global tier (`/api/route`, `/api/point`, `/api/explore`) | windows of ≤ 250 × 250 pixels read from the local 11.4 GB file: expected well under 1 s (to be measured once the download finishes) |
| Any repeated identical request | ~0.05 s (cache) |
