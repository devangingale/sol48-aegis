"""Phase 2: does our DEM slope agree with the tilt Perseverance actually measured?

- Rover tilt = angle of the rover body from level, measured by its own sensors at each stop.
  The rover is ~3 m long, so its tilt is the terrain slope over ~3 m (plus rocks under wheels).
- We compare it with slope from:
    CTX 20 m DEM  (central difference, ~40 m baseline — the slope the route planner uses)
    HiRISE 1 m DTM, plane fitted over 3x3 px  (~3 m: rover scale)
    HiRISE 1 m DTM, plane fitted over 21x21 px (~20 m: same scale as CTX)
- Only small windows around each stop are read; the 1.8 GB HiRISE file is never loaded whole.
"""
import json
import math

import numpy as np
import rasterio
from rasterio.windows import Window

from backend.io_utils import FIGURES, OUTPUTS, RAW, load_settings, provenance, write_json
from backend.terrain import DemGrid, class_thresholds, classify_slope, CLASS_NAMES, NOGO, HARD

POSITION_DISAGREE_M = 5.0  # geometry vs easting/northing; larger = position unreliable, excluded


# ------------------------------------------------------------------ rover stops
def load_rover_stops(ctx_grid):
    """One record per unique stop (RMC = site_drive). Returns list of dicts.

    - Duplicated rows (same RMC) are kept once.
    - Stops with null geometry are recovered from easting/northing (they are in the CTX DEM's
      projection — checked: median difference 0.00 m on stops that have both).
    - Tilt is recomputed from roll & pitch: tilt = arccos(cos(roll) * cos(pitch)).
      (3 stops have a 'tilt' value that contradicts their roll/pitch.)
    """
    feats = json.load(open(RAW["rover_points"], encoding="utf-8"))["features"]
    stops, seen = [], set()
    for f in feats:
        p = f["properties"]
        if p["RMC"] in seen:
            continue
        seen.add(p["RMC"])
        e, n = float(p["easting"]), float(p["northing"])
        lon_en, lat_en = ctx_grid.xy_to_lonlat(e, n)
        if f.get("geometry"):
            lon, lat = f["geometry"]["coordinates"][:2]
            x, y = ctx_grid.lonlat_to_xy(lon, lat)
            disagree = math.hypot(x - e, y - n)
            pos_source = "geometry"
        else:
            lon, lat, disagree, pos_source = lon_en, lat_en, 0.0, "recovered_from_easting_northing"
        roll, pitch = math.radians(float(p["roll"])), math.radians(float(p["pitch"]))
        stops.append({
            "rmc": p["RMC"], "sol": int(p["sol"]), "lon": lon, "lat": lat,
            "tilt_deg": math.degrees(math.acos(min(1.0, math.cos(roll) * math.cos(pitch)))),
            "tilt_file_deg": float(p["tilt"]),
            "elev_geoid_m": float(p["elev_geoid"]),
            "position_source": pos_source, "position_disagreement_m": round(disagree, 2),
            "rows_in_file": 0,
        })
    counts = {}
    for f in feats:
        counts[f["properties"]["RMC"]] = counts.get(f["properties"]["RMC"], 0) + 1
    for s in stops:
        s["rows_in_file"] = counts[s["rmc"]]
    return stops, len(feats)


# ------------------------------------------------------------------ slope at points
def _plane_slope(patch, dx, dy):
    """Least-squares plane through a patch (NaN-aware). Returns slope in degrees."""
    k = patch.shape[0]
    h = k // 2
    yy, xx = np.mgrid[-h:h + 1, -h:h + 1]
    ok = ~np.isnan(patch)
    if ok.sum() < 0.8 * k * k:  # too many holes: no answer rather than a bad one
        return np.nan
    A = np.column_stack([np.ones(ok.sum()), xx[ok] * dx, yy[ok] * dy])
    coef, *_ = np.linalg.lstsq(A, patch[ok], rcond=None)
    return math.degrees(math.atan(math.hypot(coef[1], coef[2])))


def sample_dem(path, lons, lats, window_px):
    """For each point: slope (deg) from a plane over window_px x window_px pixels, and the
    elevation (m) of the pixel itself. window_px=3 on a 20 m DEM ~ central difference."""
    out_slope, out_z = [], []
    with rasterio.open(path) as src:
        grid = DemGrid.from_dataset(src)
        dy = abs(src.transform.e)
        rows, cols = grid.lonlat_to_rowcol(lons, lats)
        h = window_px // 2
        for r, c in zip(rows, cols):
            if not (h <= r < src.height - h and h <= c < src.width - h):
                out_slope.append(np.nan); out_z.append(np.nan); continue
            patch = src.read(1, window=Window(c - h, r - h, window_px, window_px)).astype("float64")
            patch[patch < -1e30] = np.nan
            if src.nodata is not None:
                patch[patch == src.nodata] = np.nan
            dx = float(grid.ground_dx(r, 1)[0])  # true E-W pixel size at this latitude
            out_slope.append(_plane_slope(patch, dx, dy))
            out_z.append(patch[h, h])
    return np.array(out_slope), np.array(out_z)


