"""Phase 5: dust calendar for Jezero from the Montabone kriged dust climatology (MY24-MY36).

Concepts
- Ls (solar longitude, deg): where Mars is in its orbit = the season. 0 = northern spring,
  90 = northern summer, 180 = northern autumn, 270 = northern winter. Dust storm season is ~Ls 180-330.
- Mars Year (MY): MY1 began 11 April 1955. MY34 contained the 2018 global storm that ended
  the Opportunity rover; MY35 was a normal year.
- cdod610: how much dust is in the air (infrared optical depth, normalised to 610 Pa so places at
  different heights compare fairly). Bigger = dustier / darker. cdodtot: the same for the real
  column above the grid point.
- Kriged = gaps filled by spatial interpolation, so every sol has a full global map.

This is HISTORICAL climatology (what happened in 13 past years), NOT a forecast.
"""
import datetime as dt
import glob
import re

import numpy as np
import xarray as xr

import warnings

from backend.io_utils import FIGURES, OUTPUTS, RAW, load_settings, provenance, setting, write_json

GO, CAUTION, NOGO = "GO", "CAUTION", "NO-GO"
MJD0 = dt.datetime(1858, 11, 17)


def classify(value, go_max, caution_max):
    if np.isnan(value):
        return None
    return GO if value < go_max else CAUTION if value < caution_max else NOGO


def load_year(path, lon, lat, variable, band):
    """Jezero time series (nearest grid cell) + global storm extent for one Mars year."""
    with xr.open_dataset(path, decode_times=False) as ds:
        cell = ds.sel(latitude=lat, longitude=lon, method="nearest")
        out = {
            "ls": ds["Ls"].values.astype(float),
            # Earth date of each map; only the newer (v2-5) files carry it
            "mjd": ds["aveMJD"].values.astype(float) if "aveMJD" in ds else np.full(ds.sizes["Time"], np.nan),
            "jez": cell[variable].values.astype(float),
            "jez_tot": cell["cdodtot"].values.astype(float),
            "jez_rel": cell["cdodrel"].values.astype(float),
            "cell": (float(cell.latitude), float(cell.longitude)),
            "grid_step": (abs(float(ds.latitude[1] - ds.latitude[0])), abs(float(ds.longitude[1] - ds.longitude[0]))),
        }
        lat_sel = ds.latitude[(ds.latitude <= band) & (ds.latitude >= -band)]
        sub = ds[variable].sel(latitude=lat_sel).values  # (time, lat, lon)
        w = np.cos(np.radians(lat_sel.values))[:, None] * np.ones(ds.sizes["longitude"])[None, :]
        out["area_w"] = w / w.sum()
        out["field"] = sub
    return out


def storm_extent(field, area_w, threshold):
    """Share of the (latitude-band) area above `threshold`, per sol."""
    return np.nansum((field > threshold) * area_w[None], axis=(1, 2))


def episodes(flags):
    """Runs of consecutive True values -> list of (first_index, last_index)."""
    out, start = [], None
    for i, f in enumerate(flags):
        if f and start is None:
            start = i
        if not f and start is not None:
            out.append((start, i - 1)); start = None
    if start is not None:
        out.append((start, len(flags) - 1))
    return out


def ls_bins(width):
    edges = np.arange(0, 360 + width, width)
    return list(zip(edges[:-1], edges[1:]))


def bin_stats(ls, values, lo, hi, go_max, caution_max):
    m = (ls >= lo) & (ls < hi) & ~np.isnan(values)
    v = values[m]
    if not len(v):
        return {"n_sols": 0, "status": None}
    p90 = float(np.percentile(v, 90))
    cls = np.array([classify(x, go_max, caution_max) for x in v])
    return {"n_sols": int(len(v)), "median": round(float(np.median(v)), 3), "p90": round(p90, 3),
            "max": round(float(v.max()), 3), "status": classify(p90, go_max, caution_max),
            "percent_sols": {k: round(100 * float((cls == k).mean()), 1) for k in (GO, CAUTION, NOGO)}}


def _mjd_to_date(mjd):
    if np.isnan(mjd):
        return "not in file"
    return (MJD0 + dt.timedelta(days=float(mjd))).date().isoformat()


