import csv
import glob
import json
import os
 
import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from pyproj import CRS, Transformer
from shapely.geometry import LineString, Point
import matplotlib.pyplot as plt
 
# ======================= SETTINGS =======================
ROUTE_FILE = "route.geojson"
DEM_FILE = "M20_JezeroCrater_CTXDEM_20m.tif"
GDB_GLOB = os.path.join("sim3464_database", "**", "Nili.gdb")
UNITS_LAYER = "GeoUnits_v1"
NAMES_LAYER = "LocationFeatures"   # named points, used to label stops if close (optional)
 
NEAR_M = 250          # a unit counts as "near" if within this distance of the route (TEAM ASSUMPTION)
MAX_STOPS = 5
MIN_GAP_KM = 0.5      # stops must be at least this far apart along the route
STOP_MINUTES = 20     # time spent at each stop (TEAM ASSUMPTION)
NAISMITH_M_PER_H = 600  # Naismith's rule: +1 h per 600 m of climb
EVA_LIMIT_H = 8.0     # TEAM ASSUMPTION
# ========================================================
 
LABEL_CANDIDATES = ["symbol", "UnitAbbr", "UnitAbbrev", "Unit_Abbr", "Label", "MapUnit", "Unit", "UNIT", "unit", "GeoUnit", "Symbol"]
NAME_CANDIDATES = ["name", "UnitName", "Unit_Name", "Name", "NAME", "Description", "UnitDesc", "Descriptio"]
 
 
def pick_column(df, candidates, exclude=()):
    for c in candidates:
        if c in df.columns and c not in exclude:
            return c
    text_cols = [c for c in df.columns if pd.api.types.is_string_dtype(df[c]) and c != "geometry" and c not in exclude]
    return text_cols[0] if text_cols else None
 
 
