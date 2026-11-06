import gzip
import math
import sys
import struct
import types

import numpy as np

from data.tiles.qmesh import Martini, decode_mesh, ecef, encode_mesh, padded_grid_normals, skirt_edge_indices
from data.tiles import tiler
from data.tiles.tiler import DemSource, tile_bounds, tile_index


def test_geographic_tile_index_round_trip_at_seam_and_poles():
    for level in range(10):
        for lat, lon in ((0.0, -180.0), (0.0, 180.0), (-90.0, -17.0), (90.0, 179.0)):
            z, x, y = tile_index(lat, lon, level)
            assert (z, x, y) == (level, *tile_index(lat, lon, level)[1:])
            _, west, east, south, north = tile_bounds(z, x, y)
            assert west <= (lon if lon < 180 else -180) <= east
            assert south - 1e-12 <= lat <= north + 1e-12


def test_quantized_mesh_round_trip_synthetic_grid():
    lat, lon = np.meshgrid(np.linspace(-1, 1, 5), np.linspace(10, 12, 5), indexing="ij")
    heights = (lat * 200 + lon * 10).astype(np.float32)
    raw = encode_mesh(lat, lon, heights)
    decoded = decode_mesh(raw)
    assert decoded["vertex_count"] == 25
    assert decoded["triangle_count"] == 32
    assert decoded["height_min"] == float(heights.min())
    assert decoded["height_max"] == float(heights.max())
    assert np.allclose(np.sort(decoded["heights"]), np.sort(heights.ravel()), atol=0.01)
    assert decoded["extensions"][0]["id"] == 1
    assert gzip.decompress(gzip.compress(raw)) == raw


def test_quantized_mesh_decodes_high_water_triangle_indices():
    lat, lon = np.meshgrid(np.array([-1.0, 1.0]), np.array([10.0, 12.0]), indexing="ij")
    decoded = decode_mesh(encode_mesh(lat, lon, np.zeros((2, 2))))
    assert np.array_equal(decoded["indices"], np.array([[0, 1, 2], [0, 3, 1]]))


def test_shared_tile_edges_and_edge_index_lists():
    z, x, y = 3, 5, 3
    _, west, east, south, north = tile_bounds(z, x, y)
    _, next_west, _, _, _ = tile_bounds(z, x + 1, y)
    assert math.isclose(east, next_west)
    posts = 5
    left_lon = np.linspace(west, east, posts)
    right_lon = np.linspace(next_west, next_west + (east - west), posts)
    assert np.array_equal(left_lon[-1:], right_lon[:1])
    lat = np.linspace(south, north, posts)
    grid_lat, grid_lon = np.meshgrid(lat, left_lon, indexing="ij")
    heights = np.sin(np.radians(grid_lon)) + np.cos(np.radians(grid_lat))
    raw = encode_mesh(grid_lat, grid_lon, heights)
    mesh = decode_mesh(raw)
    edges = mesh["edges"]
    assert len(edges["west"]) == posts
    assert len(edges["south"]) == posts
    assert len(edges["east"]) == posts
    assert len(edges["north"]) == posts
    assert np.all(mesh["u"][edges["east"]] == 32767)
    assert np.all(np.diff(mesh["v"][edges["east"]]) > 0)
    next_lat, next_lon = np.meshgrid(lat, right_lon, indexing="ij")
    next_heights = np.sin(np.radians(next_lon)) + np.cos(np.radians(next_lat))
    next_mesh = decode_mesh(encode_mesh(next_lat, next_lon, next_heights))
    left_edge = edges["east"]
    right_edge = next_mesh["edges"]["west"]
    assert np.allclose(mesh["heights"][left_edge], next_mesh["heights"][right_edge], atol=1e-5)
    left_xyz = ecef(lat, np.full(posts, east), heights[:, -1])
    right_xyz = ecef(lat, np.full(posts, next_west), next_heights[:, 0])
    assert np.allclose(left_xyz, right_xyz, atol=1e-8)
    assert np.array_equal(skirt_edge_indices(mesh["u"], mesh["v"])["east"], edges["east"])


def test_padded_normals_are_continuous_across_tile_edge():
    posts = 5
    def heights(lat, lon):
        return 40 * np.sin(np.radians(lon * 3)) + 3 * lat

    left, left_end = -1.0, 0.0
    a = padded_grid_normals(heights, -1, 1, left, left_end, posts)
    b = padded_grid_normals(heights, -1, 1, left_end, 1, posts)
    assert np.allclose(a.reshape(posts, posts, 3)[:, -1], b.reshape(posts, posts, 3)[:, 0], atol=1e-12)


