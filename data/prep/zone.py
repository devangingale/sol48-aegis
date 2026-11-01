"""Great-circle exploration-zone operations and site-level CRISM summaries."""
from __future__ import annotations

import json
import math
import re
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
from scipy.ndimage import maximum_filter1d
from scipy.spatial import cKDTree

from engine.config.settings import load_settings, paths, require, value
from data.prep.grid import GRID, lat_of_rows, lon_of_cols


MARS_RADIUS_KM = 3396.19
CRISM_BANDS = ("D2300", "BD1900_2", "MIN2250", "SINDEX2", "MIN2295_2480", "OLINDEX3")
_HALF_WIDTH_CACHE: dict[tuple[float, int, int], list[list[tuple[int, int]]]] = {}


def disk_half_widths(radius_km: float, rows: int = GRID.rows, cols: int = GRID.cols) -> list[list[tuple[int, int]]]:
    """Return (row offset, column half-width) pairs for centre-to-centre spherical disks."""
    if radius_km < 0 or not math.isfinite(radius_km):
        raise ValueError("radius_km must be finite and non-negative")
    key = (float(radius_km), rows, cols)
    cached = _HALF_WIDTH_CACHE.get(key)
    if cached is not None:
        return cached
    res = GRID.res
    lats = GRID.lat_top - (np.arange(rows, dtype=np.float64) + 0.5) * res
    max_dr = int(math.ceil(radius_km / (MARS_RADIUS_KM * math.radians(res))))
    sin_radius = math.sin(radius_km / (2.0 * MARS_RADIUS_KM)) ** 2
    result: list[list[tuple[int, int]]] = []
    for row, lat0 in enumerate(lats):
        lat0r = math.radians(float(lat0))
        row_pairs = []
        for dr in range(-max_dr, max_dr + 1):
            other = row + dr
            if not 0 <= other < rows:
                continue
            lat1r = math.radians(float(lats[other]))
            delta = sin_radius - math.sin((lat1r - lat0r) / 2.0) ** 2
            if delta < 0:
                continue
            denom = math.cos(lat0r) * math.cos(lat1r)
            if denom <= 0:
                dc = cols // 2
            else:
                sin_lon = min(1.0, max(0.0, delta / denom))
                dlon = 2.0 * math.asin(math.sqrt(sin_lon))
                dc = min(cols // 2, int(math.floor(math.degrees(dlon) / res + 1e-12)))
            row_pairs.append((dr, dc))
        result.append(row_pairs)
    _HALF_WIDTH_CACHE[key] = result
    return result


def _row_window(row: np.ndarray, width: int) -> np.ndarray:
    """Sum inclusive circular windows of half-width for every column."""
    if width == 0:
        return row.astype(np.float64, copy=False)
    if width >= row.size // 2:
        return np.full(row.size, row.sum(dtype=np.float64), dtype=np.float64)
    padded = np.concatenate((row[-width:], row, row[:width])).astype(np.float64, copy=False)
    prefix = np.empty(padded.size + 1, dtype=np.float64)
    prefix[0] = 0.0
    np.cumsum(padded, dtype=np.float64, out=prefix[1:])
    return prefix[2 * width + 1:2 * width + 1 + row.size] - prefix[:row.size]


def disk_focal(a: np.ndarray, radius_km: float, op: str) -> np.ndarray:
    """Apply a true spherical disk statistic with longitude wrapping.

    NaNs are ignored for mean/count/frac. ``frac`` is the mean of valid input values.
    ``nunique`` counts non-zero finite category values present anywhere in each disk.
    """
    if op not in {"mean", "max", "count", "nunique", "frac"}:
        raise ValueError(f"Unknown focal operation: {op}")
    arr = np.asarray(a)
    if arr.ndim != 2:
        raise ValueError("a must be a 2-D array")
    rows, cols = arr.shape
    pairs = disk_half_widths(radius_km, rows, cols)
    if op == "nunique":
        valid = np.isfinite(arr) if np.issubdtype(arr.dtype, np.floating) else np.ones(arr.shape, bool)
        categories = np.unique(arr[valid])
        categories = categories[categories != 0]
        out = np.zeros(arr.shape, dtype=np.float32)
        for category in categories:
            out += (disk_focal((arr == category).astype(np.float32), radius_km, "max") > 0).astype(np.float32)
        return out

    out = np.full((rows, cols), -np.inf if op == "max" else 0.0, dtype=np.float64)
    counts = np.zeros((rows, cols), dtype=np.float64) if op in {"mean", "frac"} else None
    for row, row_pairs in enumerate(pairs):
        if op == "max":
            target = out[row]
            for dr, dc in row_pairs:
                source = np.asarray(arr[row + dr], dtype=np.float64)
                if np.issubdtype(arr.dtype, np.floating):
                    source = np.where(np.isfinite(source), source, -np.inf)
                if dc:
                    window = maximum_filter1d(source, size=2 * dc + 1, mode="wrap")
                else:
                    window = source
                np.maximum(target, window, out=target)
        else:
            total = out[row]
            nvalid = counts[row] if counts is not None else None
            for dr, dc in row_pairs:
                source = np.asarray(arr[row + dr], dtype=np.float64)
                valid = np.isfinite(source) if np.issubdtype(arr.dtype, np.floating) else np.ones(cols, bool)
                total += _row_window(np.where(valid, source, 0.0), dc)
                if nvalid is not None:
                    nvalid += _row_window(valid.astype(np.float64), dc)

    if op == "count":
        return out.astype(np.float32)
    if op == "max":
        out[np.isneginf(out)] = np.nan
        return out.astype(np.float32)
    if op in {"mean", "frac"}:
        with np.errstate(divide="ignore", invalid="ignore"):
            out = out / counts
        out[counts == 0] = np.nan
        return out.astype(np.float32)
    raise AssertionError(op)


def ice_dist_km(ice_mask: np.ndarray, chunk_rows: int = 64) -> np.ndarray:
    """Exact spherical nearest-ice distance using a cKDTree over 3-D unit vectors."""
    ice = np.asarray(ice_mask, dtype=bool)
    if ice.shape != (GRID.rows, GRID.cols):
        raise ValueError(f"ice_mask shape must be {(GRID.rows, GRID.cols)}, got {ice.shape}")
    ir, ic = np.where(ice)
    if not ir.size:
        return np.full(ice.shape, np.nan, dtype=np.float32)
    lats = lat_of_rows()
    lons = lon_of_cols()
    latr = np.deg2rad(lats[ir]); lonr = np.deg2rad(lons[ic])
    ice_xyz = np.column_stack((np.cos(latr) * np.cos(lonr), np.cos(latr) * np.sin(lonr), np.sin(latr)))
    tree = cKDTree(ice_xyz)
    cos_lon, sin_lon = np.cos(np.deg2rad(lons)), np.sin(np.deg2rad(lons))
    result = np.empty(ice.shape, dtype=np.float32)
    for start in range(0, GRID.rows, chunk_rows):
        end = min(GRID.rows, start + chunk_rows)
        qlat = np.deg2rad(lats[start:end])
        cos_lat, sin_lat = np.cos(qlat), np.sin(qlat)
        xyz = np.column_stack((np.outer(cos_lat, cos_lon).ravel(), np.outer(cos_lat, sin_lon).ravel(),
                               np.outer(sin_lat, np.ones(GRID.cols)).ravel()))
        chord, _ = tree.query(xyz, k=1, workers=-1)
        result[start:end] = (2 * np.arcsin(np.clip(chord / 2, 0, 1)) * MARS_RADIUS_KM).reshape(end-start, GRID.cols)
    return result


def _parse_label(path: Path) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for key, raw in re.findall(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*([^\r\n/]+)", path.read_text(encoding="ascii", errors="replace"), re.M):
        raw = raw.strip().split("<", 1)[0].strip().strip('"')
        try:
            values[key] = float(raw)
        except ValueError:
            values[key] = raw
    return values


def _label_transform(meta: dict[str, Any]) -> tuple[float, ...]:
    if meta.get("MAP_PROJECTION_TYPE") != "EQUIRECTANGULAR":
        raise ValueError(f"Unsupported CRISM projection: {meta.get('MAP_PROJECTION_TYPE')}")
    resolution = float(meta["MAP_RESOLUTION"])
    lat0 = float(meta["CENTER_LATITUDE"])
    lon0 = float(meta["CENTER_LONGITUDE"])
    xres = 1.0 / (resolution * math.cos(math.radians(lat0)))
    yres = 1.0 / resolution
    x = lon0 + (0.5 - float(meta["SAMPLE_PROJECTION_OFFSET"])) * xres
    y = -(0.5 - float(meta["LINE_PROJECTION_OFFSET"])) * yres
    return x, xres, 0.0, y, 0.0, -yres


def _crism_raw() -> Path:
    return paths().raw / "crism_mrdr_su_bands"


def _gdal_raw_root() -> str:
    # GDAL's Windows path-containment check compares VRT paths textually.
    return paths().raw.resolve().as_posix()


def _indexed_crism_footprints() -> list[tuple[str, float, float, float, float]]:
    """Read MRRSU angular footprints from the PDS index's documented fixed-width columns."""
    index = paths().raw / "crism_index" / "index.tab"
    if not index.exists():
        return []
    rows = []
    for line in index.read_text(encoding="latin-1").splitlines():
        if "MRRSU" not in line:
            continue
        product = line[16:46].strip().strip('"').lower()
        try:
            north = float(line[689:696].strip().strip('"'))
            south = float(line[697:704].strip().strip('"'))
            center_lat = float(line[667:674].strip().strip('"'))
            center_lon = float(line[675:683].strip().strip('"'))
            resolution = float(line[684:688].strip().strip('"'))
            samples = float(line[657:661].strip().strip('"'))
        except (ValueError, IndexError):
            continue
        if not product or resolution <= 0:
            continue
        half_width = samples / (2.0 * resolution * max(1e-9, math.cos(math.radians(center_lat))))
        rows.append((product, south, north, center_lon - half_width, center_lon + half_width))
    return rows


def _longitude_interval_overlaps_tile(lon0: float, lon_half: float, west: float, east: float) -> bool:
    """Return whether a query longitude interval intersects a tile, including wraps."""
    q_lo, q_hi = lon0 - lon_half, lon0 + lon_half
    return any(max(west + shift, q_lo) <= min(east + shift, q_hi)
               for shift in (-360.0, 0.0, 360.0))


def _crism_longitude_half_width(lat: float, radius_lat: float) -> float:
    """Bound a spherical query disk in longitude, spanning all longitudes at a pole."""
    if abs(lat) + radius_lat >= 90.0:
        return 180.0
    return min(180.0, radius_lat / max(math.cos(math.radians(lat)), 1e-9))


def build_crism_vrts() -> dict[str, list[Path]]:
    """Build label-driven read-only VRTs for all locally downloaded CRISM bands."""
    from osgeo import gdal, osr
    gdal.UseExceptions()
    raw = _crism_raw()
    vrt_root = paths().out / "crism_vrt"
    label_by_id = {p.stem.lower(): p for p in (raw / "labels").glob("*.lbl")}
    raw_root = _gdal_raw_root()
    gdal.SetConfigOption("GDAL_VRT_RAWRASTERBAND_ALLOWED_SOURCE", raw_root)
    result: dict[str, list[Path]] = {}
    for band in CRISM_BANDS:
        made = []
        for source in sorted((raw / band).glob("*.f32")):
            label = label_by_id.get(source.stem.lower())
            if label is None:
                raise FileNotFoundError(f"No CRISM label for {source.name}")
            meta = _parse_label(label)
            rows, cols = int(meta["LINES"]), int(meta["LINE_SAMPLES"])
            if source.stat().st_size != rows * cols * 4:
                raise ValueError(f"Unexpected byte size for {source}")
            if meta.get("SAMPLE_TYPE") != "PC_REAL" or int(meta.get("SAMPLE_BITS", 0)) != 32:
                raise ValueError(f"Unexpected CRISM sample encoding in {label}")
            # Label positions are expressed as longitude/latitude pixel centres. Preserve
            # those centres while placing every tile on the same project Mars sphere.
            srs = osr.SpatialReference()
            srs.SetFromUserInput("IAU_2015:49900")
            srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            vrt = vrt_root / band / f"{source.stem}.vrt"
            vrt.parent.mkdir(parents=True, exist_ok=True)
            gt = _label_transform(meta)
            xml = f'''<VRTDataset rasterXSize="{cols}" rasterYSize="{rows}">
  <SRS>{srs.ExportToWkt()}</SRS><GeoTransform>{','.join(format(v, '.15g') for v in gt)}</GeoTransform>
  <VRTRasterBand dataType="Float32" band="1" subClass="VRTRawRasterBand"><NoDataValue>65535</NoDataValue>
    <SourceFilename relativeToVRT="0">{source.as_posix()}</SourceFilename><ImageOffset>0</ImageOffset><PixelOffset>4</PixelOffset><LineOffset>{cols*4}</LineOffset><ByteOrder>LSB</ByteOrder>
  </VRTRasterBand>
</VRTDataset>'''
            vrt.write_text(xml, encoding="utf-8")
            made.append(vrt)
        result[band] = made
    return result


def crism_cutoffs(k_values: tuple[int, ...] = (2, 3, 4), force: bool = False) -> dict[str, Any]:
    """Pool plausible pixels by band and persist median + k*MAD cutoffs and filter shares."""
    settings = load_settings(); require(settings, "crism_abs_max", "crism_mad_k")
    root = _crism_raw()
    output = paths().out / "crism_cutoffs.json"
    if output.exists() and not force:
        return json.loads(output.read_text(encoding="utf-8"))
    output.parent.mkdir(parents=True, exist_ok=True)
    max_abs = float(value(settings, "crism_abs_max"))
    vrt_files = build_crism_vrts()
    from osgeo import gdal
    gdal.UseExceptions()
    gdal.SetConfigOption("GDAL_VRT_RAWRASTERBAND_ALLOWED_SOURCE", _gdal_raw_root())
    products: dict[str, Any] = {}
    for band, files in vrt_files.items():
        total = eligible_count = removed = valid_count = 0
        with tempfile.TemporaryDirectory(prefix="crism-cutoffs-", dir=paths().out) as temp_dir:
            spool = Path(temp_dir) / f"{band}.f32"
            with spool.open("wb") as stream:
                for vrt in files:
                    ds = gdal.Open(str(vrt), gdal.GA_ReadOnly)
                    arr = ds.GetRasterBand(1).ReadAsArray().astype(np.float32, copy=False)
                    ds = None
                    total += arr.size
                    eligible = np.isfinite(arr) & (arr != 65535)
                    acceptable = eligible & (np.abs(arr) <= max_abs)
                    eligible_count += int(np.count_nonzero(eligible))
                    removed += int(np.count_nonzero(eligible & ~acceptable))
                    values = arr[acceptable]
                    valid_count += values.size
                    values.tofile(stream)
            if valid_count:
                pooled = np.memmap(spool, mode="r+", dtype=np.float32, shape=(valid_count,))
                lo, hi = (valid_count - 1) // 2, valid_count // 2
                pooled.partition((lo, hi))
                median = float((pooled[lo] + pooled[hi]) / 2.0)
                chunk = 4_000_000
                for start in range(0, valid_count, chunk):
                    end = min(valid_count, start + chunk)
                    pooled[start:end] = np.abs(pooled[start:end] - median)
                pooled.partition((lo, hi))
                mad = float((pooled[lo] + pooled[hi]) / 2.0)
                del pooled
                cutoffs = {str(k): median + k * mad for k in k_values}
            else:
                median = mad = float("nan")
                cutoffs = {str(k): None for k in k_values}
        products[band] = {"median": median, "mad": mad, "cutoffs": cutoffs,
                          "plausibility_removed": removed, "plausibility_eligible": eligible_count,
                          "nodata_or_nonfinite": total - eligible_count, "raw_values": total,
                          "plausibility_removed_share": removed / eligible_count if eligible_count else None,
                          "tiles": len(files)}
    payload = {"method": "pooled median + k*MAD after finite, !=65535, |v|<=crism_abs_max filter",
               "crism_abs_max": max_abs, "k_values": list(k_values), "bands": products}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")
    return payload


def crism_zone(lat: float, lon_east: float, radius_km: float) -> dict[str, Any]:
    """Return per-band valid-pixel detection shares and supported CRISM types in a site disk."""
    from osgeo import gdal
    gdal.UseExceptions()
    settings = load_settings(); require(settings, "crism_abs_max", "crism_mad_k", "crism_min_pixels")
    cutoff_doc = crism_cutoffs(k_values=(2, 3, 4))
    k = int(value(settings, "crism_mad_k"))
    if str(k) not in map(str, cutoff_doc["k_values"]):
        raise ValueError(f"CRISM cutoff k={k} was not prepared")
    raw = _crism_raw(); labels = {p.stem.lower(): p for p in (raw / "labels").glob("*.lbl")}
    downloaded = {band: {p.stem.lower() for p in (raw / band).glob("*.f32")} for band in CRISM_BANDS}
    # Candidate tiles are selected from their label-derived angular footprints.
    radius_lat = math.degrees(radius_km / MARS_RADIUS_KM)
    lon0 = lon_east % 360.0
    lon_half = _crism_longitude_half_width(lat, radius_lat)
    lon_signed = (lon0 + 180.0) % 360.0 - 180.0
    missing = set()
    downloaded_ids = downloaded["D2300"]
    for product, south, north, west, east in _indexed_crism_footprints():
        if north < lat - radius_lat or south > lat + radius_lat:
            continue
        qlo, qhi = lon_signed - lon_half, lon_signed + lon_half
        segs = [(west, east)] if west <= east else [(west, 180.0), (-180.0, east)]
        hit = any(a + shift <= qhi and b + shift >= qlo
                  for a, b in segs for shift in (-360.0, 0.0, 360.0))
        if hit and product not in downloaded_ids:
            missing.add(product)
    if missing:
        return {**{b: float("nan") for b in CRISM_BANDS}, "pixel_counts": {b: 0 for b in CRISM_BANDS},
                "valid_pixel_counts": {b: 0 for b in CRISM_BANDS}, "crism_types": [],
                "missing_tiles": sorted(missing)}
    candidates = []
    for stem, label in labels.items():
        meta = _parse_label(label); gt = _label_transform(meta)
        west, east = gt[0], gt[0] + gt[1] * int(meta["LINE_SAMPLES"])
        south, north = gt[3] + gt[5] * int(meta["LINES"]), gt[3]
        if south > lat + radius_lat or north < lat - radius_lat:
            continue
        if _longitude_interval_overlaps_tile(lon0, lon_half, west, east):
            if all(stem in downloaded[b] for b in CRISM_BANDS):
                candidates.append((stem, label, meta, gt))
    if not candidates:
        return {**{b: float("nan") for b in CRISM_BANDS}, "pixel_counts": {b: 0 for b in CRISM_BANDS},
                "valid_pixel_counts": {b: 0 for b in CRISM_BANDS}, "crism_types": [], "missing_tiles": []}
    cutoff_doc = crism_cutoffs(k_values=(2, 3, 4))
    totals = {b: [0, 0] for b in CRISM_BANDS}
    above_counts = {b: 0 for b in CRISM_BANDS}
    seen_pixels: dict[str, set[int]] = {b: set() for b in CRISM_BANDS}
    max_abs = float(value(settings, "crism_abs_max"))
    gdal.SetConfigOption("GDAL_VRT_RAWRASTERBAND_ALLOWED_SOURCE", _gdal_raw_root())
    vrt_root = paths().out / "crism_vrt"
    for stem, label, meta, gt in candidates:
        for band in CRISM_BANDS:
            ds = gdal.Open(str(vrt_root / band / f"{stem}.vrt"), gdal.GA_ReadOnly)
            if ds is None:
                continue
            bgt = ds.GetGeoTransform(); xres, yres = bgt[1], -bgt[5]
            tile_mid = bgt[0] + ds.RasterXSize * xres / 2
            lon_center = min((lon0 + shift for shift in (-360, 0, 360)), key=lambda x: abs(x - tile_mid))
            left, right = lon_center - lon_half, lon_center + lon_half
            x0 = max(0, int(math.floor((left - bgt[0]) / xres)))
            x1 = min(ds.RasterXSize, int(math.ceil((right - bgt[0]) / xres)))
            y0 = max(0, int(math.floor((lat + radius_lat - bgt[3]) / bgt[5])))
            y1 = min(ds.RasterYSize, int(math.ceil((lat - radius_lat - bgt[3]) / bgt[5])))
            if x1 <= x0 or y1 <= y0:
                ds = None; continue
            arr = ds.ReadAsArray(x0, y0, x1-x0, y1-y0).astype(np.float32, copy=False); ds = None
            lons = bgt[0] + (x0 + np.arange(x1-x0) + 0.5) * xres
            lats = bgt[3] - (y0 + np.arange(y1-y0) + 0.5) * yres
            dlat = np.deg2rad(lats[:, None] - lat)
            dlon = np.deg2rad((lons[None, :] - lon0 + 180) % 360 - 180)
            hav = np.sin(dlat/2)**2 + math.cos(math.radians(lat)) * np.cos(np.deg2rad(lats[:, None])) * np.sin(dlon/2)**2
            disk = 2 * MARS_RADIUS_KM * np.arcsin(np.sqrt(np.clip(hav, 0, 1))) <= radius_km
            valid = disk & np.isfinite(arr) & (arr != 65535) & (np.abs(arr) <= max_abs)
            # Adjacent CRISM tiles overlap. Deduplicate valid pixel centres at 1e-5 degree
            # precision so a shared border contributes once to a zone's share.
            lat_key = np.rint(lats[:, None] * 100_000).astype(np.int64)
            lon_key = np.rint(np.mod(lons[None, :], 360.0) * 100_000).astype(np.int64)
            keys = ((lat_key + 9_000_000) * 36_000_000 + lon_key)[valid]
            seen = seen_pixels[band]
            keep = np.fromiter((int(key) not in seen for key in keys), dtype=bool, count=keys.size)
            new_keys = keys[keep]
            seen.update(map(int, new_keys))
            cutoff = cutoff_doc["bands"][band]["cutoffs"][str(k)]
            values = arr[valid][keep]
            detected = values > cutoff
            totals[band][0] += int(np.count_nonzero(detected)); totals[band][1] += int(values.size)
            above_counts[band] += int(np.count_nonzero(detected))
    fractions = {b: (totals[b][0] / totals[b][1] if totals[b][1] else float("nan")) for b in CRISM_BANDS}
    minimum = int(value(settings, "crism_min_pixels"))
    return {**fractions, "pixel_counts": above_counts, "valid_pixel_counts": {b: totals[b][1] for b in CRISM_BANDS},
            "crism_types": [b for b in CRISM_BANDS if above_counts[b] >= minimum], "missing_tiles": [],
            "tiles_in_disk": len(candidates), "mad_k": k}