def main():
    # ---------- projection (metres) from the DEM ----------
    with rasterio.open(DEM_FILE) as dem:
        dem_crs = CRS.from_wkt(dem.crs.to_wkt())
    to_xy = Transformer.from_crs(dem_crs.geodetic_crs, dem_crs, always_xy=True)
    to_ll = Transformer.from_crs(dem_crs, dem_crs.geodetic_crs, always_xy=True)
 
    # ---------- route ----------
    rj = json.load(open(ROUTE_FILE))
    rfeat = rj["features"][0]
    lon, lat = zip(*rfeat["geometry"]["coordinates"])
    rx, ry = to_xy.transform(lon, lat)
    route = LineString(zip(rx, ry))
    props = rfeat["properties"]
    print(f"Route: {route.length/1000:.2f} km (flat length)")
 
    # ---------- geologic units ----------
    gdbs = glob.glob(GDB_GLOB, recursive=True)
    if not gdbs:
        raise SystemExit("Could not find Nili.gdb. Check GDB_GLOB in SETTINGS.")
    units = gpd.read_file(gdbs[0], layer=UNITS_LAYER)
    print("Units layer columns:", [c for c in units.columns if c != "geometry"])
    lab = pick_column(units, LABEL_CANDIDATES)
    nam = pick_column(units, NAME_CANDIDATES, exclude=(lab,))
    print(f"Using '{lab}' as unit label and '{nam}' as unit name")
    units = units.to_crs(dem_crs.to_wkt())
    units["label"] = units[lab].astype(str) if lab else "unit"
    units["uname"] = units[nam].astype(str) if nam else units["label"]
 
    # ---------- which units are on / near the route ----------
    corridor = route.buffer(NEAR_M)
    near = units[units.intersects(corridor)].copy()
    if near.empty:
        raise SystemExit("No geologic units near the route — is the route inside the map area?")
    rows = []
    for (label, uname), grp in near.groupby(["label", "uname"]):
        geom = grp.geometry.union_all() if hasattr(grp.geometry, "union_all") else grp.geometry.unary_union
        on_len = route.intersection(geom).length
        # nearest point of the unit to the route, and where along the route that is
        from shapely.ops import nearest_points
        p_route, p_unit = nearest_points(route, geom)
        if on_len > 0:  # crossed: put the stop mid-way through the stretch inside the unit
            inside = route.intersection(geom)
            parts = list(getattr(inside, "geoms", [inside]))
            longest = max(parts, key=lambda g: g.length)
            p_route = longest.interpolate(0.5, normalized=True)
            p_unit = p_route  # stop is on the route itself: no detour
        rows.append({
            "label": label, "name": uname,
            "on_route_m": round(on_len), "detour_m": round(p_route.distance(p_unit)),
            "along_route_km": round(route.project(p_route) / 1000, 2),
            "stop_x": p_unit.x if on_len == 0 else p_route.x,
            "stop_y": p_unit.y if on_len == 0 else p_route.y,
        })
    rows.sort(key=lambda r: r["along_route_km"])
 
    with open("route_units.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["label", "name", "on_route_m", "detour_m", "along_route_km"])
        w.writeheader()
        for r in rows:
            w.writerow({k: r[k] for k in w.fieldnames})
    print(f"\n{len(rows)} units on/near the route (saved route_units.csv):")
    for r in rows:
        where = f"crossed for {r['on_route_m']} m" if r["on_route_m"] else f"{r['detour_m']} m off route"
        print(f"  km {r['along_route_km']:>5}  {r['label']:<10} {r['name'][:45]:<45} {where}")
 
    # ---------- priorities (your team decides) ----------
    pri_file = "science_priority.csv"
    if not os.path.exists(pri_file):
        with open(pri_file, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["label", "name", "priority", "reason"])
            for r in rows:
                w.writerow([r["label"], r["name"], 1, "TODO: why is this unit scientifically interesting?"])
        print(f"\nCreated {pri_file}. Set 'priority' 1-5 and a reason for each unit, then re-run.")
    pri = {}
    with open(pri_file, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            pri[row["label"]] = (int(row["priority"] or 1), row.get("reason", ""))
 
    # ---------- choose stops: highest priority, then shortest detour ----------
    # ignore units the route only clips at an edge (crossed for < 100 m and not a detour target)
    candidates = [r for r in rows if r["on_route_m"] >= 100 or r["on_route_m"] == 0]
    ranked = sorted(candidates, key=lambda r: (-pri.get(r["label"], (1, ""))[0], r["detour_m"]))
    stops = []
    for r in ranked:  # keep stops at least MIN_GAP_KM apart along the route
        if all(abs(r["along_route_km"] - s["along_route_km"]) >= MIN_GAP_KM for s in stops):
            stops.append(r)
        if len(stops) == MAX_STOPS:
            break
    stops.sort(key=lambda r: r["along_route_km"])
 
    # optional: name stops after the nearest named location
    names = None
    try:
        names = gpd.read_file(gdbs[0], layer=NAMES_LAYER).to_crs(dem_crs.to_wkt())
        name_col = pick_column(names, ["Name", "NAME", "Label", "FeatureName"])
    except Exception:
        names = None
 
    # ---------- updated EVA time ----------
    walk_h = float(props.get("time_one_way_h", 0))
    climb_h = float(props.get("elev_gain_m", 0)) / NAISMITH_M_PER_H
    detour_h = sum(2 * s["detour_m"] for s in stops) / 1000 / 2.4   # there and back at medium speed
    stop_h = len(stops) * STOP_MINUTES / 60
    out_h = walk_h + climb_h + detour_h + stop_h
    back_h = walk_h + float(props.get("elev_loss_m", 0)) / NAISMITH_M_PER_H
    total_h = out_h + back_h
    print("\n=== EVA TIMELINE ===")
    print(f"Walk out               {walk_h:.2f} h")
    print(f"+ climb (Naismith)     {climb_h:.2f} h")
    print(f"+ detours to stops     {detour_h:.2f} h")
    print(f"+ {len(stops)} stops x {STOP_MINUTES} min   {stop_h:.2f} h")
    print(f"Walk back (+climb)     {back_h:.2f} h")
    print(f"TOTAL EVA              {total_h:.2f} h  -> {'fits' if total_h <= EVA_LIMIT_H else 'EXCEEDS'} the {EVA_LIMIT_H:.0f} h limit")
 
    # ---------- save GeoJSON (lon/lat) ----------
    feats = [rfeat]
    print("\n=== SCIENCE STOPS ===")
    for i, s in enumerate(stops, 1):
        slon, slat = to_ll.transform(s["stop_x"], s["stop_y"])
        p, why = pri.get(s["label"], (1, ""))
        place = ""
        if names is not None and name_col:
            d = names.distance(Point(s["stop_x"], s["stop_y"]))
            if len(d) and d.min() < 1000:
                place = str(names.loc[d.idxmin(), name_col])
        print(f"  Stop {i}: km {s['along_route_km']}  {s['label']} – {s['name'][:50]}"
              f"  (priority {p}, detour {s['detour_m']} m){'  near ' + place if place else ''}")
        feats.append({"type": "Feature",
                      "geometry": {"type": "Point", "coordinates": [round(slon, 6), round(slat, 6)]},
                      "properties": {"stop": i, "unit_label": s["label"], "unit_name": s["name"],
                                     "priority": p, "reason": why, "near_place": place,
                                     "along_route_km": s["along_route_km"], "detour_m": s["detour_m"],
                                     "source": "USGS SIM 3464 Geologic Map of Jezero Crater and Nili Planum"}})
    rfeat["properties"].update({"eva_total_h": round(total_h, 2), "stops": len(stops),
                                "stop_minutes": STOP_MINUTES, "naismith_m_per_h": NAISMITH_M_PER_H})
    with open("route_with_stops.geojson", "w") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f)
    print("\nSaved route_with_stops.geojson, route_units.csv")
 
    # ---------- map ----------
    fig, ax = plt.subplots(figsize=(10, 8))
    view = corridor.buffer(1500)
    clip = units[units.intersects(view)]
    clip.plot(ax=ax, column="label", cmap="tab20", alpha=0.55, edgecolor="#444", linewidth=0.3, legend=True,
              legend_kwds={"fontsize": 7, "loc": "upper left", "bbox_to_anchor": (1.01, 1)})
    ax.plot(rx, ry, color="white", lw=3.5); ax.plot(rx, ry, color="black", lw=1.6)
    for i, s in enumerate(stops, 1):
        ax.scatter(s["stop_x"], s["stop_y"], s=140, c="gold", edgecolor="black", zorder=5)
        ax.annotate(str(i), (s["stop_x"], s["stop_y"]), ha="center", va="center", fontsize=8, weight="bold", zorder=6)
    minx, miny, maxx, maxy = view.bounds
    ax.set_xlim(minx, maxx); ax.set_ylim(miny, maxy)
    ax.set_title(f"Marswalk science stops — total EVA {total_h:.1f} h")
    ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")
    plt.tight_layout(); plt.savefig("science_stops_map.png", dpi=150); plt.close()
    print("Saved science_stops_map.png")
 
 
if __name__ == "__main__":
    main()