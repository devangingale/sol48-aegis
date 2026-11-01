import math

import numpy as np
import pytest

from data.prep.zone import disk_focal, ice_dist_km
from data.prep.grid import GRID, cell_of


def test_disk_focal_wraps_longitude_seam():
    values = np.zeros((GRID.rows, GRID.cols), dtype=np.float32)
    row, _ = cell_of(0.0, 0.0)
    values[row, 0] = 1.0
    result = disk_focal(values, 100.0, "max")
    assert result[row, GRID.cols - 1] == 1.0


def test_disk_focal_true_distance_has_latitude_adjustment():
    eq_row, _ = cell_of(0.0, 0.0)
    lat_row, _ = cell_of(50.0, 0.0)
    values = np.zeros((GRID.rows, GRID.cols), dtype=np.float32)
    col = 1000
    values[eq_row, col] = 1.0
    values[lat_row, col] = 1.0
    result = disk_focal(values, 50.0, "max")
    # Twenty columns are 1.25 degrees apart: outside a 50 km equatorial
    # disk, but inside the narrower longitude distance at 50 degrees N.
    assert result[eq_row, col + 20] == 0.0
    assert result[lat_row, col + 20] == 1.0


def test_disk_focal_mean_ignores_nan():
    values = np.full((GRID.rows, GRID.cols), np.nan, dtype=np.float32)
    row, col = cell_of(0.0, 0.0)
    values[row, col] = 10
    values[row, col + 1] = 20
    result = disk_focal(values, 100.0, "mean")
    assert result[row, col] == pytest.approx(15.0)


def test_disk_focal_count_and_fraction():
    values = np.zeros((GRID.rows, GRID.cols), dtype=np.float32)
    row, col = cell_of(0.0, 0.0)
    values[row, col] = 1
    count = disk_focal(values, 0.0, "count")
    fraction = disk_focal(values, 0.0, "frac")
    assert count[row, col] == 1
    assert fraction[row, col] == 1


def test_disk_focal_nunique_counts_present_units_once():
    values = np.zeros((GRID.rows, GRID.cols), dtype=np.int16)
    row, col = cell_of(0.0, 10.0)
    values[row, col] = 1
    values[row, col + 1] = 1
    values[row, col + 2] = 2
    result = disk_focal(values, 20.0, "nunique")
    assert result[row, col] == 2.0
    assert result[row, col + 1] == 2.0


def test_crism_candidate_overlap_finds_tile_inside_query_interval():
    from data.prep.zone import _longitude_interval_overlaps_tile

    # The tile is narrower than the query and lies wholly inside it, so none
    # of the old west/centre/east probe points land inside the tile.
    assert _longitude_interval_overlaps_tile(193.44, 4.0, 191.0, 194.0)


def test_crism_query_at_pole_covers_all_longitudes():
    from data.prep.zone import _crism_longitude_half_width

    assert _crism_longitude_half_width(89.0, 2.0) == 180.0


def test_crism_zone_jezero_detection_shares():
    from data.prep.zone import crism_zone

    result = crism_zone(18.4, 77.5, 100.0)
    assert result["D2300"] > 0
    assert result["MIN2295_2480"] > 0
    assert result["OLINDEX3"] < 0.9


def _write_crism_fixture(root):
    from data.prep.zone import CRISM_BANDS

    raw = root / "raw" / "crism_mrdr_su_bands"
    (raw / "labels").mkdir(parents=True)
    label = """MAP_PROJECTION_TYPE = EQUIRECTANGULAR
MAP_RESOLUTION = 4.0
CENTER_LATITUDE = 0.0
CENTER_LONGITUDE = 10.0
SAMPLE_PROJECTION_OFFSET = 0.0
LINE_PROJECTION_OFFSET = 0.0
LINES = 1
LINE_SAMPLES = 5
SAMPLE_TYPE = PC_REAL
SAMPLE_BITS = 32
"""
    (raw / "labels" / "test_product.lbl").write_text(label, encoding="ascii")
    for band in CRISM_BANDS:
        (raw / band).mkdir()
        np.array([0, 1, 2, 20, 65535], dtype="<f4").tofile(raw / band / "test_product.f32")
    return raw


