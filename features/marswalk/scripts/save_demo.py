"""Demo backup: save the API responses for preset demo requests, so the demo works even if the server fails.

    .venv\\Scripts\\python scripts\\save_demo.py

Writes
  demo/<preset>.json        the exact JSON the API returns for each preset (no server needed to make them)
  demo/index.json           list of presets with their requests
  demo/offline_demo.html    ONE self-contained page (Leaflet + map image + responses inside):
                            double-click it - no server, no internet needed.
"""
import base64
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import service                     # noqa: E402
from backend.context import load_appdata        # noqa: E402
from backend.io_utils import OUTPUTS, ROOT, setting  # noqa: E402

DEMO = ROOT / "demo"


def presets(s, has_global=False):
    base = {"lon": setting(s, "route.start_lon"), "lat": setting(s, "route.start_lat")}
    team_goal = {"lon": setting(s, "route.goal_lon"), "lat": setting(s, "route.goal_lat")}
    return [
        {"name": "team_route_refined", "kind": "route",
         "title": "1. Team plan: landing site -> delta top (1 m refined)",
         "request": {"start": base, "goal": team_goal, "refine_hirise": True}},
        {"name": "perseverance_sol1110", "kind": "route",
         "title": "2. Landing site -> Perseverance sol-1110 stop (20 m)",
         "request": {"start": base, "goal": {"lon": 77.3232, "lat": 18.4910}}},
        {"name": "dusty_season", "kind": "route",
         "title": "3. Same team walk in the dust-storm season (Ls 200)",
         "request": {"start": base, "goal": team_goal,
                     "season": {"mars_year": setting(s, "sun.mars_year"), "ls": 200}}},
        {"name": "explore_landing_site", "kind": "explore",
         "title": "4. Explore: everywhere reachable from the habitat (8 h EVA)",
         "request": {"start": base, "eva_limit_h": setting(s, "eva.limit")}},
    ] + ([{"name": "gale_estimate", "kind": "route",
           "title": "5. Anywhere on Mars: Gale crater, Curiosity landing site (200 m estimate)",
           "request": {"start": {"lon": 137.4417, "lat": -4.5895}, "goal": {"lon": 137.38, "lat": -4.68}}}]
         if has_global else [])


def full_request(req):
    """Fill in defaults exactly like the API's request model does."""
    out = {"start": req["start"], "goal": req.get("goal"), "eva_limit_h": req.get("eva_limit_h"),
           "season": req.get("season"), "refine_hirise": req.get("refine_hirise", False), "base": req.get("base")}
    return out if req.get("goal") else {"start": req["start"], "eva_limit_h": req.get("eva_limit_h")}


def build_offline_html(saved):
    page = (ROOT / "frontend" / "test.html").read_text(encoding="utf-8")
    css = (ROOT / "frontend" / "vendor" / "leaflet.css").read_text(encoding="utf-8")
    js = (ROOT / "frontend" / "vendor" / "leaflet.js").read_text(encoding="utf-8")
    meta = json.loads((OUTPUTS / "layers" / "traversability_route.json").read_text(encoding="utf-8"))
    png = base64.b64encode((OUTPUTS / "layers" / meta["image"]).read_bytes()).decode()
    demo = {"layer": meta, "layer_png": "data:image/png;base64," + png,
            "presets": [{"title": p["title"], "kind": p["kind"], "response": p["response"]} for p in saved]}
    data_js = "window.DEMO = " + json.dumps(demo).replace("</", "<\\/") + ";"
    page = page.replace('<link rel="stylesheet" href="vendor/leaflet.css">', f"<style>{css}</style>")
    page = page.replace('<script src="vendor/leaflet.js"></script>',
                        f"<script>{js}</script>\n<script>{data_js}</script>")
    page = page.replace("<title>Marswalk API test page</title>", "<title>Marswalk offline demo</title>")
    out = DEMO / "offline_demo.html"
    out.write_text(page, encoding="utf-8")
    return out


def main():
    DEMO.mkdir(exist_ok=True)
    t0 = time.time()
    data = load_appdata()
    print(f"data loaded in {time.time() - t0:.1f} s")
    saved = []
    for p in presets(data.settings, data.global_dem is not None):
        t = time.time()
        req = full_request(p["request"])
        resp = service.route(data, req) if p["kind"] == "route" else service.explore(data, req)
        (DEMO / f"{p['name']}.json").write_text(json.dumps(resp), encoding="utf-8")
        saved.append({**p, "request": req, "response": resp})
        print(f"  {p['title']}: {time.time() - t:.1f} s -> demo/{p['name']}.json "
              f"({len(json.dumps(resp)) / 1024:.0f} KB)")
    index = [{"name": p["name"], "kind": p["kind"], "title": p["title"], "request": p["request"],
              "endpoint": "/api/route" if p["kind"] == "route" else "/api/explore"} for p in saved]
    (DEMO / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")
    out = build_offline_html(saved)
    print(f"Saved demo/index.json and {out.relative_to(ROOT)} ({out.stat().st_size / 1e6:.1f} MB) — "
          "double-click it to show the demo without a server.")


if __name__ == "__main__":
    main()
