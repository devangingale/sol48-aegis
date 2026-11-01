"""Build global water, cave and geology zone layers from the registered raw inputs."""
from __future__ import annotations

import time
import zipfile
from pathlib import Path

import numpy as np

from engine.config.settings import load_settings, paths, require, value
from data.prep.grid import GRID, cell_of, warp_to_grid, write_layer
from data.prep.zone import disk_focal, ice_dist_km


def _rasterize_tanaka(shapefile: Path) -> np.ndarray:
    """Rasterize Tanaka units onto the global geographic grid with an explicit Mars CRS transform."""
    from osgeo import gdal, ogr, osr

    gdal.UseExceptions()
    source = ogr.Open(str(shapefile))
    if source is None:
        raise FileNotFoundError(shapefile)
    layer = source.GetLayer(0)
    src_srs = layer.GetSpatialRef()
    if src_srs is None:
        raise ValueError("Tanaka geology layer has no spatial reference")
    target_srs = osr.SpatialReference()
    target_srs.SetFromUserInput("IAU_2015:49900")
    target_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    src_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    transform = osr.CoordinateTransformation(src_srs, target_srs)

    values = sorted({str(feature.GetField("Unit")) for feature in layer if feature.GetField("Unit") is not None})
    unit_ids = {name: idx + 1 for idx, name in enumerate(values)}
    memory_driver = ogr.GetDriverByName("Memory")
    mem_ds = memory_driver.CreateDataSource("")
    mem_layer = mem_ds.CreateLayer("units", target_srs, geom_type=ogr.wkbUnknown)
    mem_layer.CreateField(ogr.FieldDefn("unit_id", ogr.OFTInteger))
    layer.ResetReading()
    for feature in layer:
        unit = feature.GetField("Unit")
        if unit is None or feature.GetGeometryRef() is None:
            continue
        geom = feature.GetGeometryRef().Clone()
        geom.Transform(transform)
        row = ogr.Feature(mem_layer.GetLayerDefn())
        row.SetGeometry(geom)
        row.SetField("unit_id", unit_ids[str(unit)])
        mem_layer.CreateFeature(row)
        row = None; geom = None

    raster = gdal.GetDriverByName("MEM").Create("", GRID.cols, GRID.rows, 1, gdal.GDT_Int16)
    raster.SetGeoTransform((-180.0, GRID.res, 0.0, GRID.lat_top, 0.0, -GRID.res))
    raster.SetProjection(target_srs.ExportToWkt())
    gdal.RasterizeLayer(raster, [1], mem_layer, options=["ATTRIBUTE=unit_id"])
    arr_180 = raster.GetRasterBand(1).ReadAsArray()
    cols_half = GRID.cols // 2
    result = np.concatenate((arr_180[:, cols_half:], arr_180[:, :cols_half]), axis=1)
    source = None; mem_ds = None; raster = None
    return result


