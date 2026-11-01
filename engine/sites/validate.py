"""Zone-unit validation against the 2015 EZ register and landed points."""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
from scipy.ndimage import maximum_filter

from data.prep.grid import GRID, cell_of
from engine.config.settings import load_settings, value
from engine.sites.candidates import haversine_km
from engine.sites.known import KnownSite, load_known_sites


@dataclass(frozen=True)
class ValidationReport:
    ez_median_pct: float
    ez_above_median: bool
    ez_auc: float
    ez_recall_top_k: dict[str, float]
    ez_auc_matched: float
    ez_auc_ci95: tuple[float, float]
    ez_auc_matched_ci95: tuple[float, float]
    jezero_vetoed: bool
    gale_vetoed: bool
    landed_checked: list[str]
    failures: list[str]
    ez_passing_count: int
    ez_count: int
    all_median_pct: float

    def to_dict(self) -> dict:
        return asdict(self)


def _auc_one(pos: float, controls: np.ndarray) -> float:
    controls = controls[np.isfinite(controls)]
    if controls.size == 0 or not np.isfinite(pos):
        return float("nan")
    lo = np.searchsorted(controls, pos, side="left")
    hi = np.searchsorted(controls, pos, side="right")
    return float((lo + 0.5 * (hi - lo)) / controls.size)


def _zone_scores(score: np.ndarray, passed: np.ndarray, radius: int) -> np.ndarray:
    values = np.where(passed & np.isfinite(score), score, -np.inf).astype(np.float32, copy=False)
    if radius <= 0:
        return values
    yy, xx = np.ogrid[-radius:radius + 1, -radius:radius + 1]
    footprint = (xx * xx + yy * yy) <= radius * radius
    padded = np.pad(values, ((radius, radius), (radius, radius)), mode="wrap")
    # Latitude does not wrap: edge padding is corrected after filtering by using the unpadded rows.
    padded[:radius, :] = -np.inf
    padded[-radius:, :] = -np.inf
    filtered = maximum_filter(padded, footprint=footprint, mode="constant", cval=-np.inf)
    result = filtered[radius:-radius, radius:-radius]
    # The validation contract gives zones with no passing cell a zero score.
    result[~np.isfinite(result)] = 0.0
    return result


def _edge_distance_deg(point: KnownSite, lat: float, lon: float) -> float:
    half = GRID.res / 2
    dlat = max(abs(lat - point.lat) - half, 0.0)
    dlon = max(abs((lon - point.lon_east + 180) % 360 - 180) - half, 0.0) * np.cos(np.radians(point.lat))
    return float(np.hypot(dlat, dlon))


def landed_check(passed: np.ndarray, landed: list[KnownSite]) -> list[str]:
    rows, cols = passed.shape
    result = []
    for site in landed:
        if site.lat < GRID.lat_top - rows * GRID.res or site.lat >= GRID.lat_top:
            result.append(f"{site.name}: outside_grid")
            continue
        r0, c0 = cell_of(site.lat, site.lon_east)
        radius = site.precision_deg
        k = int(np.ceil(radius / GRID.res)) + 1
        best = float("inf")
        for r in range(max(0, r0 - k), min(rows, r0 + k + 1)):
            lat, _ = (GRID.lat_top - (r + 0.5) * GRID.res, 0)
            for c_unwrapped in range(c0 - k, c0 + k + 1):
                c = c_unwrapped % cols
                if passed[r, c]:
                    lon = (GRID.lon_left + (c_unwrapped + 0.5) * GRID.res) % 360
                    best = min(best, _edge_distance_deg(site, lat, lon))
        if best <= radius:
            result.append(f"{site.name}: pass (edge_distance={best:.5f}Â°, precision={radius:.5f}Â°, cell_passed={bool(passed[r0,c0])})")
        else:
            result.append(f"{site.name}: vetoed (edge_distance={best:.5f}Â° > precision={radius:.5f}Â°, cell_passed={bool(passed[r0,c0])})")
    return result


