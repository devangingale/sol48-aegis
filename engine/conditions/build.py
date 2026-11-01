"""Per-sol, climatology-based Mars conditions."""
from __future__ import annotations

import json
import math
import re
import tarfile
import tempfile
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np
import xarray as xr

from engine.config import settings
from engine.dose.model import fit_dose, load_omni, load_rad
from engine.dose.forecast import forecast_for_dates, compare_msfc
from engine.dose.place import dose_at

_PBS = ((.0071, 2.2353, 49.409), (.0057, 2.7543, 168.173), (.0039, 1.1177, 191.837),
        (.0037, 15.7866, 21.736), (.0021, 2.1354, 15.704), (.0020, 2.4694, 95.528), (.0018, 32.8493, 49.095))
_DUST_ARCHIVE_CACHE = {}


def _utc(d):
    if isinstance(d, date) and not isinstance(d, datetime):
        return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    if d.tzinfo is None:
        return d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def _julian_date(dt):
    return dt.timestamp() / 86400 + 2440587.5


def _mars_parameters(dt):
    # Mars24 currently uses TAI-UTC=37 s, hence TT-UTC=69.184 s.
    # The supported run dates (2026-2028) are before the next scheduled leap second.
    jdtt = _julian_date(_utc(dt)) + 69.184 / 86400
    delta = jdtt - 2451545.0
    m = math.radians((19.3871 + .52402073 * delta) % 360)
    afms = 270.3871 + .524038496 * delta
    pbs = sum(a * math.cos(math.radians(.985626 * delta / tau + phi)) for a, tau, phi in _PBS)
    eqc = ((10.691 + 3e-7 * delta) * math.sin(m) + .623 * math.sin(2*m) + .050 * math.sin(3*m) +
           .005 * math.sin(4*m) + .0005 * math.sin(5*m) + pbs)
    ls = (afms + eqc) % 360
    return jdtt, delta, m, ls


def mars_ls(datetime_utc) -> float:
    """Areocentric solar longitude (degrees), Mars24 algorithm."""
    return _mars_parameters(datetime_utc)[3]


def mars_sol_date(datetime_utc) -> float:
    """Mars Sol Date (MSD), using Mars24's mean solar date equation."""
    jdtt = _mars_parameters(datetime_utc)[0]
    return ((jdtt - 2405522.0028779) / 1.0274912517) % 1_000_000


def daylight_hours(lat_deg, ls_deg):
    """Ideal geometric daylight duration in Mars hours for a sol."""
    lat, ls = math.radians(lat_deg), math.radians(ls_deg)
    decl = math.asin(math.sin(math.radians(25.1919)) * math.sin(ls))
    x = -math.tan(lat) * math.tan(decl)
    if x <= -1:
        return 24.0
    if x >= 1:
        return 0.0
    return 24 * math.acos(x) / math.pi


def _nearest_longitude_index(longitudes, lon_east):
    lons = np.asarray(longitudes, dtype=float)
    delta = np.abs((lons - float(lon_east) + 180.) % 360. - 180.)
    return int(np.argmin(delta))


def _dust_archive_files(archive_name):
    root = Path(archive_name)
    if not root.is_file():
        raise FileNotFoundError(root)
    stat = root.stat()
    key = (str(root.resolve()), stat.st_size, stat.st_mtime_ns)
    if key in _DUST_ARCHIVE_CACHE:
        return _DUST_ARCHIVE_CACHE[key]
    cache_base = settings.paths().out / ".cache"
    cache_base.mkdir(parents=True, exist_ok=True)
    temporary = tempfile.TemporaryDirectory(prefix="aegis-dust-", dir=cache_base)
    tmp = Path(temporary.name)
    paths = []
    with tarfile.open(root, "r:gz") as archive:
        for member in archive.getmembers():
            match = re.search(r"MY(\d+)_", member.name)
            if not match or not (25 <= int(match.group(1)) <= 36) or not member.isfile():
                continue
            f = archive.extractfile(member)
            if f is None:
                continue
            path = tmp / Path(member.name).name
            path.write_bytes(f.read())
            paths.append(path)
    _DUST_ARCHIVE_CACHE[key] = (temporary, tuple(paths))
    return _DUST_ARCHIVE_CACHE[key]