def test_build_crism_vrts_reads_labelled_band_files(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from osgeo import gdal
    from data.prep import zone

    raw = _write_crism_fixture(tmp_path)
    monkeypatch.setattr(zone, "paths", lambda: SimpleNamespace(raw=tmp_path / "raw", out=tmp_path / "out"))
    vrt_files = zone.build_crism_vrts()
    assert set(vrt_files) == set(zone.CRISM_BANDS)
    assert all(len(files) == 1 for files in vrt_files.values())
    dataset = gdal.Open(str(vrt_files["D2300"][0]), gdal.GA_ReadOnly)
    np.testing.assert_array_equal(dataset.ReadAsArray(), np.array([[0, 1, 2, 20, 65535]], dtype=np.float32))


def test_crism_cutoffs_persist_median_mad_and_filter_share(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from data.prep import zone

    _write_crism_fixture(tmp_path)
    monkeypatch.setattr(zone, "paths", lambda: SimpleNamespace(raw=tmp_path / "raw", out=tmp_path / "out"))
    monkeypatch.setattr(zone, "load_settings", lambda: object())
    monkeypatch.setattr(zone, "require", lambda *args: None)
    monkeypatch.setattr(zone, "value", lambda settings, key: 10.0 if key == "crism_abs_max" else 3)
    result = zone.crism_cutoffs(force=True)
    band = result["bands"]["D2300"]
    assert band["median"] == 1.0
    assert band["mad"] == 1.0
    assert band["cutoffs"] == {"2": 3.0, "3": 4.0, "4": 5.0}
    assert band["plausibility_removed_share"] == 0.25
    assert (tmp_path / "out" / "crism_cutoffs.json").exists()


def test_rasterize_tanaka_preserves_both_longitude_hemispheres(tmp_path):
    from osgeo import ogr, osr
    from data.prep.water_science import _rasterize_tanaka

    shp = tmp_path / "tanaka_test.shp"
    driver = ogr.GetDriverByName("ESRI Shapefile")
    ds = driver.CreateDataSource(str(shp))
    srs = osr.SpatialReference()
    srs.SetFromUserInput("IAU_2015:49900")
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    layer = ds.CreateLayer("units", srs, ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn("Unit", ogr.OFTString))
    for unit, west in (("east", 29.8), ("west", -30.2)):
        ring = ogr.Geometry(ogr.wkbLinearRing)
        for x, y in ((west, -0.2), (west + 0.4, -0.2), (west + 0.4, 0.2), (west, 0.2), (west, -0.2)):
            ring.AddPoint_2D(x, y)
        polygon = ogr.Geometry(ogr.wkbPolygon)
        polygon.AddGeometry(ring)
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetField("Unit", unit)
        feature.SetGeometry(polygon)
        layer.CreateFeature(feature)
    ds = None

    result = _rasterize_tanaka(shp)
    east_row, east_col = cell_of(0.0, 30.0)
    west_row, west_col = cell_of(0.0, 330.0)
    assert result[east_row, east_col] > 0
    assert result[west_row, west_col] > 0


def test_run_water_science_writes_all_zone_layers(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from data.prep import water_science as ws

    raw = tmp_path / "raw"
    raw.mkdir()
    caves = raw / "mgc3_caves" / "extracted" / "miscellaneous"
    caves.mkdir(parents=True)
    (caves / "Mars_Cave_Catalog_shapefile.csv").write_text(
        "longitude,latitude\n10,0\n", encoding="utf-8"
    )
    shp = tmp_path / "out" / "tanaka2014_extracted" / "sample" / "SIM3292_Global_Geology.shp"
    shp.parent.mkdir(parents=True)
    shp.touch()

    tiny_grid = SimpleNamespace(rows=2, cols=4)
    monkeypatch.setattr(ws, "GRID", tiny_grid)
    monkeypatch.setattr(ws, "paths", lambda: SimpleNamespace(raw=raw, out=tmp_path / "out"))
    monkeypatch.setattr(ws, "load_settings", lambda: object())
    monkeypatch.setattr(ws, "require", lambda *args: None)
    monkeypatch.setattr(ws, "value", lambda settings, key: {"zone_radius_km": 100, "ice_ci_min": 0.2, "ice_depth": "0_1m"}[key])
    monkeypatch.setattr(ws, "warp_to_grid", lambda *args: np.ones((2, 4), dtype=np.float32))
    monkeypatch.setattr(ws, "ice_dist_km", lambda mask: np.full((2, 4), 7.0, dtype=np.float32))
    monkeypatch.setattr(ws, "cell_of", lambda lat, lon: (0, 0))
    monkeypatch.setattr(ws, "disk_focal", lambda values, radius, op: np.ones((2, 4), dtype=np.float32))
    monkeypatch.setattr(ws, "_rasterize_tanaka", lambda path: np.ones((2, 4), dtype=np.int16))
    written = []
    monkeypatch.setattr(ws, "write_layer", lambda arr, name, meta: written.append(name))

    result = ws.run_water_science()
    assert set(result["layers"]) == set(written)


def test_ice_dist_km_one_cell_matches_spherical_distance():
    ice = np.zeros((GRID.rows, GRID.cols), dtype=bool)
    row, col = cell_of(0.0, 0.0)
    ice[row, col] = True
    result = ice_dist_km(ice)
    assert result[row, col + 10] == pytest.approx(37.0, abs=0.5)
    assert result[row, col] == pytest.approx(0.0, abs=1e-5)