def test_dem_source_contract():
    source = DemSource("dem.tif", priority=1, max_level=12)
    assert source.path.endswith("dem.tif")
    assert source.priority == 1
    assert source.max_level == 12
    assert source.feather_m == 0.0

    feathered = DemSource("dem.tif", priority=1, max_level=12, feather_m=1000.0)
    assert feathered.feather_m == 1000.0

    import pytest
    with pytest.raises(ValueError, match="feather_m must be non-negative"):
        DemSource("dem.tif", priority=1, max_level=12, feather_m=-5.0)


def test_rtin_supports_both_production_grid_sizes():
    for posts in (33, 65):
        heights = np.zeros((posts, posts), dtype=np.float32)
        heights[posts // 2, posts // 2] = 100
        martini = Martini(posts)
        mesh = martini.mesh(martini.errors(heights), max_error=0)
        assert mesh.ndim == 2 and mesh.shape[1] == 3
        assert mesh.max() < posts * posts


def test_tile_worker_reports_transient_build_errors_for_retry(monkeypatch, tmp_path):
    def fail(*args):
        raise RuntimeError("transient warp failure")

    monkeypatch.setattr(tiler, "_sample_sources", fail)
    result = tiler._build_one((3, 1, 1, str(tmp_path), 5, 0.25))
    assert result[:3] == (3, 1, 1)
    assert "transient warp failure" in result[-1]


def test_build_tileset_reuses_decodable_existing_tiles(monkeypatch, tmp_path):
    import gzip

    lat, lon = np.meshgrid(np.linspace(-90, 0, 3), np.linspace(-180, 0, 3), indexing="ij")
    raw = encode_mesh(lat, lon, np.zeros((3, 3)))
    for x in range(2):
        target = tmp_path / "0" / str(x) / "0.terrain"
        target.parent.mkdir(parents=True)
        target.write_bytes(gzip.compress(raw))

    def unexpected(*args, **kwargs):
        raise AssertionError("valid existing tiles should not start a worker")

    monkeypatch.setattr(tiler, "_worker_init", unexpected)
    monkeypatch.setattr(tiler, "_build_one", unexpected)
    result = tiler.build_tileset([DemSource("unused", 0, 0)], tmp_path, [0])
    assert result["levels"][0]["tiles"] == 2
    assert result["levels"][0]["built"] == 0
    assert result["levels"][0]["reused"] == 2


def test_existing_tile_with_truncated_gzip_is_rebuilt(tmp_path):
    tile = tmp_path / "broken.terrain"
    tile.write_bytes(b"\x1f\x8b\x08\x00truncated")

    assert tiler._existing_tile_sizes(tile) is None


def test_worker_caps_gdal_cache_for_memory_budget(monkeypatch):
    cache_limits = []
    fake_gdal = types.SimpleNamespace(UseExceptions=lambda: None, SetCacheMax=cache_limits.append)
    fake_osgeo = types.ModuleType("osgeo")
    fake_osgeo.gdal = fake_gdal
    monkeypatch.setitem(sys.modules, "osgeo", fake_osgeo)

    tiler._worker_init([], posts=3)

    assert cache_limits == [256 * 1024 * 1024]


def test_build_tileset_spot_checks_and_rebuilds_corrupted_tiles(monkeypatch, tmp_path):
    lat, lon = np.meshgrid(np.linspace(-90, 0, 3), np.linspace(-180, 0, 3), indexing="ij")
    raw = encode_mesh(lat, lon, np.zeros((3, 3)))
    t0 = tmp_path / "0" / "0" / "0.terrain"
    t0.parent.mkdir(parents=True)
    t0.write_bytes(gzip.compress(raw))
    t1 = tmp_path / "0" / "1" / "0.terrain"
    t1.parent.mkdir(parents=True)
    t1.write_bytes(b"\x1f\x8b\x08\x00truncated")

    built_tasks = []
    def fake_build(task):
        built_tasks.append(task)
        return task[0], task[1], task[2], 10, 5, None

    monkeypatch.setattr(tiler, "_worker_init", lambda *a, **k: None)
    monkeypatch.setattr(tiler, "_build_one", fake_build)
    result = tiler.build_tileset([DemSource("unused", 0, 0)], tmp_path, [0])
    assert result["levels"][0]["reused"] == 1
    assert result["levels"][0]["built"] == 1
    assert len(built_tasks) == 1
    assert built_tasks[0][1] == 1


def test_reused_tiles_report_true_uncompressed_raw_size(tmp_path):
    lat, lon = np.meshgrid(np.linspace(-90, 0, 5), np.linspace(-180, 0, 5), indexing="ij")
    heights = np.linspace(100, 500, 25, dtype=np.float32).reshape(5, 5)
    raw = encode_mesh(lat, lon, heights)
    gz = gzip.compress(raw)
    assert len(raw) > len(gz)

    for x in range(2):
        target = tmp_path / "0" / str(x) / "0.terrain"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(gz)

    res = tiler.build_tileset([DemSource("unused", 0, 0)], tmp_path, [0])
    level_rec = res["levels"][0]
    assert level_rec["reused"] == 2
    assert level_rec["raw_bytes"] > level_rec["gzip_bytes"]
    assert level_rec["raw_bytes"] == 2 * len(raw)
    assert level_rec["gzip_bytes"] == 2 * len(gz)


def test_regional_dem_feathering_eliminates_boundary_cliff(tmp_path):
    from osgeo import gdal, osr

    # Background DEM: 100x100 global raster at height 0m
    bg_p = tmp_path / "bg.tif"
    srs = osr.SpatialReference()
    srs.SetWellKnownGeogCS("WGS84")
    drv = gdal.GetDriverByName("GTiff")
    ds_bg = drv.Create(str(bg_p), 100, 100, 1, gdal.GDT_Float32)
    ds_bg.SetProjection(srs.ExportToWkt())
    ds_bg.SetGeoTransform([-180, 3.6, 0, 90, 0, -1.8])
    ds_bg.GetRasterBand(1).WriteArray(np.zeros((100, 100), dtype=np.float32))
    ds_bg = None

    # Regional DEM: 100x100 raster in lon [0, 10], lat [0, 10] with height 100m
    reg_p = tmp_path / "reg.tif"
    ds_reg = drv.Create(str(reg_p), 100, 100, 1, gdal.GDT_Float32)
    ds_reg.SetProjection(srs.ExportToWkt())
    # 0 to 10 degrees lon, 0 to 10 degrees lat
    ds_reg.SetGeoTransform([0, 0.1, 0, 10, 0, -0.1])
    ds_reg.GetRasterBand(1).SetNoDataValue(-9999)
    # Fill with 100m elevation
    ds_reg.GetRasterBand(1).WriteArray(np.full((100, 100), 100.0, dtype=np.float32))
    ds_reg = None

    # Source with 50 km feathering (~0.84 degrees)
    bg_src = DemSource(bg_p, priority=1, max_level=5)
    reg_src_unfeathered = DemSource(reg_p, priority=10, max_level=5, feather_m=0.0)
    reg_src_feathered = DemSource(reg_p, priority=10, max_level=5, feather_m=50000.0)

    # Coordinates near boundary: lon=9.99 (inside reg) vs lon=10.05 (outside reg)
    lat_arr = np.array([[5.0]])
    lon_in = np.array([[9.99]])
    lon_out = np.array([[10.05]])

    # Without feathering: unfeathered produces a 100m cliff step
    tiler._worker_init([bg_src, reg_src_unfeathered], posts=5)
    h_in = tiler._sample_sources(5, lat_arr, lon_in)[0, 0]
    h_out = tiler._sample_sources(5, lat_arr, lon_out)[0, 0]
    assert math.isclose(h_in, 100.0, abs_tol=1.0)
    assert math.isclose(h_out, 0.0, abs_tol=1.0)
    assert abs(h_in - h_out) > 90.0

    # With feathering: at boundary, height smoothly transitions towards 0m
    tiler._worker_init([bg_src, reg_src_feathered], posts=5)
    h_in_feathered = tiler._sample_sources(5, lat_arr, lon_in)[0, 0]
    assert h_in_feathered < 30.0  # smoothly ramped down towards background 0m
    # Deep interior at lon=5.0 remains 100m
    h_interior = tiler._sample_sources(5, lat_arr, np.array([[5.0]]))[0, 0]
    assert math.isclose(h_interior, 100.0, abs_tol=1.0)
