"""Phase 0: inspect every raw dataset (metadata only) and save outputs/inventory.json.

Big rasters are opened with rasterio, which reads only the header — never the pixels.
"""
import json
from pathlib import Path

import pyogrio
import rasterio
import xarray as xr
from pyproj import CRS, Transformer

from backend.io_utils import RAW, ROOT, provenance, write_json


def _mb(path):
    p = Path(path)
    if p.is_dir():
        return round(sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) / 1e6, 1)
    return round(p.stat().st_size / 1e6, 1)


def raster_info(path):
    with rasterio.open(path) as src:
        crs = CRS.from_wkt(src.crs.to_wkt())
        # corner coordinates -> lon/lat, so we can see which datasets overlap
        to_ll = Transformer.from_crs(crs, crs.geodetic_crs, always_xy=True)
        b = src.bounds
        lon0, lat0 = to_ll.transform(b.left, b.bottom)
        lon1, lat1 = to_ll.transform(b.right, b.top)
        return {
            "size_mb": _mb(path),
            "width_px": src.width, "height_px": src.height, "bands": src.count,
            "dtype": src.dtypes[0], "nodata": src.nodata,
            "resolution_m": list(src.res),
            "crs_name": crs.name, "crs_proj4": crs.to_proj4(),
            "bounds_projected_m": [b.left, b.bottom, b.right, b.top],
            "bounds_lonlat": [round(lon0, 5), round(lat0, 5), round(lon1, 5), round(lat1, 5)],
        }


def geojson_info(path):
    d = json.load(open(path, encoding="utf-8"))
    feats = d["features"]
    with_geom = [f for f in feats if f.get("geometry")]
    props = list(feats[0]["properties"].keys()) if feats else []
    text_numbers = [k for k in ("roll", "pitch", "yaw", "tilt", "easting", "northing")
                    if k in props and isinstance(feats[0]["properties"][k], str)]
    info = {
        "size_mb": _mb(path), "features": len(feats),
        "null_geometry": len(feats) - len(with_geom),
        "geometry_types": sorted({f["geometry"]["type"] for f in with_geom}),
        "crs": (d.get("crs") or {}).get("properties", {}).get("name", "not stated (GeoJSON default lon/lat)"),
        "properties": props,
        "numbers_stored_as_text": text_numbers,
    }
    sols = [f["properties"]["sol"] for f in feats if "sol" in f["properties"]]
    if sols:
        info["sol_range"] = [min(sols), max(sols)]
    return info


def gdb_info(path):
    layers = {}
    for name, geom in pyogrio.list_layers(path):
        meta = pyogrio.read_info(path, layer=name)
        layers[name] = {"geometry": geom, "features": int(meta["features"]),
                        "columns": list(meta["fields"]), "crs": CRS.from_user_input(meta["crs"]).name}
    return {"size_mb": _mb(path), "layers": layers}


def netcdf_folder_info(folder):
    files = sorted(Path(folder).glob("*.nc"))
    per_file = {}
    for f in files:
        with xr.open_dataset(f, decode_times=False) as ds:
            per_file[f.name] = {"dims": dict(ds.sizes),
                                "ls_range": [round(float(ds["Ls"].min()), 1), round(float(ds["Ls"].max()), 1)]
                                if "Ls" in ds else None}
    with xr.open_dataset(files[-1], decode_times=False) as ds:
        variables = {v: {"dims": list(ds[v].dims), "long_name": ds[v].attrs.get("long_name", ""),
                         "units": ds[v].attrs.get("units", "")} for v in ds.data_vars}
        grid = {"lat_step_deg": abs(float(ds.latitude[1] - ds.latitude[0])),
                "lon_step_deg": abs(float(ds.longitude[1] - ds.longitude[0]))} if "latitude" in ds else {}
    return {"size_mb": _mb(folder), "files": len(files), "grid": grid,
            "variables_in_last_file": variables, "per_file": per_file}


def run():
    inv = {
        "ctx_dem": raster_info(RAW["ctx_dem"]),
        "hirise_dtm": raster_info(RAW["hirise_dtm"]),
        "msr_dtm": raster_info(RAW["msr_dtm"]),
        "msr_fom_confidence": raster_info(RAW["msr_fom_confidence"]),
        "msr_fom_color": raster_info(RAW["msr_fom_color"]),
        "hirise_image": raster_info(RAW["hirise_image"]),
        **({"global_dem": raster_info(RAW["global_dem"])} if RAW["global_dem"].exists() else {}),
        "rover_path": geojson_info(RAW["rover_path"]),
        "rover_points": geojson_info(RAW["rover_points"]),
        "geologic_gdb": gdb_info(RAW["geologic_gdb"]),
        "dust_kriged_dir": netcdf_folder_info(RAW["dust_kriged_dir"]),
        "dust_gridded_dir": netcdf_folder_info(RAW["dust_gridded_dir"]),
        "swim_browse_dir": {"size_mb": _mb(RAW["swim_browse_dir"]),
                            "files": sorted(p.name for p in RAW["swim_browse_dir"].glob("*.png")),
                            "note": "Browse pictures only — not data, not used for analysis."},
    }
    inv["_provenance"] = provenance(["ctx_dem", "hirise_dtm", "msr_dtm", "rover_points",
                                     "geologic_gdb", "dust_kriged_dir"])
    path = write_json(inv, "inventory.json")
    _print_summary(inv)
    print(f"\nSaved {path.relative_to(ROOT)}")
    return inv


def _print_summary(inv):
    print("=== RASTERS ===")
    for k in ("ctx_dem", "hirise_dtm", "msr_dtm", "msr_fom_confidence", "msr_fom_color", "hirise_image", "global_dem"):
        if k not in inv:
            continue
        r = inv[k]
        print(f"{k:<19} {r['size_mb']:>8.1f} MB  {r['width_px']}x{r['height_px']} px  "
              f"{r['resolution_m'][0]} {'deg' if 'longlat' in r['crs_proj4'] else 'm'}/px  {r['dtype']}  nodata={r['nodata']}")
        print(f"{'':<19} {r['crs_proj4']}")
        print(f"{'':<19} lon {r['bounds_lonlat'][0]}..{r['bounds_lonlat'][2]}  "
              f"lat {r['bounds_lonlat'][1]}..{r['bounds_lonlat'][3]}")
    print("\n=== ROVER ===")
    for k in ("rover_path", "rover_points"):
        r = inv[k]
        print(f"{k:<14} {r['features']} features, {r['null_geometry']} without geometry, "
              f"{r['geometry_types']}, crs {r['crs']}, sols {r.get('sol_range', '-')}")
        if r["numbers_stored_as_text"]:
            print(f"{'':<14} numbers stored as text: {r['numbers_stored_as_text']}")
    print("\n=== GEOLOGIC MAP (SIM 3464) ===")
    for name, l in inv["geologic_gdb"]["layers"].items():
        print(f"  {name:<18} {l['geometry']:<16} {l['features']:>5} features  cols: {', '.join(l['columns'])}")
    print("\n=== DUST ===")
    for k in ("dust_kriged_dir", "dust_gridded_dir"):
        d = inv[k]
        print(f"{k}: {d['files']} files, {d['size_mb']} MB, grid {d['grid']}")
        for f, info in d["per_file"].items():
            print(f"    {f:<32} {info['dims']}  Ls {info['ls_range']}")
    print("  variables:")
    for v, a in inv["dust_kriged_dir"]["variables_in_last_file"].items():
        print(f"    {v:<8} {a['dims']}  {a['long_name']} [{a['units']}]")


if __name__ == "__main__":
    run()
