"""Phase 7: radio line of sight from the habitat (base) to the walker.

Line of sight (LOS): draw a straight line from the base antenna to the walker's antenna. If the
terrain anywhere in between rises above that line, the hill blocks direct radio contact.

Mars curvature: over distance D, the ground between two points bulges up by d*(D-d)/(2R) relative
to the straight chord (about 12 m at the middle of a 9 km line). We add that bulge to the terrain.
No radio refraction (the Martian atmosphere is too thin to bend radio waves noticeably).
Fresnel-zone clearance (radio beams need a little extra room) is NOT modelled.

Two products:
- Route check on the 1 m HiRISE DTM: which points of the chosen route can talk to the base.
- Coverage map on the 20 m CTX DEM around the route, for the frontend.
"""
import json

import numpy as np
import rasterio
from rasterio.windows import Window, from_bounds

from backend.io_utils import FIGURES, OUTPUTS, RAW, load_settings, provenance, setting, write_json
from backend.terrain import DemGrid, read_dem


def los_visible(z, grid_dx, grid_dy, a_rc, b_rc, h_a, h_b, radius, step_px=1.0):
    """True if cell b can see cell a over terrain z (both antennas above ground).

    a_rc / b_rc: (row, col); grid_dx / grid_dy: cell size in metres.
    """
    (ra, ca), (rb, cb) = a_rc, b_rc
    n = int(max(abs(rb - ra), abs(cb - ca)) / step_px)
    if n < 2:
        return True
    t = np.linspace(0, 1, n + 1)[1:-1]             # interior samples only
    rr = np.rint(ra + (rb - ra) * t).astype(int)
    cc = np.rint(ca + (cb - ca) * t).astype(int)
    za = z[int(round(ra)), int(round(ca))] + h_a
    zb = z[int(round(rb)), int(round(cb))] + h_b
    D = np.hypot((cb - ca) * grid_dx, (rb - ra) * grid_dy)
    d = t * D
    terrain = z[rr, cc] + d * (D - d) / (2 * radius)  # curvature bulge
    line = za + (zb - za) * t
    ok = ~np.isnan(terrain)
    return bool(np.all(terrain[ok] < line[ok]))


def blind_stretches(visible, km):
    """[from_km, to_km] for each continuous run of points without line of sight."""
    out, start = [], None
    for i, v in enumerate(list(visible) + [True]):
        if not v and start is None:
            start = i
        if v and start is not None:
            out.append({"from_km": round(float(km[start]), 3), "to_km": round(float(km[i - 1]), 3),
                        "length_m": round(1000 * float(km[i - 1] - km[start]))})
            start = None
    return out


def _window_around(path, lonlat_pts, margin):
    with rasterio.open(path) as src:
        full = DemGrid.from_dataset(src)
        x, y = full.lonlat_to_xy(*zip(*lonlat_pts))
        win = from_bounds(min(x) - margin, min(y) - margin, max(x) + margin, max(y) + margin,
                          transform=src.transform)
        return win.intersection(Window(0, 0, src.width, src.height)).round_offsets().round_lengths()


def los_along(z, g, route_ll, base_ll, h_base, h_walker, radius):
    """Pure: line of sight from base_ll to every point of route_ll over terrain z (grid g).
    Returns (visible bool array, (z, g, dx, dy, rows, cols)) - the tuple is reused by relay_chain."""
    dx = float(np.mean(g.ground_dx())); dy = abs(g.transform.e)
    rows, cols = g.lonlat_to_rowcol(*zip(*route_ll))
    br, bc = g.lonlat_to_rowcol(*base_ll)
    vis = np.array([los_visible(z, dx, dy, (int(br), int(bc)), (r, c), h_base, h_walker, radius)
                    for r, c in zip(rows, cols)])
    return vis, (z, g, dx, dy, rows, cols)


def los_summary(vis, km):
    """Pure: percentages and blind stretches from a visibility array along a route."""
    km = np.asarray(km)
    seg = np.diff(km)
    stretches = blind_stretches(vis, km)
    return {"los_percent_of_route_distance": round(100 * float(seg[vis[1:]].sum() / max(seg.sum(), 1e-9)), 1),
            "blind_stretches": stretches,
            "longest_blind_m": max([b["length_m"] for b in stretches], default=0),
            "per_point_los": vis.astype(int).tolist()}


def hirise_window(route_ll, extra_ll=(), margin=50):
    """Read the 1 m DTM around a route (+ extra points such as the base). Returns (z, grid)."""
    win = _window_around(RAW["hirise_dtm"], list(route_ll) + list(extra_ll), margin)
    return read_dem(RAW["hirise_dtm"], win)


