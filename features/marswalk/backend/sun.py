"""Phase 6: sun and lighting at the Marswalk base, using marstime (Mars24 algorithm).

Concepts
- Sol: one Mars day = 24 h 39 min 35 s of Earth time. Mars clocks split it into 24 "Mars hours"
  (1 Mars hour = 1.0275 Earth hours). Walking times in this project are EARTH hours.
- LMST (local mean solar time): Mars clock time at our longitude; 12:00 = average noon.
  LTST (local true solar time): 12:00 = the moment the sun is highest that sol.
- Solar elevation: angle of the sun above a flat horizon (0 = on the horizon, 90 = overhead).
  Crater-rim horizons are ignored here (flat horizon assumed).
- marstime expects WEST longitude: west = 360 - east.
"""
import datetime as dt
import json

import marstime as mt
import numpy as np

from backend.io_utils import FIGURES, OUTPUTS, load_settings, provenance, setting, write_json

UNIX0 = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
SOL_S = 88775.244          # Earth seconds in one sol (Allison & McEwen 2000)
MARS_HOUR_EARTH_H = SOL_S / 86400.0


def j2000_ott(t):
    """UTC datetime -> days since J2000 in Terrestrial Time (what marstime functions take)."""
    ms = (t - UNIX0).total_seconds() * 1000.0
    return mt.j2000_offset_tt(mt.julian_tt(mt.julian(ms)))


def date_of_ls(target_ls, mars_year, start=dt.datetime(1955, 4, 11, tzinfo=dt.timezone.utc)):
    """UTC instant (to ~1 min) when Ls reaches target_ls in the given Mars Year."""
    # coarse: step 1 Earth day from a rough guess of the year start (MY1 began 1955-04-11)
    t = start + dt.timedelta(days=(mars_year - 1) * 686.97 - 5)
    while not (int(mt.Mars_Year(j2000_ott(t))) == mars_year and mt.Mars_Ls(j2000_ott(t)) >= target_ls):
        t += dt.timedelta(days=1)
        if t > start + dt.timedelta(days=mars_year * 686.97 + 30):
            raise ValueError(f"Ls {target_ls} not found in MY{mars_year}")
    lo, hi = t - dt.timedelta(days=1), t                # refine by bisection
    while (hi - lo) > dt.timedelta(minutes=1):
        mid = lo + (hi - lo) / 2
        if int(mt.Mars_Year(j2000_ott(mid))) == mars_year and mt.Mars_Ls(j2000_ott(mid)) >= target_ls:
            hi = mid
        else:
            lo = mid
    return hi