def run_water_science(radius_km: float | None = None) -> dict:
    """Create ice distance (0–1 m primary and 0–5 m sweep), cave counts and geology diversity."""
    settings = load_settings()
    require(settings, "zone_radius_km", "ice_ci_min", "ice_depth")
    radius = float(value(settings, "zone_radius_km") if radius_km is None else radius_km)
    ice_threshold = float(value(settings, "ice_ci_min"))
    primary_depth = str(value(settings, "ice_depth"))
    if primary_depth not in {"0_1m", "0_5m"}:
        raise ValueError(f"Unsupported ice_depth: {primary_depth}")
    raw = paths().raw
    timing: dict[str, float] = {}
    started = time.perf_counter()

    t = time.perf_counter()
    ci01 = warp_to_grid(str(raw / "swim_ice" / "SWIM4MIM_Ci_0_1.tif"), "bilinear")
    ci15 = warp_to_grid(str(raw / "swim_ice" / "SWIM4MIM_Ci_1_5.tif"), "bilinear")
    mask01 = np.isfinite(ci01) & (ci01 >= ice_threshold)
    mask05 = np.isfinite(np.maximum(ci01, ci15)) & (np.maximum(ci01, ci15) >= ice_threshold)
    del ci01, ci15
    primary_mask = mask01 if primary_depth == "0_1m" else mask05
    dist_primary = ice_dist_km(primary_mask)
    timing["ice_dist_km"] = time.perf_counter() - t
    r, c = cell_of(41.0, 23.0)
    deuteronilus_primary = float(dist_primary[r, c])
    write_layer(dist_primary, "ice_dist_km", {"units": "km", "source": "SWIM4MIM_Ci_0_1" if primary_depth == "0_1m" else "max(SWIM4MIM_Ci_0_1, SWIM4MIM_Ci_1_5)",
                                                "ci_min": ice_threshold, "method": "cKDTree unit vectors; great-circle arcs",
                                                "depth": primary_depth})
    if primary_depth == "0_5m":
        dist05 = dist_primary
        timing["ice_dist_km_0_5m"] = 0.0
    else:
        del dist_primary, mask01
        t = time.perf_counter()
        dist05 = ice_dist_km(mask05)
        timing["ice_dist_km_0_5m"] = time.perf_counter() - t
    write_layer(dist05, "ice_dist_km_0_5m", {"units": "km", "source": "max(SWIM4MIM_Ci_0_1, SWIM4MIM_Ci_1_5)",
                                                   "ci_min": ice_threshold, "method": "cKDTree unit vectors; great-circle arcs", "depth": "0_5m"})
    deuteronilus = {"primary_depth": primary_depth, "primary_km": deuteronilus_primary,
                    "0_5m_km": float(dist05[r, c])}
    if primary_depth != "0_5m":
        del dist05
    del mask05

    t = time.perf_counter()
    cave_csv = raw / "mgc3_caves" / "extracted" / "miscellaneous" / "Mars_Cave_Catalog_shapefile.csv"
    if not cave_csv.exists():
        cave_csv = raw / "mgc3_caves" / "extracted" / "data" / "Mars_Cave_Catalog.csv"
    import pandas as pd
    caves = pd.read_csv(cave_csv)
    if not {"longitude", "latitude"}.issubset(caves.columns):
        raise ValueError(f"Cave catalog lacks longitude/latitude columns: {cave_csv}")
    points = np.zeros((GRID.rows, GRID.cols), dtype=np.float32)
    for lat, lon in zip(caves["latitude"], caves["longitude"]):
        if np.isfinite(lat) and -60.0 <= lat < 60.0 and np.isfinite(lon):
            row, col = cell_of(float(lat), float(lon))
            points[row, col] += 1
    caves_zone = disk_focal(points, radius, "count")
    timing["cave_count_zone"] = time.perf_counter() - t
    write_layer(caves_zone, "cave_count_zone", {"units": "count", "radius_km": radius, "source": "MGC3 cave catalog"})
    del points, caves_zone

    t = time.perf_counter()
    zip_path = raw / "tanaka2014_geo" / "sim3292_database.zip"
    extract = paths().out / "tanaka2014_extracted"
    shp = next(extract.rglob("SIM3292_Global_Geology.shp"), None) if extract.exists() else None
    if shp is None:
        extract.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(extract)
        shp = next(extract.rglob("SIM3292_Global_Geology.shp"))
    units = _rasterize_tanaka(shp)
    diversity = disk_focal(units, radius, "nunique")
    timing["unit_diversity_zone"] = time.perf_counter() - t
    write_layer(diversity, "unit_diversity_zone", {"units": "unique_count", "radius_km": radius,
                                                    "source": "Tanaka 2014 SIM3292", "method": "per-unit disk max"})
    return {"timings_s": timing, "deuteronilus": deuteronilus, "elapsed_s": time.perf_counter() - started,
            "layers": ["ice_dist_km", "ice_dist_km_0_5m", "cave_count_zone", "unit_diversity_zone"]}