def route_check(s, route_ll, base_ll=None):
    """LOS from the base (default: first route point) to every route point, on the 1 m HiRISE DTM."""
    hb, hw = setting(s, "visibility.base_antenna_height"), setting(s, "visibility.walker_antenna_height")
    base_ll = base_ll or route_ll[0]
    z, g = hirise_window(route_ll, [base_ll])
    return los_along(z, g, route_ll, base_ll, hb, hw, setting(s, "visibility.mars_radius"))


def relay_chain(s, ctx, vis):
    """Greedy relay chain along the route so every route point can reach the base.

    Walk along the route. While the walker can see the base or an existing relay, keep going and
    remember the last such point. At the first point that sees none of them, drop a relay mast at that
    last connected point (it can see the previous relay, so the chain is linked) and continue.
    Greedy is simple and usually near-minimal, but not guaranteed to be the fewest masts.
    """
    z, g, dx, dy, rows, cols = ctx
    hb = setting(s, "visibility.base_antenna_height")
    hr, hw = setting(s, "visibility.relay_antenna_height"), setting(s, "visibility.walker_antenna_height")
    R = setting(s, "visibility.mars_radius")
    nodes = [(0, hb)]                                   # (route index, antenna height); 0 = base
    last_ok = 0
    i = 1
    while i < len(rows):
        seen = vis[i] or any(los_visible(z, dx, dy, (rows[k], cols[k]), (rows[i], cols[i]), h, hw, R)
                             for k, h in nodes[1:])
        if seen:
            last_ok = i
            i += 1
            continue
        if last_ok == nodes[-1][0]:                     # no progress possible from the last relay
            return [k for k, _ in nodes[1:]], i         # chain breaks at point i
        nodes.append((last_ok, hr))
    return [k for k, _ in nodes[1:]], None


def coverage_by_masts(s, ctx, vis, masts, km):
    """Route contact when only the first k masts of the chain are used (k = 0..len(masts)).
    Returns (table, seen_with_max_masts)."""
    z, g, dx, dy, rows, cols = ctx
    hr, hw = setting(s, "visibility.relay_antenna_height"), setting(s, "visibility.walker_antenna_height")
    R = setting(s, "visibility.mars_radius")
    seg = np.diff(km)
    seen = vis.copy()
    k_max = int(setting(s, "visibility.max_masts"))
    seen_max = seen.copy() if k_max == 0 else None

    def row(k):
        first_gap = km[np.argmax(~seen)] if (~seen).any() else km[-1]
        return {"masts": k, "contact_percent": round(100 * float(seg[seen[1:]].sum() / seg.sum()), 1),
                "continuous_from_base_to_km": round(float(first_gap), 2)}

    table = [row(0)]
    for k, m in enumerate(masts, 1):
        seen = seen | np.array([los_visible(z, dx, dy, (rows[m], cols[m]), (r, c), hr, hw, R)
                                for r, c in zip(rows, cols)])
        table.append(row(k))
        if k == k_max:
            seen_max = seen.copy()
    if seen_max is None:  # fewer masts needed than allowed
        seen_max = seen
    return table, seen_max


def coverage_map(s, route_ll):
    """Viewshed from the base over the CTX DEM around the route (1 = visible, 0 = blocked)."""
    hb, hw = setting(s, "visibility.base_antenna_height"), setting(s, "visibility.walker_antenna_height")
    R = setting(s, "visibility.mars_radius")
    win = _window_around(RAW["ctx_dem"], route_ll, setting(s, "visibility.coverage_margin"))
    z, g = read_dem(RAW["ctx_dem"], win)
    dx = float(np.mean(g.ground_dx())); dy = abs(g.transform.e)
    br, bc = (int(v) for v in g.lonlat_to_rowcol(*route_ll[0]))
    h, w = z.shape
    rr, cc = np.mgrid[0:h, 0:w]
    tr, tc = rr.ravel(), cc.ravel()
    za = z[br, bc] + hb
    D = np.hypot((tc - bc) * dx, (tr - br) * dy)
    n_s = 256                                        # samples per line (<= ~45 m apart on the longest lines)
    t = np.linspace(0, 1, n_s + 2)[1:-1]
    out = np.zeros(tr.size, dtype="uint8")
    for k in range(0, tr.size, 20000):               # chunks keep memory small
        sl = slice(k, k + 20000)
        r_s = np.rint(br + (tr[sl, None] - br) * t).astype(int)
        c_s = np.rint(bc + (tc[sl, None] - bc) * t).astype(int)
        d = t * D[sl, None]
        terr = z[r_s, c_s] + d * (D[sl, None] - d) / (2 * R)
        zb = z[tr[sl], tc[sl]] + hw
        line = za + (zb - za)[:, None] * t
        blocked = np.nan_to_num(terr - line, nan=-1e9) >= 0
        out[sl] = (~blocked.any(axis=1)).astype("uint8")
    cov = out.reshape(h, w)
    cov[np.isnan(z)] = 255
    return cov, g, (br, bc)