def sample_raster(path, lons, lats):
    """Value of the pixel containing each point (NaN outside / NoData)."""
    with rasterio.open(path) as src:
        grid = DemGrid.from_dataset(src)
        rows, cols = grid.lonlat_to_rowcol(lons, lats)
        a = src.read(1).astype("float64")
        if src.nodata is not None:
            a[a == src.nodata] = np.nan
    ok = grid.inside(rows, cols)
    out = np.full(len(rows), np.nan)
    out[ok] = a[rows[ok], cols[ok]]
    return out


# ------------------------------------------------------------------ statistics
def _rank(a):
    r = np.empty(len(a)); r[np.argsort(a)] = np.arange(len(a)); return r


def compare(dem_slope, tilt, thresholds):
    ok = ~np.isnan(dem_slope)
    d, t = dem_slope[ok], tilt[ok]
    diff = d - t
    cls_dem = classify_slope(d, *thresholds)
    cls_rov = classify_slope(t, *thresholds)
    return {
        "n": int(ok.sum()), "n_no_data": int((~ok).sum()),
        "pearson_r": round(float(np.corrcoef(d, t)[0, 1]), 3),
        "spearman_rho": round(float(np.corrcoef(_rank(d), _rank(t))[0, 1]), 3),
        "bias_deg_dem_minus_rover": round(float(diff.mean()), 2),
        "mae_deg": round(float(np.abs(diff).mean()), 2),
        "rmse_deg": round(float(np.sqrt((diff ** 2).mean())), 2),
        "dem_slope_deg": {"median": round(float(np.median(d)), 2), "max": round(float(d.max()), 2)},
        "stops_called_nogo": int((cls_dem == NOGO).sum()),
        "stops_called_hard": int((cls_dem == HARD).sum()),
        "class_agreement_percent": round(100 * float((cls_dem == cls_rov).mean()), 1),
        "class_counts_dem": {CLASS_NAMES[k]: int((cls_dem == k).sum()) for k in CLASS_NAMES},
        "class_counts_rover": {CLASS_NAMES[k]: int((cls_rov == k).sum()) for k in CLASS_NAMES},
    }