def sol_curve(t_in_sol, east_lon, lat, step_min=1.0):
    """Sample one full sol (local midnight to midnight, LMST) that contains t_in_sol."""
    west = (360.0 - east_lon) % 360.0
    lmst_now = mt.Local_Mean_Solar_Time(west, j2000_ott(t_in_sol))
    t0 = t_in_sol - dt.timedelta(seconds=lmst_now * 3600.0 * MARS_HOUR_EARTH_H)  # back to LMST 00:00
    n = int(SOL_S / 60.0 / step_min) + 1
    times = [t0 + dt.timedelta(minutes=i * step_min) for i in range(n)]
    o = [j2000_ott(t) for t in times]
    return {
        "utc": times,
        "elev": np.array([mt.solar_elevation(west, lat, x) for x in o]),
        "azim": np.array([mt.solar_azimuth(west, lat, x) for x in o]),
        "lmst": np.array([mt.Local_Mean_Solar_Time(west, x) for x in o]),
        "ltst": np.array([mt.Local_True_Solar_Time(west, x) for x in o]),
        "ls": float(mt.Mars_Ls(o[len(o) // 2])),
    }


def window(elev, min_elev):
    """Longest continuous run of samples with elev >= min_elev -> (first, last) index or None."""
    ok = elev >= min_elev
    best, start = None, None
    for i, f in enumerate(list(ok) + [False]):
        if f and start is None:
            start = i
        if not f and start is not None:
            if best is None or i - 1 - start > best[1] - best[0]:
                best = (start, i - 1)
            start = None
    return best


def _hhmm(h):
    h = h % 24
    return f"{int(h):02d}:{int(round((h % 1) * 60)) % 60:02d}"


def describe(curve, min_elev, step_min=1.0):
    e = curve["elev"]
    w = window(e, min_elev)
    day = window(e, 0.0)
    out = {
        "ls": round(curve["ls"], 2),
        "max_elevation_deg": round(float(e.max()), 2),
        "noon_lmst": _hhmm(curve["lmst"][int(e.argmax())]),
        "daylight_earth_h": round(float((e > 0).sum()) * step_min / 60, 2),
        "sunrise_lmst": _hhmm(curve["lmst"][day[0]]) if day else None,
        "sunset_lmst": _hhmm(curve["lmst"][day[1]]) if day else None,
    }
    if w:
        a, b = w
        out.update({
            "window_earth_h": round((b - a) * step_min / 60, 2),
            "window_start_lmst": _hhmm(curve["lmst"][a]), "window_end_lmst": _hhmm(curve["lmst"][b]),
            "window_start_utc": curve["utc"][a].isoformat(timespec="minutes"),
            "window_end_utc": curve["utc"][b].isoformat(timespec="minutes"),
            "sun_azimuth_at_start_deg": round(float(curve["azim"][a]), 1),
            "sun_azimuth_at_end_deg": round(float(curve["azim"][b]), 1),
        })
    else:
        out["window_earth_h"] = 0.0
    return out


def sun_conditions(lon, lat, mars_year, ls, min_elev, step_min=1.0, return_curve=False):
    """Pure: sun on the sol when Ls is reached in the given Mars Year at (lon, lat east-positive).
    Daylight, sunrise/sunset and the EVA window (sun >= min_elev), in Earth hours and LMST."""
    t = date_of_ls(ls, int(mars_year))
    curve = sol_curve(t, lon, lat, step_min=step_min)
    out = describe(curve, min_elev, step_min=step_min)
    out.update({"mars_year": int(mars_year), "target_ls": ls, "utc_when_ls_reached": t.isoformat(timespec="minutes")})
    return (out, curve) if return_curve else out


def run():
    s = load_settings()
    lon, lat = setting(s, "route.start_lon"), setting(s, "route.start_lat")
    min_elev = setting(s, "sun.min_elevation")
    ls_t, my = setting(s, "sun.target_ls"), int(setting(s, "sun.mars_year"))

    main, curve = sun_conditions(lon, lat, my, ls_t, min_elev, return_curve=True)
    sens = {str(m): describe(curve, m)["window_earth_h"] for m in (10, 15, 20, 30)}

    # EVA durations to compare with (Earth hours) from earlier phases, if present
    eva_needs = {}
    try:
        sci = json.loads((OUTPUTS / "science_report.json").read_text(encoding="utf-8"))
        eva_needs = {f"{r['stops']}_stops": r["total_h"] for r in sci["stops_vs_time"]}
        eva_needs["route"] = sci["route"]
    except FileNotFoundError:
        pass

    dust_status = {}
    try:
        dc = json.loads((OUTPUTS / "dust_calendar.json").read_text(encoding="utf-8"))
        dust_status = {c["ls_from"]: c["status"] for c in dc["climatology_13_years"]}
    except FileNotFoundError:
        pass

    season = []
    for lo in range(0, 360, 30):
        tt = date_of_ls(lo + 15, my)
        d = describe(sol_curve(tt, lon, lat, step_min=2.0), min_elev, step_min=2.0)
        season.append({"ls_from": lo, "ls_to": lo + 30, "date_utc_mid": tt.date().isoformat(),
                       "daylight_earth_h": d["daylight_earth_h"], "window_earth_h": d["window_earth_h"],
                       "max_elevation_deg": d["max_elevation_deg"], "dust_status_13yr": dust_status.get(lo)})

    report = {
        "site": {"lon_east": lon, "lat": lat, "horizon": "flat (crater rim not modelled)"},
        "chosen_sol": main,
        "window_by_min_elevation_earth_h": sens,
        "eva_durations_earth_h": eva_needs,
        "season_mars_year": my,
        "season": season,
        "notes": ["Times in Earth hours unless marked LMST (Mars clock, 1 Mars hour = 1.0275 Earth h).",
                  "Sun geometry only: dust dims the light but does not change the sun's position."],
        "_provenance": provenance([], ["sun.min_elevation", "sun.target_ls", "sun.mars_year",
                                       "sun.time_library", "route.start_lon", "route.start_lat"], s),
    }
    write_json(report, "sun.json")
    _print(report, my)
    _figures(curve, main, season, min_elev, my)
    return report


def _print(r, my):
    m = r["chosen_sol"]
    print(f"Sol at Ls {m['target_ls']} of MY{my}: {m['utc_when_ls_reached'][:10]} (UTC)")
    print(f"  sunrise {m['sunrise_lmst']}  noon {m['noon_lmst']}  sunset {m['sunset_lmst']} (LMST); "
          f"daylight {m['daylight_earth_h']} Earth h; max sun elevation {m['max_elevation_deg']} deg")
    if m["window_earth_h"]:
        print(f"  EVA window (sun >= {r['_provenance']['settings_used']['sun.min_elevation']['value']} deg): "
              f"{m['window_start_lmst']}-{m['window_end_lmst']} LMST = {m['window_earth_h']} Earth h "
              f"(UTC {m['window_start_utc'][11:]} - {m['window_end_utc'][11:]})")
    print("  window length vs minimum sun angle: " +
          ", ".join(f"{k} deg -> {v} h" for k, v in r["window_by_min_elevation_earth_h"].items()))
    if r["eva_durations_earth_h"]:
        e = r["eva_durations_earth_h"]
        w = m["window_earth_h"]
        print(f"  EVA needs ({e['route']}): " + ", ".join(
            f"{k.split('_')[0]} stops {v} h {'fits' if v <= w else 'TOO LONG'}" for k, v in e.items() if k != "route"))
    print(f"\n  Season (MY{my}):  Ls bin | date (mid) | daylight h | window h | dust (13 yr)")
    for x in r["season"]:
        print(f"   {x['ls_from']:>3}-{x['ls_to']:<3} | {x['date_utc_mid']} | {x['daylight_earth_h']:>5} | "
              f"{x['window_earth_h']:>5} | {x['dust_status_13yr']}")


def _figures(curve, main, season, min_elev, my):
    import matplotlib.pyplot as plt
    FIGURES.mkdir(exist_ok=True)
    fig, ax = plt.subplots(1, 2, figsize=(14, 4.8), gridspec_kw={"width_ratios": [1.3, 1]})
    o = np.argsort(curve["lmst"])
    ax[0].plot(curve["lmst"][o], curve["elev"][o], color="#e69500", lw=2)
    ax[0].axhline(0, color="#555", lw=0.8); ax[0].axhline(min_elev, color="#2e8b57", ls="--", lw=1)
    ok = curve["elev"][o] >= min_elev
    ax[0].fill_between(curve["lmst"][o], -10, 90, where=ok, color="#2e8b57", alpha=0.12,
                       label=f"EVA window: sun >= {min_elev} deg ({main['window_earth_h']} Earth h)")
    ax[0].set_xlim(0, 24); ax[0].set_ylim(-10, 90); ax[0].set_xticks(range(0, 25, 3))
    ax[0].set_xlabel("Mars local mean solar time (LMST, Mars hours)"); ax[0].set_ylabel("sun elevation (deg)")
    ax[0].set_title(f"Sun at Jezero, Ls {main['target_ls']} MY{my} ({main['utc_when_ls_reached'][:10]})")
    ax[0].legend(fontsize=8, loc="upper left")

    colors = {"GO": "#2e8b57", "CAUTION": "#f0c419", "NO-GO": "#c0392b", None: "#999"}
    x = [f"{v['ls_from']}-{v['ls_to']}" for v in season]
    ax[1].bar(x, [v["daylight_earth_h"] for v in season], color="#ddd", label="daylight")
    ax[1].bar(x, [v["window_earth_h"] for v in season], color=[colors[v["dust_status_13yr"]] for v in season],
              label="EVA window (colour = 13-yr dust status)")
    ax[1].set_ylabel("Earth hours per sol"); ax[1].set_xlabel("Ls bin (deg)")
    ax[1].tick_params(axis="x", labelsize=7, rotation=45)
    ax[1].set_title("Daylight and EVA window through the year"); ax[1].legend(fontsize=7, loc="lower left")
    plt.tight_layout(); plt.savefig(FIGURES / "sun_eva_window.png", dpi=120); plt.close(fig)
    print("\nSaved outputs/sun.json, figures/sun_eva_window.png")


if __name__ == "__main__":
    run()