def dust_conditions(calendar, ls):
    """Pure: dust status at Jezero for a season (Ls, deg) from the precomputed calendar
    (outputs/dust_calendar.json). Historical climatology, NOT a forecast."""
    lo = int((ls % 360) // 30 * 30)

    def pick(key):
        return next(c for c in calendar[key] if c["ls_from"] == lo)

    clim, normal, storm = pick("climatology_13_years"), pick("calendar_MY35_normal"), pick("calendar_MY34_storm")
    n_years = len(calendar["global_storms"])
    return {"ls": ls, "ls_bin": [lo, lo + 30],
            "status_13_years": clim["status"], "p90_13_years": clim["p90"],
            "years_nogo": clim["years_nogo"], "years_caution": clim["years_caution"],
            "normal_year_MY35": {"status": normal["status"], "p90": normal["p90"]},
            "storm_year_MY34": {"status": storm["status"], "p90": storm["p90"]},
            "global_storm_years": f"{sum(v['global_storm'] for v in calendar['global_storms'].values())} of {n_years}",
            "variable": calendar["variable"]["name"],
            "note": "historical climatology (13 Mars years), not a forecast"}


# ------------------------------------------------------------------ whole-planet table (dust for ANY click)
GLOBAL_TABLE = OUTPUTS / "dust_global.npz"


def build_global_table(settings, files=None):
    """Per grid cell (3 x 3 deg, whole planet) and per 30-deg Ls bin: the 90th-percentile and median
    dust value pooled over all Mars years, and the 90th percentile of each single year.
    Same definitions as the Jezero calendar, for every cell. Returns a dict of arrays."""
    var = setting(settings, "dust.variable")
    width = setting(settings, "dust.ls_bin_width")
    files = files or sorted(glob.glob(str(RAW["dust_kriged_dir"] / "*.nc")))
    years, ls_all, val_all, lat, lon = [], [], [], None, None
    for f in files:
        with xr.open_dataset(f, decode_times=False) as ds:
            years.append(int(re.search(r"MY(\d+)", f).group(1)))
            ls_all.append(ds["Ls"].values.astype(float))
            val_all.append(ds[var].values.astype("float32"))          # (sol, lat, lon)
            lat, lon = ds.latitude.values.astype(float), ds.longitude.values.astype(float)
    bins = ls_bins(width)
    shape = (len(bins), len(lat), len(lon))
    p90_all, med_all = np.full(shape, np.nan, "float32"), np.full(shape, np.nan, "float32")
    p90_year = np.full((len(years),) + shape, np.nan, "float32")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)               # all-NaN cells
        for b, (lo, hi) in enumerate(bins):
            parts = []
            for y, (ls, v) in enumerate(zip(ls_all, val_all)):
                sel = v[(ls >= lo) & (ls < hi)]
                if len(sel):
                    p90_year[y, b] = np.nanpercentile(sel, 90, axis=0)
                    parts.append(sel)
            pooled = np.concatenate(parts, axis=0)
            p90_all[b], med_all[b] = np.nanpercentile(pooled, 90, axis=0), np.nanmedian(pooled, axis=0)
    return {"years": np.array(years), "lat": lat, "lon": lon, "ls_from": np.array([b[0] for b in bins]),
            "p90_all": p90_all, "median_all": med_all, "p90_year": p90_year, "variable": np.array(var)}


def load_global_table(path=None):
    path = path or GLOBAL_TABLE
    if not path.exists():
        return None
    with np.load(path) as f:
        return {k: f[k] for k in f.files}