# ------------------------------------------------------------------ main
def run():
    settings = load_settings()
    thr = class_thresholds(settings)
    with rasterio.open(RAW["ctx_dem"]) as src:
        ctx_grid = DemGrid.from_dataset(src)

    stops, n_rows = load_rover_stops(ctx_grid)
    bad_pos = [s for s in stops if s["position_disagreement_m"] > POSITION_DISAGREE_M]
    use = [s for s in stops if s["position_disagreement_m"] <= POSITION_DISAGREE_M]
    lon = np.array([s["lon"] for s in use]); lat = np.array([s["lat"] for s in use])
    tilt = np.array([s["tilt_deg"] for s in use])
    elev = np.array([s["elev_geoid_m"] for s in use])

    print(f"Rover file: {n_rows} rows -> {len(stops)} unique stops "
          f"({sum(s['position_source'] != 'geometry' for s in stops)} recovered from easting/northing, "
          f"{len(bad_pos)} excluded: position disagreement > {POSITION_DISAGREE_M} m)")
    print(f"Rover tilt over {len(use)} stops: median {np.median(tilt):.2f} deg, max {tilt.max():.2f} deg")

    variants = {
        "ctx_20m": (RAW["ctx_dem"], 3, "CTX 20 m: the planner's slope map (~40 m)"),
        "hirise_3m": (RAW["hirise_dtm"], 3, "HiRISE 1 m, 3x3 px plane (~3 m, rover scale)"),
        "hirise_21m": (RAW["hirise_dtm"], 21, "HiRISE 1 m, 21x21 px plane (~20 m, CTX scale)"),
    }
    results, slopes, z_at = {}, {}, {}
    for key, (path, win, label) in variants.items():
        s, z = sample_dem(path, lon, lat, win)
        if key == "ctx_20m":  # validate exactly the slope map the route planner uses
            s = sample_raster(OUTPUTS / "terrain" / "slope_ctx.tif", lon, lat)
        slopes[key], z_at[key] = s, z
        res = compare(s, tilt, thr)
        dz = z - elev
        dz = dz[~np.isnan(dz)]
        res["elevation_check_m_dem_minus_rover"] = {"median": round(float(np.median(dz)), 2),
                                                    "p05_p95": [round(float(v), 2) for v in np.percentile(dz, [5, 95])]}
        res["label"] = label
        results[key] = res
        print(f"\n{label}")
        print(f"  n={res['n']}  r={res['pearson_r']}  rho={res['spearman_rho']}  "
              f"bias={res['bias_deg_dem_minus_rover']:+} deg  MAE={res['mae_deg']} deg  RMSE={res['rmse_deg']} deg")
        print(f"  rover stops we call no-go: {res['stops_called_nogo']}, hard: {res['stops_called_hard']}  "
              f"(class agreement {res['class_agreement_percent']}%)")
        print(f"  elevation DEM - rover: median {res['elevation_check_m_dem_minus_rover']['median']} m, "
              f"5-95% {res['elevation_check_m_dem_minus_rover']['p05_p95']} m")

    per_stop = []
    for i, s in enumerate(use):
        per_stop.append({**{k: s[k] for k in ("sol", "rmc", "position_source")},
                         "lon": round(s["lon"], 6), "lat": round(s["lat"], 6),
                         "tilt_deg": round(s["tilt_deg"], 2),
                         **{f"slope_{k}_deg": (None if np.isnan(slopes[k][i]) else round(float(slopes[k][i]), 2))
                            for k in variants}})
    report = {
        "summary": results,
        "rover_data": {
            "rows_in_file": n_rows, "unique_stops": len(stops), "used": len(use),
            "recovered_from_easting_northing": [s["sol"] for s in stops if s["position_source"] != "geometry"],
            "excluded_position_disagreement": [{"sol": s["sol"], "rmc": s["rmc"],
                                                "disagreement_m": s["position_disagreement_m"]} for s in bad_pos],
            "tilt_field_inconsistent": [{"sol": s["sol"], "tilt_file": round(s["tilt_file_deg"], 3),
                                         "tilt_from_roll_pitch": round(s["tilt_deg"], 3)}
                                        for s in stops if abs(s["tilt_file_deg"] - s["tilt_deg"]) > 0.5],
            "tilt_definition": "arccos(cos(roll)*cos(pitch)), from the roll/pitch columns",
        },
        "stops": per_stop,
        "_provenance": provenance(["rover_points", "ctx_dem", "hirise_dtm"],
                                  ["terrain.slope_easy_max", "terrain.slope_medium_max", "terrain.slope_hard_max"],
                                  settings),
    }
    path = write_json(report, "validation.json")
    print(f"\nSaved {path.name}")
    _figure(slopes, tilt, results, thr)
    return report


def _figure(slopes, tilt, results, thr):
    import matplotlib.pyplot as plt
    FIGURES.mkdir(exist_ok=True)
    fig, axes = plt.subplots(1, len(slopes), figsize=(5.2 * len(slopes), 5), sharey=True)
    lim = max(25, float(np.nanmax([np.nanmax(v) for v in slopes.values()])) + 1)
    for ax, (key, s) in zip(axes, slopes.items()):
        res = results[key]
        ax.axhspan(thr[2], lim, color="#c0392b", alpha=0.08)
        ax.axvspan(thr[2], lim, color="#c0392b", alpha=0.08)
        ax.plot([0, lim], [0, lim], color="#888", lw=1, ls="--", label="1:1")
        ax.scatter(s, tilt, s=14, alpha=0.7, color="#1f5f8b", edgecolor="none")
        for t in thr:
            ax.axvline(t, color="#c0392b", lw=0.6, ls=":")
        ax.set_xlim(0, lim); ax.set_ylim(0, lim); ax.set_aspect("equal")
        ax.set_xlabel("DEM slope (deg)")
        ax.set_title(f"{res['label']}\nr={res['pearson_r']}, bias {res['bias_deg_dem_minus_rover']:+} deg, "
                     f"no-go calls {res['stops_called_nogo']}", fontsize=9)
    axes[0].set_ylabel("Perseverance measured tilt (deg)")
    axes[0].legend(loc="upper left", fontsize=8)
    plt.tight_layout()
    plt.savefig(FIGURES / "validation_slope_vs_tilt.png", dpi=120)
    plt.close(fig)
    print("Saved figures/validation_slope_vs_tilt.png")


if __name__ == "__main__":
    run()
