"""Marswalk HTTP API (FastAPI). Start it with:   .venv\\Scripts\\python run_server.py
then open http://localhost:8000/docs for an interactive page listing every endpoint.

All logic lives in backend/service.py; this file only handles HTTP: input checks, errors, CORS.
Data is loaded ONCE when the server starts (about 10 s) and then kept in memory.
"""
import json
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import heights, overlay, service
from backend.io_utils import OUTPUTS, ROOT, setting
from backend.point import UserError


class LonLat(BaseModel):
    lon: float = Field(..., description="longitude, degrees east (e.g. 77.4509)")
    lat: float = Field(..., ge=-90, le=90, description="latitude, degrees north (e.g. 18.4447)")


class Season(BaseModel):
    mars_year: int = Field(..., ge=1, le=100, description="Mars Year, e.g. 39")
    ls: float = Field(..., ge=0, lt=360, description="solar longitude (season), degrees")


class ElevationsRequest(BaseModel):
    points: list[list[float]] = Field(..., max_length=5000, description="[[lon, lat], ...] (up to 5000)")


class ExploreRequest(BaseModel):
    start: LonLat
    eva_limit_h: Optional[float] = Field(None, gt=0, le=24, description="EVA hard limit in Earth hours")


class RouteRequest(BaseModel):
    start: LonLat
    goal: LonLat
    eva_limit_h: Optional[float] = Field(None, gt=0, le=24, description="EVA hard limit in Earth hours")
    season: Optional[Season] = None
    refine_hirise: bool = False
    base: Optional[LonLat] = Field(None, description="radio base for line of sight (default: start)")
    alternatives: Optional[int] = Field(None, ge=0, le=5,
                                        description="how many different routes to offer (default 3; 0 = none)")


def create_app(data=None):
    """data: an AppData (tests pass a small synthetic one); None = load the real data at startup."""
    state = {"data": data, "cache": None, "tiles": None}

    @asynccontextmanager
    async def lifespan(app):
        if state["data"] is None:
            from backend.context import load_appdata
            state["data"] = load_appdata()
        state["cache"] = service.ResponseCache(int(setting(state["data"].settings, "api.cache_size")))
        state["tiles"] = service.ResponseCache(int(setting(state["data"].settings, "api.tile_cache_size")))
        yield

    app = FastAPI(title="Marswalk API", version="1.0", lifespan=lifespan,
                  description="Human EVA (Marswalk) planner for Jezero Crater, Mars. All coordinates lon/lat.")
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
                       expose_headers=["X-Layer", "X-Data-Tier", "X-Resolution-M", "X-Bounds-Lonlat", "X-Size"])

    @app.exception_handler(UserError)
    async def user_error(request: Request, exc: UserError):
        return JSONResponse(status_code=400, content={"error": str(exc)})

    @app.exception_handler(RequestValidationError)
    async def bad_input(request: Request, exc: RequestValidationError):
        msgs = [f"{'.'.join(str(x) for x in e['loc'] if x != 'body')}: {e['msg']}" for e in exc.errors()]
        return JSONResponse(status_code=400, content={"error": "invalid request: " + "; ".join(msgs)})

    @app.get("/", include_in_schema=False)
    def home():
        """The bare address opens the 3D view (2D test page: /test/test.html)."""
        return RedirectResponse(url="/test/cesium.html")

    @app.get("/api/info")
    def get_info():
        return service.info(state["data"])

    @app.get("/api/point")
    def get_point(lon: float = Query(..., description="longitude, degrees east"),
                  lat: float = Query(..., ge=-90, le=90, description="latitude, degrees north"),
                  base_lon: Optional[float] = Query(None, description="optional radio base longitude"),
                  base_lat: Optional[float] = Query(None, description="optional radio base latitude")):
        if (base_lon is None) != (base_lat is None):
            raise UserError("give both base_lon and base_lat, or neither")
        base = (base_lon, base_lat) if base_lon is not None else None
        return service.point(state["data"], lon, lat, base)

    @app.post("/api/route")
    def post_route(req: RouteRequest):
        return service.route(state["data"], req.model_dump(), state["cache"])

    @app.post("/api/explore")
    def post_explore(req: ExploreRequest):
        return service.explore(state["data"], req.model_dump(), state["cache"])

    @app.get("/api/overlay.png")
    def get_overlay(west: float, south: float, east: float, north: float,
                    width: int = Query(768, ge=16, le=4096, description="image width in pixels"),
                    layer: str = Query("auto", pattern="^(auto|walking_classes|slope_deg|elevation|color|tint|tan|photo)$")):
        key = f"overlay:{west:.4f},{south:.4f},{east:.4f},{north:.4f},{width},{layer}"
        hit = state["tiles"].get(key)
        if hit is None:
            png, meta = overlay.render(state["data"], west, south, east, north, width, layer)
            hit = {"png": png, "meta": meta}
            state["tiles"].put(key, hit)
        m = hit["meta"]
        return Response(content=hit["png"], media_type="image/png", headers={
            "X-Layer": m["layer"], "X-Data-Tier": m["data_tier"], "X-Resolution-M": str(m["resolution_m"]),
            "X-Bounds-Lonlat": ",".join(str(round(v, 6)) for v in m["bounds_lonlat"])})

    @app.get("/api/heightmap")
    def get_heightmap(west: float, south: float, east: float, north: float,
                      width: int = Query(65, ge=2, le=257), height: int = Query(65, ge=2, le=257)):
        """Terrain heights for one 3D map tile: float32 little-endian, row 0 = north edge (see docs/API.md)."""
        key = f"hm:{west:.6f},{south:.6f},{east:.6f},{north:.6f},{width},{height}"
        hit = state["tiles"].get(key)
        if hit is None:
            try:
                z, tier, spacing = heights.heightmap(state["data"], west, south, east, north, width, height)
            except ValueError as e:
                raise UserError(str(e))
            hit = {"bytes": z.astype("<f4").tobytes(), "tier": tier, "spacing": spacing}
            state["tiles"].put(key, hit)
        return Response(content=hit["bytes"], media_type="application/octet-stream", headers={
            "X-Data-Tier": hit["tier"], "X-Resolution-M": str(hit["spacing"]),
            "X-Size": f"{width}x{height}"})

    @app.post("/api/elevations")
    def post_elevations(req: ElevationsRequest):
        for p in req.points:
            if len(p) != 2 or not (-90 <= p[1] <= 90):
                raise UserError("points must be [lon, lat] pairs with -90 <= lat <= 90")
        return {"heights_m": heights.elevations(state["data"], req.points),
                "reference": "metres above the Mars areoid (MOLA); CTX 20 m inside Jezero, else HRSC+MOLA 200 m"}

    @app.get("/api/dust_calendar")
    def get_dust_calendar():
        d = state["data"].dust
        if d is None:
            raise UserError("dust calendar not computed yet: run run_all.py first")
        return d

    @app.get("/api/validation")
    def get_validation():
        f = OUTPUTS / "validation.json"
        if not f.exists():
            raise UserError("validation not computed yet: run run_all.py first")
        return json.loads(f.read_text(encoding="utf-8"))

    if (OUTPUTS / "layers").exists():
        app.mount("/layers", StaticFiles(directory=OUTPUTS / "layers"), name="layers")
    if (ROOT / "frontend").exists():   # test page: http://localhost:8000/test/test.html
        app.mount("/test", StaticFiles(directory=ROOT / "frontend", html=True), name="test")
    return app


app = create_app()
