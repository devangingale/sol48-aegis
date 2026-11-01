import numpy as np

from data.prep.grid import GRID, GRID_TRANSFORM, cell_area_km2, cell_of, centre_of, lat_of_rows, lon_of_cols, read_layer, warp_to_grid, write_layer


def test_cell_of_corners():
    assert cell_of(59.97, 0.03) == (0, 0)
    assert cell_of(-59.97, 359.97) == (1919, 5759)


def test_cell_of_wraps_negative_lon():
    assert cell_of(0, -0.03) == cell_of(0, 359.97)


def test_roundtrip():
    lat, lon = centre_of(*cell_of(18.0, 77.0))
    assert abs(lat - 18.0) <= 1 / 32
    assert abs(lon - 77.0) <= 1 / 32


def test_grid_arrays_and_transform():
    assert GRID.rows == 1920 and GRID.cols == 5760 and GRID.res == 1 / 16
    assert lat_of_rows().shape == (1920,)
    assert lon_of_cols().shape == (5760,)
    assert GRID_TRANSFORM == (0.0, 1 / 16, 0.0, 60.0, 0.0, -1 / 16)
    assert cell_area_km2().shape == (1920,)


def test_warp_known_value(tmp_path):
    from osgeo import gdal, osr

    gdal.UseExceptions()
    path = tmp_path / "synthetic.tif"
    ds = gdal.GetDriverByName("GTiff").Create(str(path), 4, 4, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((76.5, 0.25, 0, 18.5, 0, -0.25))
    srs = osr.SpatialReference()
    srs.SetFromUserInput("IAU_2015:49900")
    ds.SetProjection(srs.ExportToWkt())
    a = np.full((4, 4), -9999, dtype=np.float32)
    a[2, 2] = 7
    ds.GetRasterBand(1).WriteArray(a)
    ds.GetRasterBand(1).SetNoDataValue(-9999)
    ds = None
    warped = warp_to_grid(str(path), "average", src_nodata=[-9999])
    assert warped.shape == (GRID.rows, GRID.cols)
    assert warped[cell_of(18.0, 77.0)] == 7
    assert np.isnan(warped[0, 0])


def test_warp_splits_negative_longitude_source(tmp_path):
    from osgeo import gdal, osr

    gdal.UseExceptions()
    path = tmp_path / "global-negative-longitudes.tif"
    ds = gdal.GetDriverByName("GTiff").Create(str(path), 360, 2, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((-180, 1, 0, 1, 0, -1))
    srs = osr.SpatialReference()
    srs.SetFromUserInput("IAU_2015:49900")
    ds.SetProjection(srs.ExportToWkt())
    a = np.empty((2, 360), dtype=np.float32)
    a[:, :180] = 3
    a[:, 180:] = 4
    ds.GetRasterBand(1).WriteArray(a)
    ds = None
    warped = warp_to_grid(str(path), "nearest")
    assert warped[cell_of(0, 270)] == 3
    assert warped[cell_of(0, 90)] == 4


def test_warp_splits_projected_negative_longitude_source(tmp_path):
    from osgeo import gdal, osr

    gdal.UseExceptions()
    path = tmp_path / "global-projected-negative-longitudes.tif"
    radius = 3396000.0
    world = 2 * np.pi * radius
    degree = np.pi * radius / 180
    ds = gdal.GetDriverByName("GTiff").Create(str(path), 360, 2, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((-world / 2, world / 360, 0, degree, 0, -degree))
    srs = osr.SpatialReference()
    srs.SetFromUserInput("+proj=eqc +lat_ts=0 +lon_0=0 +a=3396000 +b=3396000 +units=m +no_defs +type=crs")
    ds.SetProjection(srs.ExportToWkt())
    a = np.empty((2, 360), dtype=np.float32)
    a[:, :180] = 3
    a[:, 180:] = 4
    ds.GetRasterBand(1).WriteArray(a)
    ds = None
    warped = warp_to_grid(str(path), "nearest")
    assert warped[cell_of(0, 270)] == 3
    assert warped[cell_of(0, 90)] == 4


def test_write_read_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("AEGIS_ROOT", str(tmp_path))
    arr = np.full((GRID.rows, GRID.cols), np.nan, dtype=np.float32)
    arr[100, 200] = 3.5
    path = write_layer(arr, "roundtrip", {"unit": "test", "count": 2})
    assert path.exists()
    back = read_layer("roundtrip")
    assert back.dtype == np.float32
    assert back[100, 200] == 3.5
    assert np.isnan(back[0, 0])
    from osgeo import gdal

    dataset = gdal.Open(str(path))
    assert dataset.GetMetadata("IMAGE_STRUCTURE")["LAYOUT"] == "COG"
    assert dataset.GetMetadata()["unit"] == '"test"'
    assert dataset.GetMetadata()["count"] == "2"
