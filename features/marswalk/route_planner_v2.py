import heapq
import json
import math
import time

import numpy as np
import rasterio
from rasterio.windows import from_bounds
from pyproj import CRS, Transformer
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap, BoundaryNorm

# ======================= SETTINGS =======================
DEM_FILE = r"M20_JezeroCrater_CTXDEM_20m.tif"
ROVER_PATH_FILE = r"rover_path_full.geojson"      # set to None to skip the overlay

# Start: Octavia E. Butler landing site (Perseverance, 2021)
START_LON, START_LAT = 77.4509, 18.4447
# Goal: Perseverance's stop on sol 1110 (delta / crater rim area, 2024)
GOAL_LON, GOAL_LAT = 77.3232, 18.4910

MARGIN_M = 1500          # search area = box around start+goal plus this margin
# Slope classes (degrees) — from Apollo EVA experience (sourced)
EASY_MAX, MEDIUM_MAX, HARD_MAX = 5, 15, 20     # above HARD_MAX = no-go
# Walking speeds per class (km/h) — TEAM ASSUMPTION, chosen inside the
# 1.4–5.7 km/h range Apollo astronauts actually walked
SPEED_KMH = {0: 3.6, 1: 2.4, 2: 1.4}
EVA_LIMIT_H = 8.0        # TEAM ASSUMPTION: max EVA length, used for the round-trip check
# ========================================================

CLASS_NAMES = ["Easy (<5°)", "Medium (5–15°)", "Hard (15–20°)", "No-go (>20°)"]


def load_crop(dem, x_min, y_min, x_max, y_max):
    win = from_bounds(x_min, y_min, x_max, y_max, transform=dem.transform)
    win = win.intersection(rasterio.windows.Window(0, 0, dem.width, dem.height))
    win = win.round_offsets().round_lengths()
    z = dem.read(1, window=win, masked=True).astype("float64").filled(np.nan)
    if dem.nodata is not None:
        z[z == dem.nodata] = np.nan
    z[z < -1e30] = np.nan
    return z, dem.window_transform(win)


def a_star(cls, z, pix, start, goal):
    """A* on 8-connected grid. Cost = walking time (hours). Returns list of (row, col)."""
    h, w = cls.shape
    speed_ms = {k: v * 1000 / 3600 for k, v in SPEED_KMH.items()}
    vmax = max(speed_ms.values())
    moves = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]

    def heuristic(r, c):
        return math.hypot(r - goal[0], c - goal[1]) * pix / vmax

    g = np.full((h, w), np.inf)
    parent = -np.ones((h, w), dtype=np.int64)
    g[start] = 0.0
    open_heap = [(heuristic(*start), 0.0, start)]
    closed = np.zeros((h, w), dtype=bool)
    while open_heap:
        _, gc, (r, c) = heapq.heappop(open_heap)
        if closed[r, c]:
            continue
        if (r, c) == goal:
            break
        closed[r, c] = True
        for dr, dc in moves:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < h and 0 <= nc < w) or closed[nr, nc]:
                continue
            k = cls[nr, nc]
            if k > 2 or np.isnan(z[nr, nc]):         # no-go or no data
                continue
            flat = pix * (1.4142135 if dr and dc else 1.0)
            dist3d = math.hypot(flat, z[nr, nc] - z[r, c])
            t = dist3d / speed_ms[int(k)]
            ng = gc + t
            if ng < g[nr, nc]:
                g[nr, nc] = ng
                parent[nr, nc] = r * w + c
                heapq.heappush(open_heap, (ng + heuristic(nr, nc), ng, (nr, nc)))
    if not np.isfinite(g[goal]):
        return None
    path, cur = [], goal[0] * w + goal[1]
    while cur != -1:
        path.append(divmod(int(cur), w))
        if path[-1] == start:
            break
        cur = parent[path[-1]]
    return path[::-1]