def dust_conditions_at(table, calendar, lon, lat, ls, go_max, caution_max):
    """Pure: dust status for a season at ANY place, from the grid cell nearest to (lon, lat).
    Same fields as dust_conditions plus grid_cell. Historical climatology, NOT a forecast."""
    lo = int((ls % 360) // 30 * 30)
    b = int(np.where(table["ls_from"] == lo)[0][0])
    i = int(np.argmin(np.abs(table["lat"] - lat)))
    lon180 = (lon + 180.0) % 360.0 - 180.0
    d = np.abs((table["lon"] - lon180 + 180.0) % 360.0 - 180.0)       # distance in longitude, wrap-aware
    j = int(np.argmin(d))
    years = [int(y) for y in table["years"]]
    per_year = {y: classify(float(table["p90_year"][k, b, i, j]), go_max, caution_max) for k, y in enumerate(years)}

    def one(y):
        k = years.index(y)
        return {"status": per_year[y], "p90": round(float(table["p90_year"][k, b, i, j]), 3)}

    storms = (calendar or {}).get("global_storms", {})
    return {"ls": ls, "ls_bin": [lo, lo + 30],
            "status_13_years": classify(float(table["p90_all"][b, i, j]), go_max, caution_max),
            "p90_13_years": round(float(table["p90_all"][b, i, j]), 3),
            "years_nogo": sorted(y for y, v in per_year.items() if v == NOGO),
            "years_caution": sorted(y for y, v in per_year.items() if v == CAUTION),
            "normal_year_MY35": one(35) if 35 in years else None,
            "storm_year_MY34": one(34) if 34 in years else None,
            "global_storm_years": f"{sum(v['global_storm'] for v in storms.values())} of {len(storms)}" if storms else None,
            "variable": str(table["variable"]),
            "grid_cell": {"lat": float(table["lat"][i]), "lon": float(table["lon"][j]),
                          "size_deg": abs(float(table["lat"][1] - table["lat"][0]))},
            "note": "historical climatology (13 Mars years), not a forecast"}


def run():
    s = load_settings()
    var = setting(s, "dust.variable")
    go_max, caution_max = setting(s, "dust.go_max"), setting(s, "dust.caution_max")
    thr = setting(s, "dust.global_storm_threshold")
    area_frac = setting(s, "dust.global_storm_area_fraction")
    min_sols = setting(s, "dust.global_storm_min_sols")
    band = setting(s, "dust.global_storm_lat_band")
    known = set(setting(s, "dust.known_global_storm_years"))
    width = setting(s, "dust.ls_bin_width")
    lon, lat = setting(s, "route.start_lon"), setting(s, "route.start_lat")
    lon180 = lon if lon <= 180 else lon - 360  # file longitudes run -180..177

    files = sorted(glob.glob(str(RAW["dust_kriged_dir"] / "*.nc")))
    years, storms = {}, {}
    for f in files:
        my = int(re.search(r"MY(\d+)", f).group(1))
        d = load_year(f, lon180, lat, var, band)
        ext = storm_extent(d["field"], d["area_w"], thr)
        storm_sols = ext > area_frac
        n = int(storm_sols.sum())
        info = {"storm_sols": n, "max_area_percent": round(100 * float(ext.max()), 1),
                "ls_of_max_area": round(float(d["ls"][ext.argmax()]), 1)}
        info["episodes"] = [{"ls_from": round(float(d["ls"][a]), 1), "ls_to": round(float(d["ls"][b]), 1),
                             "sols": int(b - a + 1),
                             "earth_from": _mjd_to_date(d["mjd"][a]), "earth_to": _mjd_to_date(d["mjd"][b])}
                            for a, b in episodes(storm_sols)]
        # one continuous episode must last long enough; two short storms do not add up to a global one
        info["longest_episode_sols"] = max([e["sols"] for e in info["episodes"]], default=0)
        info["global_storm"] = info["longest_episode_sols"] >= min_sols
        storms[my] = info
        years[my] = d
        del d["field"]

    any_year = next(iter(years.values()))
    cell_lat, cell_lon = any_year["cell"]
    bins = ls_bins(width)

    def year_calendar(my):
        d = years[my]
        return [{"ls_from": int(lo), "ls_to": int(hi), **bin_stats(d["ls"], d["jez"], lo, hi, go_max, caution_max)}
                for lo, hi in bins]

    all_ls = np.concatenate([years[m]["ls"] for m in years])
    all_v = np.concatenate([years[m]["jez"] for m in years])
    clim = []
    for lo, hi in bins:
        b = bin_stats(all_ls, all_v, lo, hi, go_max, caution_max)
        per_year = {m: classify(np.percentile(years[m]["jez"][(years[m]["ls"] >= lo) & (years[m]["ls"] < hi)], 90),
                                go_max, caution_max) for m in years}
        b["years_nogo"] = sorted(m for m, v in per_year.items() if v == NOGO)
        b["years_caution"] = sorted(m for m, v in per_year.items() if v == CAUTION)
        clim.append({"ls_from": int(lo), "ls_to": int(hi), **b})

    detected = {m for m, v in storms.items() if v["global_storm"]}
    rule_check = {"known_global_storm_years": sorted(known), "detected": sorted(detected),
                  "matches": detected == known,
                  "missed": sorted(known - detected), "extra": sorted(detected - known)}

    report = {
        "note": "Historical climatology from 13 Mars years (MY24-MY36). NOT a forecast.",
        "location": {"site_lon": lon, "site_lat": lat, "grid_cell_lat": cell_lat, "grid_cell_lon": cell_lon,
                     "grid_step_deg": any_year["grid_step"],
                     "caveat": "One 3x3 deg cell (~180 km) represents Jezero; local dust devils / small storms are not resolved."},
        "variable": {"name": var, "units": "1 (Pa/Pa)",
                     "meaning": "infrared (9.3 um) absorption column dust optical depth normalised to 610 Pa",
                     "also_reported": "cdodtot = same for the real column above the grid point",
                     "thresholds": {"go_max": go_max, "caution_max": caution_max,
                                    "bin_status_uses": "90th percentile of daily values in the Ls bin"}},
        "calendar_MY35_normal": year_calendar(35),
        "calendar_MY34_storm": year_calendar(34),
        "climatology_13_years": clim,
        "global_storms": {str(k): v for k, v in storms.items()},
        "global_storm_rule": {"threshold": thr, "area_fraction": area_frac, "min_sols": min_sols,
                              "lat_band_deg": band, "check": rule_check},
        "jezero_cdodtot_over_cdod610_median": round(float(np.nanmedian(
            np.concatenate([years[m]["jez_tot"] / years[m]["jez"] for m in years]))), 3),
        "_provenance": provenance(["dust_kriged_dir"], [
            "dust.variable", "dust.ls_bin_width", "dust.go_max", "dust.caution_max",
            "dust.global_storm_threshold", "dust.global_storm_area_fraction", "dust.global_storm_min_sols",
            "dust.global_storm_lat_band", "route.start_lon", "route.start_lat"], s),
    }
    write_json(report, "dust_calendar.json")
    np.savez_compressed(GLOBAL_TABLE, **build_global_table(s, files))   # dust for any click on the planet
    _print(report, years)
    _figures(report, years, go_max, caution_max)
    return report


def _print(r, years):
    loc = r["location"]
    print(f"Jezero site -> nearest grid cell {loc['grid_cell_lat']} N, {loc['grid_cell_lon']} E "
          f"({loc['grid_step_deg'][0]} x {loc['grid_step_deg'][1]} deg)")
    print(f"Variable {r['variable']['name']}; GO < {r['variable']['thresholds']['go_max']} <= CAUTION < "
          f"{r['variable']['thresholds']['caution_max']} <= NO-GO (on the bin's 90th percentile)")
    print("\n Ls bin   | MY35 normal          | MY34 storm           | 13 years: median / p90, NO-GO years")
    for a, b, c in zip(r["calendar_MY35_normal"], r["calendar_MY34_storm"], r["climatology_13_years"]):
        print(f" {a['ls_from']:>3}-{a['ls_to']:<3}  | {a['status']:<8} p90 {a['p90']:<6}| {b['status']:<8} p90 {b['p90']:<6}"
              f"| {c['median']:<5} / {c['p90']:<5} {['MY%d' % m for m in c['years_nogo']]}")
    print("\nGlobal storms (>{:.0f}% of 60S-60N above {} for >= {} sols):".format(
        100 * r["global_storm_rule"]["area_fraction"], r["global_storm_rule"]["threshold"],
        r["global_storm_rule"]["min_sols"]))
    for my, v in r["global_storms"].items():
        extra = "".join(f"\n      episode Ls {e['ls_from']}-{e['ls_to']} ({e['sols']} sols)"
                        + (f", Earth {e['earth_from']} to {e['earth_to']}" if e["earth_from"] != "not in file" else "")
                        for e in v["episodes"])
        print(f"  MY{my}: {'GLOBAL STORM' if v['global_storm'] else 'no global storm':<16} storm sols {v['storm_sols']:>3}, "
              f"max area {v['max_area_percent']:>5}% at Ls {v['ls_of_max_area']}{extra}")
    chk = r["global_storm_rule"]["check"]
    n = len(chk["detected"])
    print(f"  => {n} of {len(r['global_storms'])} years had a global storm "
          f"({100 * n / len(r['global_storms']):.0f}%); rule matches the literature: {chk['matches']}")
    print(f"\ncdodtot / cdod610 at Jezero: median {r['jezero_cdodtot_over_cdod610_median']} "
          f"(Jezero floor is below the 610 Pa reference level, so a bit more dust overhead)")


def _figures(r, years, go_max, caution_max):
    import matplotlib.pyplot as plt
    FIGURES.mkdir(exist_ok=True)
    fig, ax = plt.subplots(figsize=(12, 5))
    grid = np.arange(0, 360, 1.0)

    def by_ls(m):  # files may start at Ls 359.9 or end at Ls 0.0 (1-2 sols): sort so lines don't wrap
        o = np.argsort(years[m]["ls"])
        return years[m]["ls"][o], years[m]["jez"][o]

    stack = np.array([np.interp(grid, *by_ls(m)) for m in years])
    ax.fill_between(grid, np.nanmin(stack, 0), np.nanmax(stack, 0), color="#ccc", label="range of 13 Mars years")
    ax.plot(*by_ls(35), color="#1f77b4", lw=1.6, label="MY35 (normal year)")
    ax.plot(*by_ls(34), color="#d62728", lw=1.6, label="MY34 (2018 global storm)")
    ax.axhline(go_max, color="#2e8b57", ls="--", lw=1); ax.axhline(caution_max, color="#c0392b", ls="--", lw=1)
    ax.text(2, go_max, " GO limit", va="bottom", fontsize=8, color="#2e8b57")
    ax.text(2, caution_max, " CAUTION limit", va="bottom", fontsize=8, color="#c0392b")
    for x in range(0, 361, 30):
        ax.axvline(x, color="#eee", lw=0.6, zorder=0)
    ax.set_xlim(0, 360); ax.set_xticks(range(0, 361, 30))
    ax.set_xlabel("Ls (deg)  — 0 northern spring, 90 summer, 180 autumn, 270 winter")
    ax.set_ylabel("dust optical depth at Jezero (cdod610)")
    ax.set_title("Dust at Jezero: normal year vs storm year (Montabone kriged climatology; history, not forecast)")
    ax.legend(fontsize=8, loc="upper left")
    plt.tight_layout(); plt.savefig(FIGURES / "dust_my34_vs_my35.png", dpi=120); plt.close(fig)

    colors = {GO: 0, CAUTION: 1, NOGO: 2}
    mys = sorted(years)
    mat = np.array([[colors[bin_stats(years[m]["ls"], years[m]["jez"], lo, lo + 30, go_max, caution_max)["status"]]
                     for lo in range(0, 360, 30)] for m in mys])
    from matplotlib.colors import ListedColormap
    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.imshow(mat, cmap=ListedColormap(["#2e8b57", "#f0c419", "#c0392b"]), vmin=0, vmax=2, aspect="auto")
    ax.set_yticks(range(len(mys))); ax.set_yticklabels([f"MY{m}" + (" *" if r["global_storms"][str(m)]["global_storm"] else "")
                                                        for m in mys])
    ax.set_xticks(range(12)); ax.set_xticklabels([f"{lo}-{lo + 30}" for lo in range(0, 360, 30)], fontsize=8)
    ax.set_xlabel("Ls bin (deg)")
    ax.set_title("EVA dust status at Jezero per Ls bin (green GO / yellow CAUTION / red NO-GO). * = global storm year")
    plt.tight_layout(); plt.savefig(FIGURES / "dust_calendar_13_years.png", dpi=120); plt.close(fig)
    print("\nSaved outputs/dust_calendar.json, figures/dust_my34_vs_my35.png, figures/dust_calendar_13_years.png")


if __name__ == "__main__":
    run()