def run():
    s = load_settings()
    option, dem = setting(s, "route.chosen_option"), setting(s, "route.chosen_dem")
    key = f"{option}_{dem}"
    gj = json.loads((OUTPUTS / "route_options.geojson").read_text(encoding="utf-8"))
    feat = next(f for f in gj["features"]
                if f["properties"]["option"] == option and f["properties"]["dem"].startswith(dem))
    route_ll = feat["geometry"]["coordinates"]
    prof = json.loads((OUTPUTS / "route_profiles.json").read_text(encoding="utf-8"))["profiles"][key]
    km = np.array(prof["km"])

    vis, ctx = route_check(s, route_ll)
    stretches = blind_stretches(vis, km)
    seg = np.diff(km)
    pct_dist = 100 * float(seg[vis[1:]].sum() / seg.sum())
    relays, broken_at = relay_chain(s, ctx, vis)
    relay_info = {"masts": [{"route_index": int(i), "along_km": round(float(km[i]), 3), "lonlat": route_ll[i]}
                            for i in relays],
                  "covers_whole_route": broken_at is None,
                  "chain_breaks_at_km": None if broken_at is None else round(float(km[broken_at]), 3),
                  "method": "greedy along the route; each mast sees the previous mast or the base"}

    # hybrid plan: up to max_masts masts of the chain, orbital relay for the rest
    k_max = int(setting(s, "visibility.max_masts"))
    table, seen_max = coverage_by_masts(s, ctx, vis, relays, km)
    used = relays[:k_max]
    comms_plan = {
        "plan": setting(s, "visibility.comms_plan"),
        "masts_used": len(used),
        "masts": [{"route_index": int(i), "along_km": round(float(km[i]), 3), "lonlat": route_ll[i]} for i in used],
        "masts_predeployed": setting(s, "visibility.masts_predeployed"),
        "contact_percent_with_masts": round(100 * float(seg[seen_max[1:]].sum() / seg.sum()), 1),
        "orbital_relay_only_stretches": blind_stretches(seen_max, km),
        "coverage_by_number_of_masts": table,
        "orbital_relay_note": "Orbiter pass times are NOT modelled (no orbit data in this project): on the "
                              "relay-only stretches contact depends on an orbiter being overhead.",
    }

    # sensitivity: how much would a taller habitat mast help?
    mast_test = {}
    for hb in (3, 10, 30, 100):
        s2 = json.loads(json.dumps(s))
        s2["visibility"]["base_antenna_height"]["value"] = hb
        v2, _ = route_check(s2, route_ll)
        mast_test[str(hb)] = round(100 * float(seg[v2[1:]].sum() / seg.sum()), 1)

    cov, cg, (br, bc) = coverage_map(s, route_ll)
    out = OUTPUTS / "visibility"
    out.mkdir(parents=True, exist_ok=True)
    keys = ["visibility.base_antenna_height", "visibility.walker_antenna_height", "visibility.comms_plan",
            "visibility.max_masts", "visibility.masts_predeployed",
            "visibility.relay_antenna_height", "visibility.coverage_margin", "visibility.mars_radius",
            "route.chosen_option", "route.chosen_dem"]
    prov = provenance(["hirise_dtm", "ctx_dem"], keys, s)
    with rasterio.open(RAW["ctx_dem"]) as src:
        prof_r = src.profile.copy()
    prof_r.update(width=cov.shape[1], height=cov.shape[0], transform=cg.transform, dtype="uint8",
                  nodata=255, count=1, compress="deflate")
    with rasterio.open(out / "radio_coverage_ctx.tif", "w", **prof_r) as dst:
        dst.write(cov, 1)
        dst.update_tags(provenance=json.dumps(prov), values="1 = line of sight to base, 0 = blocked, 255 = no data")

    report = {
        "route": key, "points": int(len(vis)),
        "los_percent_of_route_distance": round(pct_dist, 1),
        "blind_stretches": stretches,
        "longest_blind_m": max([b["length_m"] for b in stretches], default=0),
        "relay_chain": relay_info,
        "comms_plan": comms_plan,
        "los_percent_by_base_mast_height_m": mast_test,
        "coverage_map_ctx": {"file": "outputs/visibility/radio_coverage_ctx.tif",
                             "visible_percent": round(100 * float((cov == 1).sum() / (cov != 255).sum()), 1)},
        "per_point_los": vis.astype(int).tolist(),
        "limits": ["Radio refraction ignored (thin atmosphere)", "Fresnel-zone clearance not modelled",
                   "Base = first point of the route (habitat at the landing site)"],
        "_provenance": prov,
    }
    write_json(report, "visibility.json")
    _print(report)
    _figure(cov, cg, route_ll, vis, relay_info, comms_plan, (br, bc), km)
    return report


