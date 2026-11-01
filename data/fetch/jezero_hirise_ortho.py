from __future__ import annotations

import os

from .common import fetch_one, manifest_add, record_failure
from .net import USGOV, s3_list, s3_url

DATASET = "jezero_hirise_ortho"
CITATION = "USGS Astrogeology / NASA MRO HiRISE 25 cm orthorectified images; research R1."
PREFIX = "mosaic/mars2020_trn/HiRISE/"
LAT, LON = 18.444627, 77.450886
ORTHO_BUDGET = 3_800_000_000  # leaves room for Gale CTX and RAD tables under the 12 GB cap


def _covers_target(key: str) -> bool:
    from osgeo import gdal, osr
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    gdal.UseExceptions()
    ds = gdal.Open("/vsicurl/" + s3_url(key))
    gt, proj = ds.GetGeoTransform(), ds.GetProjection()
    src = osr.SpatialReference(wkt=proj)
    geographic = src.CloneGeogCS()
    src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    geographic.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    to_geographic = osr.CoordinateTransformation(src, geographic)
    to_projected = osr.CoordinateTransformation(geographic, src)
    corners = [to_geographic.TransformPoint(gt[0] + px * gt[1] + py * gt[2], gt[3] + px * gt[4] + py * gt[5])
               for px, py in ((0, 0), (ds.RasterXSize, 0), (0, ds.RasterYSize), (ds.RasterXSize, ds.RasterYSize))]
    xs, ys = [p[0] for p in corners], [p[1] for p in corners]
    # Five kilometres in latitude and longitude at the landing-site latitude.
    dx, dy = 5 / (111.32 * __import__("math").cos(__import__("math").radians(LAT))), 5 / 111.32
    contains_landing = min(xs) <= LON <= max(xs) and min(ys) <= LAT <= max(ys)
    intersects_5km = (min(xs) <= LON + dx and max(xs) >= LON - dx
                      and min(ys) <= LAT + dy and max(ys) >= LAT - dy)
    return contains_landing and intersects_5km


def main():
    try:
        candidates = [x for x in s3_list(PREFIX) if "/ESP_" in x["key"] and "25cm" in x["key"]
                     and x["key"].lower().endswith(".tif")]
        selected = []
        for x in candidates:
            try:
                if _covers_target(x["key"]):
                    selected.append(x)
            except Exception:
                continue
        selected.sort(key=lambda x: (x["size"], x["key"]))
        bounded, used = [], 0
        for item in selected:
            if len(bounded) < 3 and used + item["size"] <= ORTHO_BUDGET:
                bounded.append(item); used += item["size"]
        selected = bounded
        if not selected:
            raise RuntimeError("No 25 cm HiRISE orthoimage footprint covered landing site +/- 5 km")
        results = []
        for x in selected:
            results.append(fetch_one(DATASET, x["key"].rsplit("/", 1)[-1], s3_url(x["key"]),
                                     expected_size=x["size"], licence=USGOV, citation=CITATION,
                                     notes="Remote GDAL footprint intersects landing site +/- 5 km"))
        manifest_add(DATASET, results, s3_url(PREFIX), USGOV, CITATION,
                     f"Downloaded {len(results)} files; candidates scanned by remote GDAL footprint.")
    except Exception as exc:
        record_failure(DATASET, s3_url(PREFIX), USGOV, CITATION, str(exc))
        raise


if __name__ == "__main__":
    main()