def main():
    dem = rasterio.open(DEM_FILE)
    dem_crs = CRS.from_wkt(dem.crs.to_wkt())
    to_xy = Transformer.from_crs(dem_crs.geodetic_crs, dem_crs, always_xy=True)
    to_ll = Transformer.from_crs(dem_crs, dem_crs.geodetic_crs, always_xy=True)
    print("DEM:", dem.width, "x", dem.height, "px |", dem.res, "m/px")

    sx, sy = to_xy.transform(START_LON, START_LAT)
    gx, gy = to_xy.transform(GOAL_LON, GOAL_LAT)
    b = dem.bounds
    for name, (x, y) in {"START": (sx, sy), "GOAL": (gx, gy)}.items():
        if not (b.left <= x <= b.right and b.bottom <= y <= b.top):
            raise SystemExit(f"{name} is outside the DEM. Check the lon/lat values.")

    z, tf = load_crop(dem, min(sx, gx) - MARGIN_M, min(sy, gy) - MARGIN_M,
                      max(sx, gx) + MARGIN_M, max(sy, gy) + MARGIN_M)
    pix = abs(tf.a)
    print(f"Search area: {z.shape[1]} x {z.shape[0]} px")

    dz_dy, dz_dx = np.gradient(z, pix)
    slope = np.degrees(np.arctan(np.hypot(dz_dx, dz_dy)))
    cls = np.digitize(slope, [EASY_MAX, MEDIUM_MAX, HARD_MAX]).astype(float)
    cls[np.isnan(slope)] = np.nan

    def to_rc(x, y):
        col, row = ~tf * (x, y)
        return int(row), int(col)

    start, goal = to_rc(sx, sy), to_rc(gx, gy)
    for name, (r, c) in {"START": start, "GOAL": goal}.items():
        if not (cls[r, c] <= 2):
            print(f"WARNING: {name} sits on {CLASS_NAMES[int(cls[r,c])] if cls[r,c]==cls[r,c] else 'no data'}"
                  " — moving it is advised.")
            cls[r, c] = 2  # allow standing there so the search can start/finish

    t0 = time.time()
    path = a_star(cls, z, pix, start, goal)
    print(f"A* finished in {time.time()-t0:.1f} s")
    if path is None:
        raise SystemExit("No safe route found. Try a bigger MARGIN_M or different points.")

    # ---------- route statistics ----------
    rows = np.array([p[0] for p in path]); cols = np.array([p[1] for p in path])
    elev = z[rows, cols]; pclass = cls[rows, cols].astype(int)
    seg_flat = pix * np.hypot(np.diff(rows), np.diff(cols))
    seg_3d = np.hypot(seg_flat, np.diff(elev))
    seg_cls = pclass[1:]
    seg_time_h = seg_3d / 1000 / np.array([SPEED_KMH[k] for k in seg_cls])
    gain = np.clip(np.diff(elev), 0, None).sum(); loss = -np.clip(np.diff(elev), None, 0).sum()
    straight = math.hypot(gx - sx, gy - sy)
    total_km, total_h = seg_3d.sum() / 1000, seg_time_h.sum()

    print("\n=== ROUTE SUMMARY ===")
    print(f"Straight-line distance : {straight/1000:.2f} km")
    print(f"Route distance (3D)    : {total_km:.2f} km  ({total_km/(straight/1000):.2f}x straight line)")
    print(f"Elevation gain / loss  : +{gain:.0f} m / -{loss:.0f} m")
    print(f"Max slope on route     : {slope[rows, cols].max():.1f}°")
    print(f"Walking time one way   : {total_h:.1f} h  (round trip {2*total_h:.1f} h)")
    print(f"Fits a {EVA_LIMIT_H:.0f} h EVA (round trip)? {'YES' if 2*total_h <= EVA_LIMIT_H else 'NO — needs a closer goal or a rover'}")
    print("Share of route distance by class:")
    for k in range(3):
        print(f"  {CLASS_NAMES[k]:16} {100*seg_3d[seg_cls==k].sum()/seg_3d.sum():5.1f}%")

    # ---------- save GeoJSON (lon/lat) ----------
    xs, ys = rasterio.transform.xy(tf, rows, cols)
    lons, lats = to_ll.transform(xs, ys)
    feature = {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[round(a, 6), round(b_, 6)] for a, b_ in zip(lons, lats)]},
        "properties": {
            "distance_km": round(total_km, 3), "time_one_way_h": round(total_h, 2),
            "elev_gain_m": round(float(gain), 1), "elev_loss_m": round(float(loss), 1),
            "max_slope_deg": round(float(slope[rows, cols].max()), 1),
            "source_dem": DEM_FILE,
            "assumptions": "Slope classes from Apollo EVA study; speeds are team assumptions within Apollo 1.4-5.7 km/h",
        },
    }
    with open("route.geojson", "w") as f:
        json.dump({"type": "FeatureCollection", "features": [feature]}, f)
    print("\nSaved route.geojson")

    # ---------- map ----------
    extent = (tf.c, tf.c + z.shape[1] * pix, tf.f - z.shape[0] * pix, tf.f)
    fig, ax = plt.subplots(figsize=(10, 8))
    hs = np.clip(1 - (dz_dx + dz_dy) * 0.6, 0, 2)
    ax.imshow(hs, cmap="gray", extent=extent)
    cmap = ListedColormap(["#4caf50", "#ffc107", "#ff7043", "#b71c1c"])
    im = ax.imshow(cls, cmap=cmap, norm=BoundaryNorm([-.5, .5, 1.5, 2.5, 3.5], 4), extent=extent, alpha=0.45)
    if ROVER_PATH_FILE:
        try:
            rp = json.load(open(ROVER_PATH_FILE))["features"][0]["geometry"]["coordinates"]
            rx, ry = to_xy.transform([c[0] for c in rp], [c[1] for c in rp])
            ax.plot(rx, ry, color="#1565c0", lw=1.2, ls="--", label="Perseverance actual path")
        except Exception as e:
            print("Rover overlay skipped:", e)
    ax.plot(xs, ys, color="white", lw=3.5); ax.plot(xs, ys, color="black", lw=1.6, label="Planned Marswalk route")
    ax.scatter([sx], [sy], c="lime", edgecolor="black", s=90, zorder=5, label="Start")
    ax.scatter([gx], [gy], c="red", edgecolor="black", s=90, zorder=5, label="Goal")
    ax.set_xlim(extent[0], extent[1]); ax.set_ylim(extent[2], extent[3])
    cb = fig.colorbar(im, ax=ax, ticks=[0, 1, 2, 3], shrink=0.7); cb.ax.set_yticklabels(CLASS_NAMES)
    ax.set_title(f"Marswalk route: {total_km:.2f} km, {total_h:.1f} h one way, +{gain:.0f} m climb")
    ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)"); ax.legend(loc="lower left", fontsize=8)
    plt.tight_layout(); plt.savefig("route_map.png", dpi=150); plt.close()
    print("Saved route_map.png")


if __name__ == "__main__":
    main()