def _print(r):
    print(f"Route {r['route']}: {r['points']} points; direct line of sight to base on "
          f"{r['los_percent_of_route_distance']}% of the route distance")
    bs = r["blind_stretches"]
    print(f"  {len(bs)} blind stretches, longest {r['longest_blind_m']} m")
    for b in sorted(bs, key=lambda b: -b["length_m"])[:8]:
        print(f"    km {b['from_km']:.2f} - {b['to_km']:.2f}  ({b['length_m']} m)")
    rs = r["relay_chain"]
    print(f"  Relay chain: {len(rs['masts'])} mast(s) -> whole route in contact: {rs['covers_whole_route']}"
          + ("" if rs["covers_whole_route"] else f" (breaks at km {rs['chain_breaks_at_km']})"))
    for m in rs["masts"]:
        print(f"    mast at km {m['along_km']:.2f}  ({m['lonlat'][0]:.5f} E, {m['lonlat'][1]:.5f} N)")
    cp = r["comms_plan"]
    print(f"  COMMS PLAN ({cp['plan']}): {cp['masts_used']} masts -> {cp['contact_percent_with_masts']}% of route "
          f"in direct/mast contact; orbital relay only on {len(cp['orbital_relay_only_stretches'])} stretches")
    for row in cp["coverage_by_number_of_masts"]:
        print(f"    {row['masts']:>2} masts: {row['contact_percent']:>5}% contact, continuous to km "
              f"{row['continuous_from_base_to_km']}")
    print("  Taller habitat mast -> share of route in contact: " +
          ", ".join(f"{h} m: {p}%" for h, p in r["los_percent_by_base_mast_height_m"].items()))
    print(f"  CTX coverage map: {r['coverage_map_ctx']['visible_percent']}% of the area around the route sees the base")
    print("Saved outputs/visibility.json, outputs/visibility/radio_coverage_ctx.tif, figures/radio_line_of_sight.png")


def _figure(cov, g, route_ll, vis, relay, plan, base_rc, km):
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    FIGURES.mkdir(exist_ok=True)
    fig, ax = plt.subplots(2, 1, figsize=(13, 9), gridspec_kw={"height_ratios": [3, 1]})
    c = np.where(cov == 255, np.nan, cov).astype(float)
    ax[0].imshow(c, cmap=ListedColormap(["#9e9e9e", "#9fd3ff"]), vmin=0, vmax=1, interpolation="nearest")
    r, cc = g.lonlat_to_rowcol(*zip(*route_ll))
    ax[0].scatter(cc[vis], r[vis], s=2, color="#1565c0", label="route: line of sight to base")
    ax[0].scatter(cc[~vis], r[~vis], s=4, color="#c0392b", label="route: NO line of sight")
    ax[0].scatter(base_rc[1], base_rc[0], marker="^", s=160, color="white", edgecolor="black", zorder=5,
                  label="base (habitat)")
    used = {m["route_index"] for m in plan["masts"]}
    for n, m in enumerate(relay["masts"]):
        rr, rc = g.lonlat_to_rowcol(*m["lonlat"])
        on = m["route_index"] in used
        ax[0].scatter(rc, rr, marker="s", s=90 if on else 40, color="gold" if on else "white", edgecolor="black",
                      zorder=5, label=("masts in plan" if on else "extra masts (full chain, not used)")
                      if n in (0, len(used)) else None)
    for m in plan["masts"]:
        ax[1].axvline(m["along_km"], color="goldenrod", lw=2)
    ax[0].set_xticks([]); ax[0].set_yticks([]); ax[0].legend(fontsize=8, loc="lower left")
    ax[0].set_title("Radio line of sight from the base (light blue = visible on CTX 20 m; route checked on HiRISE 1 m)")
    ax[1].axvspan(0, km[-1], color="#9fd3ff")                     # default: base or mast contact
    for b in plan["orbital_relay_only_stretches"]:
        ax[1].axvspan(b["from_km"], b["to_km"] + 0.003, color="#8e6cc8")
    ax[1].set_yticks([]); ax[1].set_xlabel("distance from base along route (km)")
    ax[1].set_title(f"Comms plan: blue = base or mast contact ({plan['contact_percent_with_masts']}%), "
                    f"purple = orbital relay only; gold lines = {plan['masts_used']} masts", fontsize=10)
    ax[1].set_xlim(0, km[-1])
    plt.tight_layout(); plt.savefig(FIGURES / "radio_line_of_sight.png", dpi=110); plt.close(fig)


if __name__ == "__main__":
    run()