@lru_cache(maxsize=16)
def _dust_bins(lat, lon_east, archive_name):
    root = Path(archive_name)
    _, paths = _dust_archive_files(archive_name)
    collected = {i: [] for i in range(0, 360, 15)}
    for path in paths:
        with xr.open_dataset(path) as ds:
            lons = np.asarray(ds.longitude.values)
            li = _nearest_longitude_index(lons, lon_east)
            lai = int(np.argmin(np.abs(np.asarray(ds.latitude.values) - lat)))
            lsvals = np.asarray(ds["Ls"].values)
            bins = (lsvals % 360 // 15 * 15).astype(int)
            cell = np.asarray(ds["cdodtot"].isel(latitude=lai, longitude=li).values)
            for b in collected:
                vals = cell[bins == b]
                collected[b].extend(vals[np.isfinite(vals)].tolist())
    return {b: (np.asarray(v, dtype=float)) for b, v in collected.items()}


def dust_by_ls(lat, lon_east, ls, dust_archive=None):
    """Return MY25-36 climatological CDODTOT statistics for the nearest 15° Ls bin."""
    root = Path(dust_archive or settings.paths().raw / "montabone_dust" / "krigedcdod_v2.tar.gz")
    target = int((ls % 360) // 15) * 15
    vals = _dust_bins(float(lat), float(lon_east), str(root)).get(target, np.array([]))
    if not len(vals):
        return {"mean": None, "p10": None, "p90": None, "source": "Montabone et al. MY25-36 cdodtot; 15° Ls bin"}
    return {"mean": float(np.mean(vals)), "p10": float(np.percentile(vals, 10)), "p90": float(np.percentile(vals, 90)),
            "source": "Montabone et al. MY25-36 cdodtot; 15° Ls bin"}


def _read_rdr_context(root):
    found = []
    for label in Path(root).rglob("*.LBL"):
        text = label.read_text(encoding="ascii", errors="ignore")
        for match in re.finditer(r"\^OBS(\d+)_TOT_DOSE_E_ELEMENT\s*=\s*\(\s*\"([^\"]+)\",\s*(\d+)", text):
            observation_index = int(match.group(1))
            data_path = label.parent / match.group(2)
            if not data_path.exists():
                continue
            offset = int(match.group(3)) - 1
            val = float(data_path.read_bytes()[offset:offset + 7].strip())
            start = re.search(r"START_TIME\s*=\s*(?:\"([^\"]+)\"|([^\s]+))", text)
            per_obs = re.search(rf"OBS{observation_index:03d}_START_TIME\s*=\s*(?:\"([^\"]+)\"|([^\s]+))", text)
            obs_time = (per_obs.group(1) or per_obs.group(2)) if per_obs else ((start.group(1) or start.group(2)) if start else None)
            found.append({"value_ugy_h": val, "observation_time": obs_time, "observation_index": observation_index,
                          "label": "RAD detector E absorbed dose rate", "source": "MSL RAD RDR DOSIMETRY_TOTAL_DOSE_E"})
    if not found:
        return None
    return max(found, key=lambda row: (row.get("observation_time") or "", row.get("observation_index", -1)))


def _condition_solar_inputs(model, omni, forecast, sols):
    """Prepend observed solar history and align forecast bounds to condition dates."""
    if not sols:
        return [], np.asarray([]), (np.asarray([]), np.asarray([])), 0
    monthly = {f["date"][:7]: f for f in forecast}
    observed = {_utc(datetime(d.year, d.month, d.day)).date(): float(v)
                for d, v in zip(omni[0], omni[1]) if np.isfinite(v) and v < 999}
    start = sols[0]
    history_start = start - timedelta(days=model.lag_days + 13)
    history_dates = []
    current = history_start
    while current < start:
        history_dates.append(current)
        current += timedelta(days=1)
    dates = history_dates + list(sols)
    values, lows, highs = [], [], []
    for d in dates:
        actual = observed.get(d.date()) if d < start else None
        if actual is not None:
            values.append(actual)
            lows.append(actual)
            highs.append(actual)
        else:
            record = monthly[d.strftime("%Y-%m")]
            values.append(float(record["solar_index"]))
            lows.append(float(record["low"]))
            highs.append(float(record["high"]))
    return dates, np.asarray(values), (np.asarray(lows), np.asarray(highs)), len(history_dates)


def conditions(site_name, lat, lon_east, z_m, start_date, n_sols):
    """Build per-sol conditions, all labelled as a climatology-based forecast."""
    cfg = settings.load_settings()
    settings.require(cfg, "dose_kappa", "dose_p0_pa", "dose_d0", "z_gale_m", "scale_height_m", "dose_p_valid", "dose_cycle_years")
    get = lambda k: settings.value(cfg, k)
    p = settings.paths()
    rad = load_rad(p.raw / "msl_rad_dose" / "doseE_sol_filter_update.txt")
    omni = load_omni(p.raw / "omni" / "omni_01_av.dat")
    model = fit_dose(rad, omni)
    start = start_date if isinstance(start_date, date) else date.fromisoformat(str(start_date)[:10])
    start_dt = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    sols = [start_dt + timedelta(days=i * 1.0274912517) for i in range(n_sols)]
    solar_dates, solar_values = omni[0], omni[1]
    swpc_path = p.raw / "solar_forecast" / "predicted-solar-cycle.json"
    swpc = json.loads(swpc_path.read_text(encoding="utf-8"))
    msfc_crosscheck = compare_msfc(swpc, p.raw / "solar_forecast" / "msfc_oct2026ssn-prd.txt",
                                   p.raw / "solar_forecast" / "msfc_oct2026f10-prd.txt")
    history_start = sols[0] - timedelta(days=model.lag_days + 13)
    first_history_month = history_start.strftime("%Y-%m")
    last_month = sols[-1].strftime("%Y-%m")
    solar_months = [date.fromisoformat(row["time-tag"] + "-01") for row in swpc
                    if first_history_month <= row["time-tag"] <= last_month]
    solar_months.extend(date(d.year, d.month, 1) for d in sols
                        if date(d.year, d.month, 1) not in solar_months)
    forecast = forecast_for_dates(solar_months, swpc, rad_dates=solar_dates, rad_solar=solar_values,
                                  record_min=model.record_min, record_max=model.record_max)
    model_dates, solar, solar_bounds, history_count = _condition_solar_inputs(model, omni, forecast, sols)
    dose_all, dlo_all, dhi_all = model.predict(model_dates, solar, solar_bounds=solar_bounds)
    dose, dlo, dhi = dose_all[history_count:], dlo_all[history_count:], dhi_all[history_count:]
    monthly = {f["date"][:7]: f for f in forecast}
    per_sol = []
    for i, d in enumerate(sols):
        ls = mars_ls(d)
        dust = dust_by_ls(lat, lon_east, ls)
        # Place scaling is applied to the modeled Gale solar response; outside-envelope uncertainty expands.
        dose_d0 = get("dose_d0")
        elev_scale, outside = dose_at(z_m, dose_d0, get("dose_kappa"), get("dose_p0_pa"),
                                      get("z_gale_m"), get("scale_height_m"), get("dose_p_valid"))
        elevation_delta = elev_scale - dose_d0
        mean, lo, hi = float(dose[i] + elevation_delta), float(dlo[i] + elevation_delta), float(dhi[i] + elevation_delta)
        f = monthly[d.strftime("%Y-%m")]
        if f["label"] != "forecast":
            # The analogue's dose band spans the complete RAD era, by design.
            lo, hi = model.record_min + elevation_delta, model.record_max + elevation_delta
        if outside:
            width = max(mean - lo, hi - mean, 1.96 * model.residual_sd)
            lo, hi = mean - 2 * width, mean + 2 * width
        per_sol.append({"date": d.isoformat(), "ls": ls, "daylight_h": daylight_hours(lat, ls), "dust_tau": dust,
                        "dose_ugy_day": {"mean": mean, "lo": lo, "hi": hi, "source": "MSL RAD + OMNI solar model; pressure-scaled from Gale"},
                        "mars_sol_date": mars_sol_date(d),
                        "mars_sol_date_source": "Allison & McEwen 2000; NASA GISS Mars24",
                        "ls_source": "Allison & McEwen 2000; NASA GISS Mars24",
                        "daylight_source": "Allison & McEwen 2000 solar declination and geometric day length",
                        "source": "forecast from climatology"})
    rdr = _read_rdr_context(p.raw / "msl_rad_rdr")
    donki_path = p.raw / "donki"
    events = []
    for file in donki_path.rglob("*.json"):
        try:
            rows = json.loads(file.read_text(encoding="utf-8"))
            if isinstance(rows, list):
                retrieved = datetime.now(timezone.utc).isoformat()
                events.extend({**event, "observation_time": event.get("startTime") or event.get("eventTime") or event.get("beginTime") or
                               event.get("closeApproachDate") or event.get("eventDate"),
                               "retrieval_time": retrieved, "source": "NASA DONKI"} for event in rows if isinstance(event, dict))
        except (OSError, json.JSONDecodeError):
            continue
    return {"site_name": site_name, "label": "forecast from climatology", "per_sol": per_sol,
            "context": {"rad_rdr_latest": rdr, "rad_rdr_status": "available" if rdr else "unavailable at build time",
                        "donki_events": events, "donki_status": "available" if events else "unavailable at build time",
                        "retrieval_time": datetime.now(timezone.utc).isoformat(), "retrieval_time_source": "local build time UTC",
                        "donki_source": "NASA DONKI cached at build time", "source": "MSL RAD RDR and NASA DONKI",
                        "msfc_crosscheck": msfc_crosscheck}}


def main():
    p = settings.paths()
    cfg = settings.load_settings()
    jezero_z = settings.value(cfg, "dose_jezero_z_m")
    gale_z = settings.value(cfg, "z_gale_m")
    try:
        from data.prep import grid
        elevation = grid.read_layer("elevation_m")
        jezero_z = float(elevation[grid.cell_of(18.4446, 77.4509)])
        gale_z = float(elevation[grid.cell_of(-4.5896, 137.4417)])
    except (ImportError, FileNotFoundError, IndexError, ValueError, RuntimeError):
        pass
    result = {}
    for name, lat, lon, z in (("Jezero", 18.4446, 77.4509, jezero_z), ("Gale", -4.5896, 137.4417, gale_z)):
        result[name] = conditions(name, lat, lon, z, date(2026, 11, 14), 669)
    target = p.out / "conditions.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