def validate(sites: list[dict], grid_pct: np.ndarray, passed: np.ndarray,
             settings: dict | None = None, known_sites: list[KnownSite] | None = None,
             seed: int = 42, bootstrap_draws: int = 5000) -> ValidationReport:
    """Score EZ and matched controls on the best passing cell within zone radius r."""
    s = load_settings() if settings is None else settings
    known = known_sites if known_sites is not None else load_known_sites(__import__("pathlib").Path(__file__).parents[2] / "data" / "known_sites.csv")
    score = np.asarray(grid_pct, dtype=np.float32)
    if score.shape != passed.shape or score.ndim != 2:
        raise ValueError("grid_pct and passed must be same-shape 2-D arrays")
    radius = int(value(s, "validation_zone_radius_cells"))
    zone = _zone_scores(score, passed, radius)
    row_lats = GRID.lat_top - (np.arange(score.shape[0], dtype=np.float64) + 0.5) * GRID.res
    latitude = np.broadcast_to(row_lats[:, None], score.shape)
    in_grid = np.abs(latitude) <= float(value(s, "lat_max_deg"))
    finite = np.isfinite(zone) & in_grid
    controls = np.sort(zone[finite])
    ez_by_cell = {}
    for site in known:
        if site.kind == "ez" and -60 <= site.lat < 60:
            ez_by_cell.setdefault(cell_of(site.lat, site.lon_east), site)
    ez_cells = list(ez_by_cell)
    ez_scores = np.asarray([zone[r, c] for r, c in ez_cells], dtype=np.float64)
    ez_scores[~np.isfinite(ez_scores)] = 0.0
    per_auc = np.asarray([_auc_one(float(v), controls) for v in ez_scores])
    ez_auc = float(np.nanmean(per_auc))

    bins = value(s, "validation_match_bins")
    lat_bin_size = float(bins["lat_deg"])
    elev_bin_size = float(bins["elev_m"])
    elev = None
    if isinstance(sites, dict) and "elevation_m" in sites and isinstance(sites["elevation_m"], np.ndarray):
        elev = sites["elevation_m"]
    if elev is None:
        from data.prep.grid import read_layer
        elev = read_layer("elevation_m")
    lat_bin = np.floor(latitude / lat_bin_size)
    elev_bin = np.floor(elev / elev_bin_size)
    matched_auc = []
    for (r, c), pos in zip(ez_cells, ez_scores):
        mask = finite & (lat_bin == lat_bin[r, c]) & (elev_bin == elev_bin[r, c])
        ctrls = np.sort(zone[mask])
        matched_auc.append(_auc_one(float(pos), ctrls))
    matched_auc = np.asarray(matched_auc, dtype=np.float64)
    ez_auc_matched = float(np.nanmean(matched_auc))
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(ez_cells), size=(bootstrap_draws, len(ez_cells)))
    ci = tuple(float(x) for x in np.percentile(np.nanmean(per_auc[draws], axis=1), [2.5, 97.5]))
    ci_matched = tuple(float(x) for x in np.percentile(np.nanmean(matched_auc[draws], axis=1), [2.5, 97.5]))
    all_scores = zone[finite]
    ez_median = float(np.median(ez_scores))
    all_median = float(np.median(all_scores))
    recalls = {}
    for k in (5, 10, 20):
        cutoff = float(np.percentile(all_scores, 100 - k))
        recalls[str(k)] = float(np.mean(ez_scores >= cutoff))
    landed = landed_check(passed, [site for site in known if site.kind == "landed"])
    index = {site.name.lower(): site for site in known}
    jezero = next((v for k, v in index.items() if "jezero" in k), None)
    gale = next((v for k, v in index.items() if "gale crater" in k), None)
    jezero_vetoed = True if jezero is None else not bool(passed[cell_of(jezero.lat, jezero.lon_east)])
    gale_vetoed = True if gale is None else not bool(passed[cell_of(gale.lat, gale.lon_east)])
    failures = []
    if not ez_median > all_median:
        failures.append(f"ez_above_median failed: EZ median {ez_median:.4f} <= all-cell median {all_median:.4f}")
    auc_min = float(value(s, "validation_auc_min"))
    matched_min = float(value(s, "validation_auc_matched_min"))
    if ez_auc < auc_min:
        failures.append(f"plain AUC {ez_auc:.4f} below {auc_min:.2f}; 95% CI [{ci[0]:.4f}, {ci[1]:.4f}]")
    if ez_auc_matched < matched_min:
        failures.append(f"matched AUC {ez_auc_matched:.4f} below {matched_min:.2f}; 95% CI [{ci_matched[0]:.4f}, {ci_matched[1]:.4f}]")
    if jezero_vetoed:
        failures.append("Jezero vetoed")
    if gale_vetoed:
        failures.append("Gale vetoed")
    return ValidationReport(ez_median, ez_median > all_median, ez_auc, recalls, ez_auc_matched,
                            ci, ci_matched, jezero_vetoed, gale_vetoed, landed, failures,
                            int(np.count_nonzero(ez_scores > 0)), len(ez_cells), all_median)
