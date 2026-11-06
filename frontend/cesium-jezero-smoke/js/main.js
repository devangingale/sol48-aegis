import { GEOTIFF_VERSION, LOCAL_DATA, R_MARS, BOX, SITE, CTX_URL, CTX_COLOUR_URL, CTX_PX, CTX_M, CTX, m2deg, SITES_URL } from './config.js';
import { dem, hs, min, max, mean, globalDem, globalKm, dtm, dtmOn, detailOn, zoneDem, cells, cellKey, cellAt, sampleCell, sampleDem, sampleDtm, sampleGlobal, featherWeight, height, fetchGrid, buildMips, loadCells, terrainProvider, refreshTerrain as refreshTerrainModule, maybeLoadDetail as maybeLoadDetailModule, loadPocDem, loadGlobalDem, loadCtxDtm, setDtmOn, setDetailOn } from './core/terrain.js';
const { fromArrayBuffer } = await import(`https://cdn.jsdelivr.net/npm/geotiff@${GEOTIFF_VERSION}/+esm`);
import { circularMidpoint } from './coordinates.js';
import { viewer, scene, camera, ell, tiling, flatTerrain } from './core/viewer.js';
import { drawGrid as drawGridOverlay, fmtGridLat, fmtGridLon } from './overlays/grid.js';
import { names, nameLabels, labelRects, rectsOverlap, loadNames, placeNames, declutter as declutterNames, showFeature, nearestNames } from './overlays/names.js';
import { NAMES_URL } from './config.js';

const C = window.Cesium;
const $ = id => document.getElementById(id);
const statusEl = $('status');
const status = (t, err) => { statusEl.textContent = t; statusEl.classList.toggle('err', !!err); console.log('[smoke]', t); };
window.addEventListener('error', e => status('Error: ' + e.message, true));
window.addEventListener('unhandledrejection', e => status('Error: ' + (e.reason?.message || e.reason), true));

// Bounds from poc-qgis/README.md (planetocentric, east-positive)


// CTX orthomosaic bounds in metres (gdalinfo), same Mars 2000 sphere equirectangular CRS as the DEM


await loadPocDem();
await loadGlobalDem();
await loadCtxDtm();
viewer.terrainProvider = terrainProvider;

// Global texture, streamed live from NASA Mars Trek (JPL): Viking MDIM 2.1 colour mosaic, 232 m source.
// Trek's EQ tile grid is 2 x 1 tiles at level 0, the same as Cesium's GeographicTilingScheme, rows from
// the north. Level 7 â‰ˆ 330 m/px. Needs internet; without it the globe shows its base colour.
const TREK_VIKING = 'https://trek.nasa.gov/tiles/Mars/EQ/Mars_Viking_MDIM21_ClrMosaic_global_232m/1.0.0/default/default028mm';
const vikingProvider = new C.UrlTemplateImageryProvider({
  url: `${TREK_VIKING}/{z}/{y}/{x}.jpg`,
  tilingScheme: new C.GeographicTilingScheme({ ellipsoid: ell }),
  tileWidth: 256, tileHeight: 256, maximumLevel: 7, hasAlphaChannel: false,
  credit: 'Viking MDIM 2.1 colour mosaic: NASA / USGS Astrogeology Â· tiles: NASA Mars Trek (JPL)',
});
let vikingErrors = 0;
vikingProvider.errorEvent.addEventListener(() => {
  if (++vikingErrors === 1) $('viking-meta').textContent = 'Some tiles failed to load from trek.nasa.gov (offline?).';
});
const vikingLayer = viewer.imageryLayers.addImageryProvider(vikingProvider);

// Higher-resolution global imagery, also streamed from NASA Mars Trek: THEMIS daytime infrared
// controlled mosaic, 100 m source, levels 0â€“9 (~80 m/px). Greyscale, and its brightness is surface
// temperature (rock vs dust), not visible colour, so it's blended over Viking and only drawn once
// the view is zoomed in.
const TREK_THEMIS = 'https://trek.nasa.gov/tiles/Mars/EQ/THEMIS_DayIR_ControlledMosaics_100m_v2_oct2018/1.0.0/default/default028mm';
const themisLayer = viewer.imageryLayers.addImageryProvider(new C.UrlTemplateImageryProvider({
  url: `${TREK_THEMIS}/{z}/{y}/{x}.png`,
  tilingScheme: new C.GeographicTilingScheme({ ellipsoid: ell }),
  tileWidth: 256, tileHeight: 256, maximumLevel: 9,
  credit: 'THEMIS day IR 100 m mosaic: NASA / ASU (Mars Odyssey) Â· tiles: NASA Mars Trek (JPL)',
}));
themisLayer.alpha = 0.7;
themisLayer.minimumTerrainLevel = 5;

// Optional ~5 m global CTX mosaic (NASA MRO CTX images, Caltech Murray Lab mosaic). Mars Trek lists it,
// but the tiles come from Esri's ArcGIS servers, a third-party host, so it's off by default and labelled.
// Esri grid: 512 px tiles, 2 x 1 at level 0 on the Mars 2000 sphere; level 12 â‰ˆ 5 m/px. Uncontrolled
// mosaic: positions can be off by tens of metres relative to MOLA.
const ESRI_CTX = 'https://astro.arcgis.com/arcgis/rest/services/OnMars/CTX/MapServer/tile/{z}/{y}/{x}';
// Every global CTX tile is composed in a Web Worker (fetch, decode, pixel loop), so the main thread
// only renders. Two modes, one layer each:
//   raw:    CTX pixels unchanged (greyscale, as recorded); coverage gaps filled with greyscale Viking,
//           brightness-matched to CTX (Viking mean ~96 vs CTX ~130, so x1.35)
//   colour: DERIVED, out = viking_colour * (ctx / ctx_coarse), where ctx_coarse is the same place in the
//           CTX tile three levels up, upsampled. Colour AND large-scale brightness come from Viking, so
//           near tiles match the plain Viking drawn farther away; CTX adds only the detail finer than
//           8 of its pixels. The coarse tile is continuous across tiles, so neighbouring tiles agree.
//           Gaps show Viking colour.
// Near the poles the CTX mosaic is a patchwork of strips from different seasons that fan out on the
// lat/lon grid, so CTX ends at CTX_LAT, fading out over the last CTX_FADE degrees per pixel row so there
// is no hard edge against the Viking colour beyond.
// Same-extent tiles: Esri's 512 px level L tile covers exactly Trek's 256 px level L tile; Viking stops at
// level 7, so deeper tiles use the matching part of their level-7 ancestor, upsampled smoothly.
const CTX_LAT = 70, CTX_FADE = 4;
const ctxLatRect = C.Rectangle.fromDegrees(-180, -CTX_LAT, 180, CTX_LAT);
const VIKING_MEAN = 96, GAIN = 0.74, VIKING_GREY_GAIN = 1.35;
const ctxWorkerUrl = new URL('../workers/ctx-worker.js', import.meta.url);
const ctxWorkers = [new Worker(ctxWorkerUrl), new Worker(ctxWorkerUrl)];
const ctxPending = new Map();
let ctxNextId = 0;
for (const w of ctxWorkers) w.onmessage = ({ data: { id, bmp } }) => { ctxPending.get(id)?.(bmp); ctxPending.delete(id); };
const emptyTile = () => { const e = new OffscreenCanvas(1, 1); e.getContext('2d'); return e.transferToImageBitmap(); };
let ctxInFlight = 0;
const CTX_MAX_IN_FLIGHT = 16;
class CtxProvider {
  constructor(mode) {
    this.mode = mode;
    this.tilingScheme = new C.GeographicTilingScheme({ ellipsoid: ell });
    this.rectangle = this.tilingScheme.rectangle;
    this.tileWidth = 512; this.tileHeight = 512; this.minimumLevel = 0; this.maximumLevel = 12;
    this.hasAlphaChannel = true; this.errorEvent = new C.Event(); this.ready = true;
    this.credit = new C.Credit('CTX global mosaic: NASA/JPL/MSSS, Caltech Murray Lab, tiles Esri ArcGIS (third-party host)' +
      (mode === 'colour' ? '; colourised with Viking MDIM 2.1 (NASA/USGS) in the browser' : '; gaps: Viking MDIM 2.1 (NASA/USGS)'));
  }
  getTileCredits() { return undefined; }
  pickFeatures() { return undefined; }
  // Returning undefined tells Cesium to retry later, which keeps the number of tiles in flight bounded
  requestImage(x, y, level) {
    if (ctxInFlight >= CTX_MAX_IN_FLIGHT) return undefined;
    ctxInFlight++;
    const vz = Math.min(level, 7), d = level - vz, sw = 256 / (1 << d), span = 180 / (1 << level);
    const id = ctxNextId++;
    const done = new Promise(res => ctxPending.set(id, res));
    ctxWorkers[id % ctxWorkers.length].postMessage({
      id, mode: this.mode,
      ctxUrl: ESRI_CTX.replace('{z}', level).replace('{y}', y).replace('{x}', x),
      vikUrl: `${TREK_VIKING}/${vz}/${y >> d}/${x >> d}.jpg`,
      sx: (x - ((x >> d) << d)) * sw, sy: (y - ((y >> d) << d)) * sw, sw,
      north: 90 - y * span, south: 90 - (y + 1) * span,
      // The CTX tile three levels up covering this one, for the detail ratio (colour mode)
      ...(level >= 3 ? { coarseUrl: ESRI_CTX.replace('{z}', level - 3).replace('{y}', y >> 3).replace('{x}', x >> 3),
                         cx: (x & 7) * 64, cy: (y & 7) * 64, cw: 64 } : {}),
    });
    return done.then(b => b || emptyTile()).finally(() => { ctxInFlight--; });
  }
}
// ---------- Zone CTX, streamed at full resolution ----------
// The selected Exploration Zone's USGS CTX mosaic (~5 m) read tile by tile straight from the USGS bucket with
// HTTP range requests (the files are tiled GeoTIFFs with .ovr overviews), only for what is on screen and only
// when zoomed in (levels 10â€“12, ~10â€“5 m/px). Colour: the stored ~40 m colour layer times the finer CTX detail,
// out = colour40 * ctx / ctx40, with ctx40 the same overview level the 40 m layer was made from, so the stream is
// identical to the layer under it at 40 m scale and only adds detail (no tile edges).
// Tiles are declared 256 px but drawn at 512â€“1024: Cesium picks the level from the terrain's geometric error,
// which for our 65-post heightmaps is coarse, so this keeps them as sharp as the source.
const ZONE_STREAM_MIN = 10, ZONE_STREAM_MAX = 12, ZONE_STREAM_IN_FLIGHT = 8;
const zoneWorkerUrl = new URL('../workers/zone-stream-worker.js', import.meta.url);
class ZoneStreamProvider {
  constructor(site) {
    this.tilingScheme = new C.GeographicTilingScheme({ ellipsoid: ell });
    this.rectangle = C.Rectangle.fromDegrees(site.w, site.s, site.e, site.n);
    this.tileWidth = 256; this.tileHeight = 256; this.minimumLevel = 0; this.maximumLevel = ZONE_STREAM_MAX;
    this.hasAlphaChannel = true; this.errorEvent = new C.Event(); this.ready = true;
    this.credit = new C.Credit('Zone CTX mosaic at full resolution: NASA/JPL/MSSS, USGS Astrogeology (streamed); colour from the Viking-coloured 40 m layer');
    this.worker = new Worker(zoneWorkerUrl, { type: 'module' });
    this.pending = new Map(); this.nextId = 0; this.inFlight = 0;
    this.worker.onmessage = ({ data: { id, bmp } }) => { this.pending.get(id)?.(bmp); this.pending.delete(id); };
    this.nativeDeg = site.native_m / (Math.PI / 180 * R_MARS);
    const base = new URL(LOCAL_DATA, location.href).href;
    this.worker.postMessage({ open: site.source, colour: { W: site.detail.px[0],
      quads: site.detail.quads.map(q => ({ url: base + q.file, w: q.w, e: q.e, s: q.s, n: q.n })) } });
  }
  getTileCredits() { return undefined; }
  pickFeatures() { return undefined; }
  requestImage(x, y, level) {
    if (level < ZONE_STREAM_MIN) return Promise.resolve(emptyTile());   // the stored 40 m layer covers these
    if (this.inFlight >= ZONE_STREAM_IN_FLIGHT) return undefined;       // Cesium retries later
    this.inFlight++;
    const r = this.tilingScheme.tileXYToRectangle(x, y, level), D = C.Math.toDegrees;
    const id = this.nextId++;
    const done = new Promise(res => this.pending.set(id, res));
    // Pixels per tile: as many as the ~5 m source supports, 512â€“1024 (Cesium picks the level for 256)
    const px = Math.min(1024, Math.max(512, 2 ** Math.round(Math.log2(D(r.east - r.west) / this.nativeDeg))));
    this.worker.postMessage({ id, w: D(r.west), e: D(r.east), s: D(r.south), n: D(r.north), N: px });
    return done.then(b => b || emptyTile()).finally(() => { this.inFlight--; });
  }
  destroy() { this.worker.postMessage({ close: true }); this.worker.terminate(); for (const r of this.pending.values()) r(null); this.pending.clear(); }
}

// Drawn at every zoom level: if CTX only appeared from some level on, tilted views would mix tiles made
// two different ways (plain Viking far away, Viking + CTX near) and show each tile edge as a patch.
const makeCtxLayer = mode => {
  const layer = new C.ImageryLayer(new CtxProvider(mode), { rectangle: ctxLatRect });
  viewer.imageryLayers.add(layer);
  return layer;
};
let ctxGlobalLayer = null, ctxColourGlobalLayer = null;
function ensureCtxLayer(mode) {
  const key = mode === 'raw' ? 'ctxGlobalLayer' : 'ctxColourGlobalLayer';
  if (!window[key]) window[key] = makeCtxLayer(mode);
  if (mode === 'raw') ctxGlobalLayer = window[key]; else ctxColourGlobalLayer = window[key];
  return window[key];
}
// Our click handler owns selection; drop Cesium's double-click-to-track
viewer.cesiumWidget.screenSpaceEventHandler.removeInputAction(C.ScreenSpaceEventType.LEFT_DOUBLE_CLICK);

// Drape: rainbow elevation ramp multiplied by the hillshade
const STOPS = [[0, [40, 40, 160]], [0.2, [0, 140, 230]], [0.4, [0, 190, 120]], [0.6, [230, 220, 40]],
               [0.8, [230, 110, 30]], [1, [200, 40, 40]]];
function ramp(t) {
  for (let k = 1; k < STOPS.length; k++) {
    if (t <= STOPS[k][0]) {
      const [t0, a] = STOPS[k - 1], [t1, b] = STOPS[k], u = (t - t0) / (t1 - t0);
      return a.map((c, i) => c + (b[i] - c) * u);
    }
  }
  return STOPS[STOPS.length - 1][1];
}
let elevLayer = null;
if (dem && hs) {
  const cv = document.createElement('canvas');
  cv.width = dem.w + 2; cv.height = dem.h + 2;
  const ctx = cv.getContext('2d');
  const img = ctx.createImageData(dem.w, dem.h);
  for (let k = 0; k < dem.data.length; k++) {
    const rgb = ramp((dem.data[k] - min) / (max - min));
    const shade = Math.min(1.25, 0.25 + hs.data[k] / 255);
    for (let c = 0; c < 3; c++) img.data[4 * k + c] = Math.min(255, rgb[c] * shade);
    // Fade the drape over the same edge band as the terrain, at this pixel's centre
    const i = k % dem.w, j = Math.floor(k / dem.w);
    const lon = BOX.w + (i + 0.5) * (BOX.e - BOX.w) / dem.w, lat = BOX.n - (j + 0.5) * (BOX.n - BOX.s) / dem.h;
    img.data[4 * k + 3] = Math.round(255 * featherWeight(lon, lat));
  }
  ctx.putImageData(img, 1, 1);
  const px = (BOX.e - BOX.w) / dem.w, py = (BOX.n - BOX.s) / dem.h;
  elevLayer = viewer.imageryLayers.addImageryProvider(new C.SingleTileImageryProvider({
    url: cv.toDataURL(), rectangle: C.Rectangle.fromDegrees(BOX.w - px, BOX.s - py, BOX.e + px, BOX.n + py),
    tileWidth: cv.width, tileHeight: cv.height, ellipsoid: ell,
  }));
} else {
  console.info('[smoke] Jezero elevation drape skipped (POC DEM missing)');
  if ($('l-elev')) {
    $('l-elev').checked = false;
    $('l-elev').disabled = true;
    $('l-elev').parentElement?.classList.add('disabled');
  }
}

// CTX texture on top. fetch-ctx.sh already added the 1 px transparent border, so the
// rectangle is grown by one source pixel on each side.
// Two versions: the original greyscale (fetch-ctx.sh) and a colourised, edge-feathered one
// (colourise-ctx.sh). Both have the same footprint and border, so they share the rectangle.
const ctxRect = (() => {
  const qx = (CTX.e - CTX.w) / CTX_PX.w, qy = (CTX.n - CTX.s) / CTX_PX.h;
  return C.Rectangle.fromDegrees(CTX.w - qx, CTX.s - qy, CTX.e + qx, CTX.n + qy);
})();
async function addCtx(url, credit) {
  try {
    const res = await fetch(url);
    if (!res.ok) {
      console.info(`[smoke] Optional local raster not found (${url}): HTTP ${res.status}`);
      return null;
    }
    const blob = await res.blob();
    const blobUrl = URL.createObjectURL(blob);
    const provider = await C.SingleTileImageryProvider.fromUrl(blobUrl, { rectangle: ctxRect, ellipsoid: ell, credit });
    return viewer.imageryLayers.addImageryProvider(provider);
  } catch (e) {
    console.info(`[smoke] Optional local raster not loaded (${url}):`, e.message);
    return null;
  }
}
const ctxGreyLayer = await addCtx(CTX_URL, 'CTX: NASA/JPL/MSSS, mosaic USGS Astrogeology');
const ctxColourLayer = await addCtx(CTX_COLOUR_URL,
  'CTX: NASA/JPL/MSSS, mosaic USGS Astrogeology; colourised with Viking MDIM 2.1 (NASA/USGS)');
const ctxLayer = ctxGreyLayer || ctxColourLayer;
if (!ctxLayer) {
  $('ctx-meta').textContent = 'Not found. Run fetch-ctx.sh to download it.';
  $('l-ctx').checked = false;
  $('l-ctx').disabled = true;
  $('row-ctx').classList.add('disabled');
}

// 100 km exploration-zone ring (great-circle offsets on the Mars sphere)
const ring = [];
const lat1 = C.Math.toRadians(SITE.lat), lon1 = C.Math.toRadians(SITE.lon), ang = 100e3 / R_MARS;
for (let b = 0; b <= 360; b += 3) {
  const br = C.Math.toRadians(b);
  const lat2 = Math.asin(Math.sin(lat1) * Math.cos(ang) + Math.cos(lat1) * Math.sin(ang) * Math.cos(br));
  const lon2 = lon1 + Math.atan2(Math.sin(br) * Math.sin(ang) * Math.cos(lat1), Math.cos(ang) - Math.sin(lat1) * Math.sin(lat2));
  ring.push(C.Math.toDegrees(lon2), C.Math.toDegrees(lat2));
}
const boxLine = b => C.Cartesian3.fromDegreesArray([b.w, b.s, b.e, b.s, b.e, b.n, b.w, b.n, b.w, b.s], ell);
const zoneEnt = viewer.entities.add({ polyline: { positions: C.Cartesian3.fromDegreesArray(ring, ell), width: 3,
  material: C.Color.fromCssColorString('#ffd400'), clampToGround: true } });
const demBoxEnt = viewer.entities.add({ polyline: { positions: boxLine(BOX), width: 2,
  material: C.Color.fromCssColorString('#33ccff'), clampToGround: true } });
const ctxBoxEnt = viewer.entities.add({ polyline: { positions: boxLine(CTX), width: 2,
  material: new C.PolylineDashMaterialProperty({ color: C.Color.WHITE, dashLength: 12 }), clampToGround: true } });
const siteEnt = viewer.entities.add({ position: C.Cartesian3.fromDegrees(SITE.lon, SITE.lat, 0, ell),
  point: { pixelSize: 10, color: C.Color.WHITE, outlineColor: C.Color.BLACK, outlineWidth: 2,
           heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY },
  label: { text: 'Jezero', font: '600 14px system-ui, sans-serif', pixelOffset: new C.Cartesian2(0, -20),
           outlineColor: C.Color.BLACK, outlineWidth: 3, style: C.LabelStyle.FILL_AND_OUTLINE,
           heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY } });
const pickEnt = viewer.entities.add({ show: false, position: C.Cartesian3.ZERO,
  point: { pixelSize: 9, color: C.Color.fromCssColorString('#ff8a3d'), outlineColor: C.Color.BLACK, outlineWidth: 2,
           heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY } });
// Perseverance landing site, shown only during the guided tour (NASA-reported, rounded)
const LANDING = { lon: 77.45, lat: 18.44 };
const landingEnt = viewer.entities.add({ show: false, position: C.Cartesian3.fromDegrees(LANDING.lon, LANDING.lat, 0, ell),
  point: { pixelSize: 9, color: C.Color.fromCssColorString('#4cc3ff'), outlineColor: C.Color.BLACK, outlineWidth: 2,
           heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY },
  label: { text: 'Perseverance landing (â‰ˆ)', font: '600 13px system-ui, sans-serif', pixelOffset: new C.Cartesian2(0, -18),
           outlineColor: C.Color.BLACK, outlineWidth: 3, style: C.LabelStyle.FILL_AND_OUTLINE,
           heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY } });

// ---------- Helpers ----------
const fmtLat = d => `${Math.abs(d).toFixed(4)}Â° ${d >= 0 ? 'N' : 'S'}`;
const fmtLon = d => `${(((d % 360) + 360) % 360).toFixed(4)}Â° E`;
const fmtM = m => `${Math.round(m).toLocaleString('en-US')} m`;
const fmtDist = m => m >= 1000 ? `${(m / 1000).toFixed(m >= 10000 ? 1 : 2)} km` : `${Math.round(m)} m`;
const inBox = (b, lon, lat) => lon >= b.w && lon <= b.e && lat >= b.s && lat <= b.n;
// Ground size of a lat/lon box on the Mars sphere
const boxKm = b => {
  const latc = C.Math.toRadians((b.s + b.n) / 2);
  return [R_MARS * C.Math.toRadians(b.e - b.w) * Math.cos(latc) / 1000, R_MARS * C.Math.toRadians(b.n - b.s) / 1000];
};
const surfaceDist = (lonA, latA, lonB, latB) => new C.EllipsoidGeodesic(
  C.Cartographic.fromDegrees(lonA, latA), C.Cartographic.fromDegrees(lonB, latB), ell).surfaceDistance;
const badge = (k, t) => `<span class="badge b-${k}">${t}</span>`;

function pickCartesian(win) {
  let p;
  if (scene.mode === C.SceneMode.SCENE3D) {
    const ray = camera.getPickRay(win);
    if (ray) p = scene.globe.pick(ray, scene);
  }
  return p || camera.pickEllipsoid(win, ell);
}
function pickDeg(win) {
  const p = pickCartesian(win);
  if (!p) return null;
  const c = C.Cartographic.fromCartesian(p, ell);
  return c && { lon: C.Math.toDegrees(c.longitude), lat: C.Math.toDegrees(c.latitude) };
}

// Live layer implementations stay together here; the unused preparatory js/core/layers.js copy was removed.
// ---------- Layers ----------
const bind = (id, fn) => { const el = $(id); el.onchange = () => fn(el.checked); fn(el.checked); };
bind('l-terrain', on => { viewer.terrainProvider = on ? terrainProvider : flatTerrain; });
// Rebuild the terrain provider so Cesium re-requests tiles after new height data arrives
// Swapping the provider makes Cesium drop and reload every terrain tile, so only do it when the camera is
// close enough for 463 m vs 7 km to show. From farther away the new data is used anyway as finer tiles
// load while zooming in. force: always swap (e.g. the detail toggle).
function refreshTerrain(force) { refreshTerrainModule(viewer, force, () => placeNames(placeSites, height)); }

$('l-dtm').onchange = () => { setDtmOn($('l-dtm').checked); refreshTerrain(true); };
if (!dtm) {
  $('l-dtm').checked = false; $('l-dtm').disabled = true; $('row-dtm').classList.add('disabled');
  $('dtm-meta').textContent = 'Not found. Run fetch-ctx-dtm.sh to download it (9.7 MB, this site only).';
}
$('l-detail').onchange = () => { setDetailOn($('l-detail').checked); if (cells.size) refreshTerrain(true); };
bind('l-viking', on => { vikingLayer.show = on; });
bind('l-themis', on => { themisLayer.show = on; });
function applyCtxGlobal() {
  const on = $('l-ctxg').checked, colour = $('l-ctx-colour').checked;
  if (!on) { if (ctxColourGlobalLayer) ctxColourGlobalLayer.show = false; if (ctxGlobalLayer) ctxGlobalLayer.show = false; return; }
  const active = ensureCtxLayer(colour ? 'colour' : 'raw');
  active.show = true;
  if (colour && ctxGlobalLayer) ctxGlobalLayer.show = false;
  if (!colour && ctxColourGlobalLayer) ctxColourGlobalLayer.show = false;
}
$('l-ctxg').onchange = () => { applyCtxGlobal(); updateEzImagery(); };
$('l-ctx-colour').addEventListener('change', applyCtxGlobal);
applyCtxGlobal();
// Planet-wide elevation colour: Cesium's ElevationRamp globe material on the MOLA terrain heights, with the
// same colour stops as the Jezero drape, blended over the imagery at the chosen opacity
const PLANET = [-8200, 21200];                                  // MOLA elevation range of Mars, metres
const tint = { min: min, max: max, goal: [min, max], op: 0.65 };
const rampCanvas = document.createElement('canvas');
rampCanvas.width = 256; rampCanvas.height = 1;
function drawRamp() {
  const g = rampCanvas.getContext('2d'), im = g.createImageData(256, 1);
  for (let x = 0; x < 256; x++) {
    const c = ramp(x / 255);
    im.data.set([c[0], c[1], c[2], Math.round(255 * tint.op)], 4 * x);
  }
  g.putImageData(im, 0, 0);
}
drawRamp();
const tintMat = C.Material.fromType('ElevationRamp', { image: rampCanvas, minimumHeight: min, maximumHeight: max });
function applyTint() {
  const on = $('l-elev').checked && $('l-terrain').checked;
  scene.globe.material = on ? tintMat : undefined;
  if (elevLayer) elevLayer.show = $('l-elev').checked;                         // Jezero's hillshaded 1Â° box
  $('row-tint').classList.toggle('disabled', !$('l-elev').checked);
}
// Heights in the current view (or the selected site), 2ndâ€“98th percentile, so the colours always span it
function tintGoal() {
  const mode = $('tint-range').value;
  if (mode === 'planet') return PLANET;
  let r;
  if (mode === 'zone' && shownEz) r = { w: shownEz.w, e: shownEz.e, s: shownEz.s, n: shownEz.n };
  else if (mode === 'zone') r = { w: BOX.w - 1.5, e: BOX.e + 1.5, s: BOX.s - 1.5, n: BOX.n + 1.5 };
  else {
    const vr = camera.computeViewRectangle(ell);
    if (!vr) return PLANET;
    r = { w: C.Math.toDegrees(vr.west), e: C.Math.toDegrees(vr.east), s: C.Math.toDegrees(vr.south), n: C.Math.toDegrees(vr.north) };
    if (r.e < r.w) r.e += 360;
    if (r.e - r.w > 150 || r.n - r.s > 100) return PLANET;
  }
  const zs = [], N = 32;
  for (let a = 0; a < N; a++) for (let b = 0; b < N; b++) {
    let lon = r.w + (r.e - r.w) * (a + 0.5) / N; if (lon > 180) lon -= 360;
    zs.push(height(lon, r.s + (r.n - r.s) * (b + 0.5) / N));
  }
  zs.sort((x, y) => x - y);
  let lo = zs[Math.floor(zs.length * 0.02)], hi = zs[Math.ceil(zs.length * 0.98) - 1];
  if (hi - lo < 50) { const m = (lo + hi) / 2; lo = m - 25; hi = m + 25; }
  return [lo, hi];
}
function updateTint() { if ($('l-elev').checked) tint.goal = tintGoal(); }
// Ease the range towards its goal so the colours don't jump when the view changes
scene.preRender.addEventListener(() => {
  if (!scene.globe.material) return;
  const [g0, g1] = tint.goal;
  if (Math.abs(tint.min - g0) < 1 && Math.abs(tint.max - g1) < 1) return;
  tint.min += (g0 - tint.min) * 0.15; tint.max += (g1 - tint.max) * 0.15;
  if (Math.abs(tint.min - g0) < 1) tint.min = g0;
  if (Math.abs(tint.max - g1) < 1) tint.max = g1;
  tintMat.uniforms.minimumHeight = tint.min; tintMat.uniforms.maximumHeight = tint.max;
  tintLegend();
});
const fmtKm = v => Math.abs(v) >= 10000 ? `${(v / 1000).toFixed(1)} km` : `${Math.round(v).toLocaleString('en-US')} m`;
function tintLegend() {
  const [lo, hi] = tint.goal;
  $('lg-ticks').innerHTML = [lo, (lo + hi) / 2, hi].map(v => `<span>${fmtKm(v)}</span>`).join('');
  const mode = $('tint-range').value;
  $('lg-note').textContent = 'Relative to the MOLA areoid. ' + (mode === 'planet' ? 'Fixed: the full elevation range of Mars.'
    : mode === 'zone' ? `Stretched to ${shownEz ? shownEz.name : 'Jezero'} (2ndâ€“98th percentile).`
    : 'Stretched to the heights in view (2ndâ€“98th percentile); updates as you move.');
}
bind('l-elev', () => { applyTint(); updateTint(); tintLegend(); });
$('tint-range').onchange = () => { updateTint(); tintLegend(); };
$('tint-op').oninput = e => { tint.op = e.target.value / 100; $('tint-opv').textContent = `${e.target.value}%`; drawRamp(); tintMat.uniforms.image = rampCanvas.toDataURL(); };
$('l-terrain').addEventListener('change', applyTint);
camera.moveEnd.addEventListener(() => { if ($('tint-range').value !== 'planet') { updateTint(); tintLegend(); } });
function applyCtx() {
  const on = $('l-ctx').checked, colour = $('l-ctx-colour').checked && !!ctxColourLayer;
  if (ctxColourLayer) ctxColourLayer.show = on && colour;
  if (ctxGreyLayer) ctxGreyLayer.show = on && (!colour || !ctxColourLayer);
}
bind('l-ctx', applyCtx);
bind('l-ctx-colour', applyCtx);
// The toggle also drives the global CTX, so it stays usable; applyCtx() falls back to whichever
// Jezero version exists.
if (ctxLayer && (!ctxColourLayer || !ctxGreyLayer)) {
  $('ctx-colour-meta').textContent += ctxColourLayer
    ? ' (Jezero: only the colourised file is present.)'
    : ' (Jezero: colourised file not found; run colourise-ctx.sh.)';
}
bind('l-cov', on => { demBoxEnt.show = on; ctxBoxEnt.show = on; });
bind('l-zone', on => { zoneEnt.show = on; });
function setLayer(id, on) {
  const el = $(id);
  if (el.disabled || el.checked === on) return;
  el.checked = on; el.onchange();
}

const [ctxEW, ctxNS] = boxKm(CTX), [demEW, demNS] = boxKm(BOX);
if (ctxLayer) $('ctx-meta').textContent =
  `MRO Context Camera orthomosaic (USGS for Mars 2020), 6 m/px, ${CTX_PX.w} Ã— ${CTX_PX.h} px, â‰ˆ${ctxEW.toFixed(0)} Ã— ${ctxNS.toFixed(0)} km.`;

// ---------- Legend ----------
const grad = STOPS.map(([t, [r, g, b]]) => `rgb(${r},${g},${b}) ${t * 100}%`).join(',');
$('lg-bar').style.background = `linear-gradient(to right, ${grad})`;
$('lg-ticks').innerHTML = [min, (min + max) / 2, max].map(v => `<span>${Math.round(v)}</span>`).join('');

// ---------- Site panel ----------
const siteElev = sampleDem(SITE.lon, SITE.lat);
$('site-dl').innerHTML = `
  <dt>Latitude</dt><dd>${fmtLat(SITE.lat)}</dd>
  <dt>Longitude</dt><dd>${fmtLon(SITE.lon)}</dd>
  <dt>Elevation ${badge('src', 'MOLA')}</dt><dd>${siteElev === siteElev ? fmtM(siteElev) : 'â€”'}
    <small>At the marker, bilinear between 463 m DEM posts. Relative to the MOLA areoid.</small></dd>
  <div class="kicker" style="grid-column:1/-1">Terrain (DEM)</div>
  <dt>Dataset</dt><dd>MGS MOLA MEGDR<small>NASA PDS Geosciences Node</small></dd>
  <dt>Resolution</dt><dd>463 m/px<small>128 px/degree</small></dd>
  <dt>Coverage</dt><dd>${BOX.w.toFixed(2)}â€“${BOX.e.toFixed(2)}Â° E<br>${BOX.s.toFixed(2)}â€“${BOX.n.toFixed(2)}Â° N
    <small>1Â° Ã— 1Â° crop, â‰ˆ${demEW.toFixed(0)} Ã— ${demNS.toFixed(0)} km${dem ? `, ${dem.w} Ã— ${dem.h} px` : ' Â· not loaded'}</small></dd>
  <dt>Elevation range</dt><dd>${dem ? `${fmtM(min)} to ${fmtM(max)}` : 'â€”'}<small>Within this crop</small></dd>
  <div class="kicker" style="grid-column:1/-1">Imagery (CTX)</div>
  <dt>Dataset</dt><dd>MRO CTX orthomosaic<small>Mars 2020 TRN, USGS Astrogeology</small></dd>
  <dt>Resolution</dt><dd>6 m/px<small>${CTX_PX.w} Ã— ${CTX_PX.h} px</small></dd>
  <dt>Coverage</dt><dd>${CTX.w.toFixed(2)}â€“${CTX.e.toFixed(2)}Â° E<br>${CTX.s.toFixed(2)}â€“${CTX.n.toFixed(2)}Â° N
    <small>â‰ˆ${ctxEW.toFixed(0)} Ã— ${ctxNS.toFixed(0)} km${ctxLayer ? '' : ' Â· not loaded'}</small></dd>
  <dt>Marker in CTX</dt><dd>${inBox(CTX, SITE.lon, SITE.lat) ? 'Yes' : 'No'}</dd>
  <dt>Relief here</dt><dd>${dtm ? 'CTX DTM 20 m' : 'MOLA 463 m'}<small>${dtm
    ? 'Mars 2020 CTX elevation model, same footprint as the image' : 'Run fetch-ctx-dtm.sh for 20 m relief'}</small></dd>`;

// Live site loading, marker entities, and imagery are kept here because their selection callbacks also drive
// camera controls and the guided tour; unused preparatory js/sites/markers.js and site-card.js copies were removed.
// ---------- Exploration Zones ----------
// NASA's candidate human landing sites with a USGS CTX mosaic each (fetch-ez-sites.sh). Jezero is skipped
// here: it has its own, more detailed data. Markers and labels are primitives so the de-clutter can
// manage them; each site's ~80 m texture is only added while the camera is within EZ_NEAR.
let ezSites = [];
try {
  const r = await fetch(SITES_URL, { cache: 'no-cache' });
  if (r.ok) ezSites = (await r.json()).filter(s => s.id !== 'jezero');
  else console.info('[smoke] Optional sites.json not found: HTTP ' + r.status);
} catch (e) {
  console.info('[smoke] Optional sites.json not loaded:', e.message);
}
const ezLabels = scene.primitives.add(new C.LabelCollection({ scene }));
const ezPoints = scene.primitives.add(new C.PointPrimitiveCollection());
const EZ_COLOR = C.Color.fromCssColorString('#5fe0ff');
for (const s of ezSites) {
  s.lon = circularMidpoint(s.w, s.e); s.lat = (s.s + s.n) / 2;
  s.label = ezLabels.add({ id: { ezId: s.id }, text: s.name, font: '600 13px Roboto, system-ui, sans-serif',
    fillColor: EZ_COLOR, outlineColor: C.Color.BLACK, outlineWidth: 3, style: C.LabelStyle.FILL_AND_OUTLINE,
    pixelOffset: new C.Cartesian2(0, -17), horizontalOrigin: C.HorizontalOrigin.CENTER, verticalOrigin: C.VerticalOrigin.CENTER,
    disableDepthTestDistance: 3e5, show: false });
  s.point = ezPoints.add({ id: { ezId: s.id }, color: EZ_COLOR, pixelSize: 9, outlineColor: C.Color.BLACK, outlineWidth: 2,
    disableDepthTestDistance: 3e5 });
  $('sitesel').add(new Option(s.name, s.id));
}
function placeSites() {
  const exag = scene.verticalExaggeration, on = $('l-terrain').checked;
  for (const s of ezSites) s.label.position = s.point.position =
    C.Cartesian3.fromDegrees(s.lon, s.lat, (on ? height(s.lon, s.lat) * exag : 0) + 300, ell);
}
placeSites();
const ezBoxEnt = viewer.entities.add({ show: false, polyline: { positions: [], width: 2,
  material: new C.PolylineDashMaterialProperty({ color: EZ_COLOR, dashLength: 16 }), clampToGround: true } });
// Outline of the selected zone's ~5 m patch, like Jezero's CTX 6 m box
const ezHiresEnt = viewer.entities.add({ show: false, polyline: { positions: [], width: 2,
  material: new C.PolylineDashMaterialProperty({ color: C.Color.WHITE, dashLength: 12 }), clampToGround: true } });
$('l-cov').addEventListener('change', () => { ezHiresEnt.show = $('l-cov').checked && !!shownEz?.hires; });
if (!ezSites.length) {
  $('ez-meta').textContent = 'Not found. Run fetch-ez-sites.sh to download them (~60 MB for 39 sites).';
  for (const id of ['l-ez', 'l-ez-img']) { $(id).checked = false; $(id).disabled = true; }
  $('row-ez').classList.add('disabled'); $('row-ez-img').classList.add('disabled');
}
// Textures: add near the camera, drop far away (hysteresis), below the 5 m CTX layer
const EZ_NEAR = 2.5e6, EZ_FAR = 4e6;
// What the selected zone should show: ~40 m colour quadrants (fetch-ez-detail.sh) when colourising is on,
// else ~80 m colour (colourise-ez-sites.sh), else ~80 m raw grey CTX
function ezWanted(s) {
  const colour = $('l-ctx-colour').checked;
  // plus the Jezero-style ~5 m patch (fetch-ez-hires.sh) on top, loaded last
  if (colour && s.detail) return { key: (s.hires ? 'detail+hires' : 'detail') + ($('l-ez-stream').checked ? '+stream' : ''),
                                    parts: s.detail.quads.concat(s.hires ? s.hires.quads : []) };
  const file = colour && s.file_colour ? s.file_colour : s.file;
  return { key: file, parts: [{ file, w: s.w, e: s.e, s: s.s, n: s.n, px: s.px }] };
}
function dropEzLayers(s) {
  for (const l of s.layers || []) { l.imageryProvider?.destroy?.(); viewer.imageryLayers.remove(l, true); }
  s.layers = null; s.layerKey = null;
}
async function updateEzImagery() {
  // The zone textures sit under the global CTX, which covers every zoom level, so only load them when the
  // global CTX is off; and only the selected zone's, one part at a time (big textures at once stall the page)
  const on = $('l-ez-img').checked && !$('l-ctxg').checked;
  for (const s of ezSites) {
    if (s !== shownEz && !s.layers) continue;
    const d = C.Cartesian3.distance(camera.positionWC, C.Cartesian3.fromDegrees(s.lon, s.lat, 0, ell));
    const want = ezWanted(s);
    if (s.layers && (!on || d > EZ_FAR || s !== shownEz || s.layerKey !== want.key)) dropEzLayers(s);
    if (on && s === shownEz && d < EZ_NEAR && !s.layers && !s.loading) {
      s.loading = true;
      s.layers = []; s.layerKey = want.key;
      try {
        for (const part of want.parts) {
          if (s.layerKey !== want.key || s !== shownEz) break;           // superseded while loading
          const qx = (part.e - part.w) / part.px[0], qy = (part.n - part.s) / part.px[1];   // 1 px transparent border
          const prov = await C.SingleTileImageryProvider.fromUrl(`${LOCAL_DATA}${part.file}`, {
            rectangle: C.Rectangle.fromDegrees(part.w - qx, part.s - qy, part.e + qx, part.n + qy), ellipsoid: ell,
            credit: 'Exploration Zone CTX mosaics: NASA/JPL/MSSS, USGS Astrogeology' });
          const layer = new C.ImageryLayer(prov);
          viewer.imageryLayers.add(layer, viewer.imageryLayers.indexOf(ctxColourGlobalLayer || ctxGlobalLayer));
          s.layers.push(layer);
          await new Promise(r => setTimeout(r, 250));                     // spread the texture uploads out
        }
        // Then the full-resolution stream for the whole zone, on top (colour mode only)
        if (want.key.startsWith('detail') && s.layerKey === want.key && s === shownEz && $('l-ez-stream').checked) {
          const layer = new C.ImageryLayer(new ZoneStreamProvider(s));
          viewer.imageryLayers.add(layer, viewer.imageryLayers.indexOf(ctxColourGlobalLayer || ctxGlobalLayer));
          s.layers.push(layer);
        }
      } catch (e) { s.failed = true; } finally { s.loading = false; }
    }
  }
}
$('l-ez-img').onchange = updateEzImagery;
$('l-ez-stream').onchange = updateEzImagery;
// Track the camera continuously, coalesced to one imagery update per rendered frame.
let ezUpdateQueued = false;
camera.changed.addEventListener(() => {
  if (ezUpdateQueued) return;
  ezUpdateQueued = true;
  requestAnimationFrame(() => { ezUpdateQueued = false; if (shownEz || ezSites.some(s => s.layers)) updateEzImagery(); });
});
// Switching colour/grey swaps the zone texture: drop it, then load the other version
$('l-ctx-colour').addEventListener('change', () => updateEzImagery().then(updateEzImagery));
$('l-ez').onchange = () => { ezPoints.show = $('l-ez').checked; if (!$('l-ez').checked) { ezBoxEnt.show = false; ezRingEnt.show = false; } declutter(true); };
let shownEz = null;
// 100 km exploration-zone ring around the selected zone's centre, like Jezero's
const ezRingEnt = viewer.entities.add({ show: false, polyline: { positions: [], width: 2,
  material: C.Color.fromCssColorString('#ffd400'), clampToGround: true } });
function ringAround(lon, lat, km) {
  const pts = [], la = C.Math.toRadians(lat), lo = C.Math.toRadians(lon), ang = km * 1000 / R_MARS;
  for (let b = 0; b <= 360; b += 3) {
    const br = C.Math.toRadians(b);
    const la2 = Math.asin(Math.sin(la) * Math.cos(ang) + Math.cos(la) * Math.sin(ang) * Math.cos(br));
    const lo2 = lo + Math.atan2(Math.sin(br) * Math.sin(ang) * Math.cos(la), Math.cos(ang) - Math.sin(la) * Math.sin(la2));
    pts.push(C.Math.toDegrees(lo2), C.Math.toDegrees(la2));
  }
  return C.Cartesian3.fromDegreesArray(pts, ell);
}
// Zone statistics from the finest elevation loaded (463 m cells if preloaded, else the ~7 km global grid)
function zoneStats(s) {
  const n = 41;
  let lo = { z: Infinity }, hi = { z: -Infinity }, sum = 0, cnt = 0, slopeSum = 0, slopeN = 0;
  const grid = [];
  for (let r = 0; r < n; r++) {
    const row = [], lat = s.n - (s.n - s.s) * r / (n - 1);
    for (let c = 0; c < n; c++) {
      const lon = s.w + (s.e - s.w) * c / (n - 1), z = height(lon, lat);
      row.push(z); sum += z; cnt++;
      if (z < lo.z) lo = { z, lon, lat }; if (z > hi.z) hi = { z, lon, lat };
    }
    grid.push(row);
  }
  const dx = R_MARS * C.Math.toRadians((s.e - s.w) / (n - 1)) * Math.cos(C.Math.toRadians(s.lat)), dy = R_MARS * C.Math.toRadians((s.n - s.s) / (n - 1));
  for (let r = 1; r < n - 1; r++) for (let c = 1; c < n - 1; c++) {
    const gx = (grid[r][c + 1] - grid[r][c - 1]) / (2 * dx), gy = (grid[r - 1][c] - grid[r + 1][c]) / (2 * dy);
    slopeSum += Math.atan(Math.hypot(gx, gy)) * 180 / Math.PI; slopeN++;
  }
  const inside = names.filter(f => f.lon >= s.w && f.lon <= s.e && f.lat >= s.s && f.lat <= s.n);
  const types = {};
  for (const f of inside) types[f.t] = (types[f.t] || 0) + 1;
  let full = 0;
  for (let a = Math.floor(s.w); a <= Math.floor(s.e); a++) for (let b = Math.floor(s.s); b <= Math.floor(s.n); b++) if (cells.has(cellKey(a, b))) full++;
  const total = (Math.floor(s.e) - Math.floor(s.w) + 1) * (Math.floor(s.n) - Math.floor(s.s) + 1);
  return { lo, hi, mean: sum / cnt, slope: slopeSum / slopeN, spacingKm: Math.max(dx, dy) / 1000, inside, types,
           res: zoneDem.id === s.id ? `HRSC + MOLA ~${s.dem200.res_m} m${s.dem20 ? ', HiRISE DTM ~20 m where it covers' : ''}`
              : s.dem200 ? `MOLA ~${globalKm.toFixed(1)} km grid (200 m loading)`
              : full === total ? '463 m MOLA (preloaded)' : `MOLA ~${globalKm.toFixed(1)} km grid${full ? ' (463 m still loading)' : ''}` };
}
function latBand(lat) { const a = Math.abs(lat); return a < 30 ? 'Equatorial (<30Â°)' : a < 60 ? 'Mid-latitude (30â€“60Â°)' : 'High-latitude (>60Â°)'; }
async function loadZoneDem(s) {
  if (zoneDem.id === s.id || !s.dem200) return;
  const t0 = performance.now();
  try {
    toast(`Loading ${s.dem20 ? '200 m and 20 m' : '200 m'} elevation for ${s.name}â€¦`);
    const layers = [];
    for (const [d, Type, feather] of [[s.dem200, Int16Array, 0.05], [s.dem20, Float32Array, 0.02]]) {
      if (!d) continue;
      const data = await fetchGrid(`${LOCAL_DATA}${d.file}`, Type);
      if (data.length !== d.w * d.h) throw new Error(`${d.file}: size mismatch`);
      const L = { data, w: d.w, h: d.h, box: d.box, nodata: d.nodata ?? NaN, feather };
      buildMips(L);
      layers.push(L);
    }
    if (shownEz !== s) return;                                         // selection moved on
    zoneDem.id = s.id; zoneDem.layers = layers;
    refreshTerrain(true);
    toast(`Sharper terrain ready for ${s.name} (${((performance.now() - t0) / 1000).toFixed(1)} s)`, 3000);
    showEz(s.id, true);
  } catch (e) { if (shownEz === s) toast(`Couldn't load the elevation for ${s.name} (${e.message}).`, 6000); }
}
function clearZoneDem() { if (!zoneDem.layers.length) return; zoneDem.id = null; zoneDem.layers = []; refreshTerrain(true); }
// Pre-load 463 m MOLA for the whole zone on selection, so its terrain is sharp when you arrive
// (not needed when fetch-ez-dem.sh's 200 m elevation covers the zone)
async function preloadZone(s) {
  if (s.dem200) return loadZoneDem(s);
  if (!detailOn || !$('l-terrain').checked || Math.abs(s.s) > 84 || Math.abs(s.n) > 84) return;
  const i0 = Math.floor(s.w), j0 = Math.floor(s.s), nx = Math.floor(s.e) - i0 + 1, ny = Math.floor(s.n) - j0 + 1;
  let missing = 0;
  for (let a = 0; a < nx; a++) for (let b = 0; b < ny; b++) if (!cells.has(cellKey(i0 + a, j0 + b))) missing++;
  if (!missing) return;
  while (detailBusy) await new Promise(r => setTimeout(r, 500));
  detailBusy = true;
  try {
    if (shownEz === s) toast(`Loading 463 m MOLA terrain for ${s.name} (${nx} Ã— ${ny}Â°)â€¦`);
    const t0 = performance.now();
    const added = await loadCells(i0, j0, nx, ny);
    if (added) refreshTerrain(true);
    if (shownEz === s) {                                                  // only report on the zone still selected
      toast(`Sharper terrain ready for ${s.name} (${((performance.now() - t0) / 1000).toFixed(0)} s)`, 3500);
      showEz(s.id, true);                                                 // refresh the card's statistics
    }
  } catch (e) { if (shownEz === s) toast(`Couldn't load sharper terrain for ${s.name} (${e.message}).`, 6000); }
  finally { detailBusy = false; }
}
function showEz(id, statsOnly) {
  const s = ezSites.find(x => x.id === id);
  if (!s) return;
  if (statsOnly && $('ez').hidden) return;      // refreshing stats: don't re-open a card the user closed
  shownEz = s;
  const kmW = R_MARS * C.Math.toRadians(s.e - s.w) * Math.cos(C.Math.toRadians(s.lat)) / 1000, kmH = R_MARS * C.Math.toRadians(s.n - s.s) / 1000;
  const cell = detailOn && cellAt(s.lon, s.lat), z = height(s.lon, s.lat);
  const st = zoneStats(s);
  const typeList = Object.entries(st.types).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${v} ${k.toLowerCase()}`).join(', ');
  const biggest = st.inside.slice(0, 6).map(f => `${f.n.replace(/</g, '&lt;')} (${f.t.toLowerCase()}${f.d ? ', ' + Math.round(f.d) + ' km' : ''})`).join('<br>');
  $('ez-name').textContent = s.name;
  $('ez-dl').innerHTML = `
    <dt>Centre</dt><dd>${fmtLat(s.lat)}<br>${fmtLon(s.lon)}</dd>
    <dt>Extent</dt><dd>${fmtLon(s.w).replace(/\.\d+/, m => m.slice(0, 3))} â€“ ${fmtLon(s.e).replace(/\.\d+/, m => m.slice(0, 3))}<br>${
      fmtLat(s.s).replace(/\.\d+/, m => m.slice(0, 3))} â€“ ${fmtLat(s.n).replace(/\.\d+/, m => m.slice(0, 3))}<small>â‰ˆ${kmW.toFixed(0)} Ã— ${kmH.toFixed(0)} km</small></dd>
    <dt>Area</dt><dd>â‰ˆ${Math.round(kmW * kmH * s.coverage).toLocaleString('en-US')} kmÂ²<small>Imaged part of the bounding box</small></dd>
    <dt>Latitude band</dt><dd style="font-family:inherit">${latBand(s.lat)}</dd>
    <dt>From Jezero</dt><dd>${Math.round(gcKm(SITE.lon, SITE.lat, s.lon, s.lat)).toLocaleString('en-US')} km<small>Great-circle distance</small></dd>
    <div class="kicker">Terrain ${badge('src', zoneDem.id === s.id ? 'HRSC + MOLA' : 'MOLA')}</div>
    <dt>At the centre</dt><dd>${fmtM(z)}</dd>
    <dt>Range</dt><dd>${fmtM(st.lo.z)} to ${fmtM(st.hi.z)}<small>Relief ${fmtM(st.hi.z - st.lo.z)} Â· mean ${fmtM(st.mean)}</small></dd>
    <dt>Mean slope ${badge('der', 'DERIVED')}</dt><dd>${st.slope.toFixed(1)}Â°<small>Over ~${st.spacingKm.toFixed(0)} km steps; local slopes are steeper</small></dd>
    <dt>Source</dt><dd style="font-family:inherit">${st.res}<small>41 Ã— 41 samples across the zone</small></dd>
    ${s.dem20 ? `<dt>20 m elevation</dt><dd style="font-family:inherit">${s.dem20.source.replace(/, 1 m, read at 20 m$/, '')}<small>${
      Math.round(gcKm(s.dem20.box.w, (s.dem20.box.s + s.dem20.box.n) / 2, s.dem20.box.e, (s.dem20.box.s + s.dem20.box.n) / 2))} Ã— ${
      Math.round(gcKm(s.dem20.box.w, s.dem20.box.s, s.dem20.box.w, s.dem20.box.n))} km, 1 m HiRISE stereo read at 20 m, like Jezero's 20 m DTM</small></dd>` : ''}
    <div class="kicker">Named features (IAU)</div>
    <dt>Inside the zone</dt><dd style="font-family:inherit">${st.inside.length ? `${st.inside.length}: ${typeList}` : 'None named'}</dd>
    ${st.inside.length ? `<dt>Largest</dt><dd style="font-family:inherit">${biggest}</dd>` : ''}
    <div class="kicker">Imagery</div>
    <dt>CTX mosaic</dt><dd>~${s.native_m.toFixed(0)} m/px<small>USGS block-adjusted mosaic of NASA MRO CTX images</small></dd>
    <dt>Shown here</dt><dd>~${(s.detail && $('l-ctx-colour').checked ? s.detail.tex_m : s.tex_m).toFixed(0)} m/px<small>${
      s.detail && $('l-ctx-colour').checked ? `${s.detail.px[0]} Ã— ${s.detail.px[1]} px, in 4 parts, coloured with Viking` : `${s.px[0]} Ã— ${s.px[1]} px reduced level`}</small></dd>
    <dt>Coverage</dt><dd>${Math.round(s.coverage * 100)}%<small>Of the zone's bounding box</small></dd>
    ${s.hires ? `<dt>Full-resolution patch</dt><dd>~${s.hires.tex_m.toFixed(0)} m/px<small>${
      Math.round(gcKm(s.hires.w, (s.hires.s + s.hires.n) / 2, s.hires.e, (s.hires.s + s.hires.n) / 2))} Ã— ${Math.round(gcKm(s.hires.w, s.hires.s, s.hires.w, s.hires.n))} km at native CTX resolution, like Jezero's; white dashed box${
      $('l-ctx-colour').checked ? '' : '. Shown when "Colourise CTX with Viking" is on'}</small></dd>` : ''}
    ${nearestNames(s.lon, s.lat)}`;
  $('ez-link').href = s.source;
  $('ez').hidden = false;
  ezBoxEnt.polyline.positions = C.Cartesian3.fromDegreesArray([s.w, s.s, s.e, s.s, s.e, s.n, s.w, s.n, s.w, s.s], ell);
  ezBoxEnt.show = $('l-ez').checked;
  ezRingEnt.polyline.positions = ringAround(s.lon, s.lat, 100);
  if (s.hires) ezHiresEnt.polyline.positions = boxLine(s.hires);
  ezHiresEnt.show = !!s.hires && $('l-cov').checked;
  ezRingEnt.show = $('l-ez').checked && $('l-zone').checked;
  $('explore').textContent = tour.on ? 'â–  Stop Guided Tour' : `â–¶ Explore ${s.name} (Guided Tour)`;
  if (statsOnly) return;
  updateEzImagery();
  preloadZone(s);
}
function flyToEz(s) {
  showEz(s.id);
  $('sitesel').value = s.id;
  $('camsel').value = 'overview';
  siteView('overview');
}
$('ez-fly').onclick = () => shownEz && flyToEz(shownEz);
$('sitesel').onchange = e => {
  const id = e.target.value;
  if (id === 'jezero') {
    $('ez').hidden = true; ezBoxEnt.show = false; ezRingEnt.show = false; ezHiresEnt.show = false; shownEz = null; updateEzImagery();
    clearZoneDem(); toast('');
    $('explore').textContent = 'â–¶ Explore Jezero (Guided Tour)';
    $('camsel').value = 'overview'; siteView('overview');
  }
  else flyToEz(ezSites.find(s => s.id === id));
};

// ---------- Place names ----------
// IAU/USGS Gazetteer (fetch-names.sh). Each name shows once the camera is within ~12x its feature's
// diameter (120 km minimum). Jezero is skipped: the site marker already labels it.
await loadNames(ezSites);
placeNames(placeSites, height);
$('l-names').onchange = () => { nameLabels.show = $('l-names').checked; declutter(true); };
let lastDeclutter = 0;
function declutter(force) { declutterNames(ezSites, force, height); }
scene.postRender.addEventListener(() => {
  const now = performance.now();
  if (now - lastDeclutter > 120) { lastDeclutter = now; declutter(); }
});

// ---------- Terrain inspector ----------
let inspected = null;
function inspect(lon, lat) {
  inspected = { lon, lat };
  pickEnt.position = C.Cartesian3.fromDegrees(lon, lat, 0, ell);
  pickEnt.show = true;
  const inDem = dem && inBox(BOX, lon, lat), inCtx = inBox(CTX, lon, lat);
  const feathered = inDem && featherWeight(lon, lat) < 1;
  const cell = !inDem && detailOn && cellAt(lon, lat);
  const dz = dtm && dtmOn && inBox(dtm.box, lon, lat) ? sampleDtm(lon, lat) : NaN, inDtm = dz === dz;
  const toward = globalDem ? 'the global MOLA grid' : 'the placeholder';
  const elev = inDtm
    ? `${fmtM(dz)}<small>CTX DTM, bilinear between 20 m posts (Mars 2020 product from MRO CTX stereo). Tied to MOLA.</small>`
    : cell
    ? `${fmtM(sampleCell(cell, lon, lat))}<small>MOLA 463 m, loaded on demand from the USGS global DEM. Relative to the MOLA areoid.</small>`
    : inDem
    ? `${fmtM(sampleDem(lon, lat))}<small>MOLA crop, bilinear between 463 m posts. Relative to the MOLA areoid.${
        feathered ? ` In the 5 km edge band: the 3D surface here is blended toward ${toward}; this value is the crop's.` : ''}</small>`
    : globalDem
      ? `${fmtM(sampleGlobal(lon, lat))}<small>Global MOLA grid, bilinear between ~${globalKm.toFixed(1)} km posts. Coarse: local relief is smoothed out. Relative to the MOLA areoid.</small>`
      : `—<small>No DEM data here. The surface shown is a flat placeholder.</small>`;
  const sources = [inDtm && 'CTX DTM 20 m', inDem && 'MOLA 463 m (Jezero crop)', cell && 'MOLA 463 m (loaded on demand)',
                   !inDem && !cell && globalDem && `MOLA ~${globalKm.toFixed(1)} km`,
                   inCtx && ctxLayer && 'CTX 6 m', 'Viking colour (Trek)'].filter(Boolean);
  $('insp-dl').innerHTML = `
    <dt>Latitude</dt><dd>${fmtLat(lat)}</dd>
    <dt>Longitude</dt><dd>${fmtLon(lon)}</dd>
    <dt>Elevation ${inDtm ? badge('src', 'CTX') : inDem || globalDem ? badge('src', 'MOLA') : ''}</dt><dd>${elev}</dd>
    <dt>From marker</dt><dd>${fmtDist(surfaceDist(SITE.lon, SITE.lat, lon, lat))}<small>Surface distance on the Mars ellipsoid</small></dd>
    ${terrainStats(lon, lat, inDem, cell, inDtm)}
    ${nearestNames(lon, lat)}
    <dt>Data here</dt><dd>${sources.join(' · ')}</dd>`;
  $('insp').hidden = false;
}

// Slope and local relief from the finest elevation source at the point (no feathering: real values)
function terrainStats(lon, lat, inDem, cell, inDtm) {
  const src = inDtm ? (x, y) => { const v = sampleDtm(x, y); return v === v ? v : sampleDem(x, y); }
            : inDem ? (x, y) => sampleDem(x, y) : cell ? (x, y) => sampleCell(cell, x, y)
            : globalDem ? (x, y) => sampleGlobal(x, y) : null;
  if (!src) return '';
  const res = inDtm ? 20 : inDem || cell ? 463 : globalKm * 1000;
  const dLat = res / R_MARS * 180 / Math.PI, dLon = dLat / Math.max(Math.cos(lat * Math.PI / 180), 0.05);
  const gx = (src(lon + dLon, lat) - src(lon - dLon, lat)) / (2 * res);
  const gy = (src(lon, lat + dLat) - src(lon, lat - dLat)) / (2 * res);
  const slope = Math.atan(Math.hypot(gx, gy)) * 180 / Math.PI;
  const rr = Math.max(5000, 2 * res), kLat = rr / R_MARS * 180 / Math.PI, kLon = kLat / Math.max(Math.cos(lat * Math.PI / 180), 0.05);
  let lo = Infinity, hi = -Infinity;
  for (let a = -4; a <= 4; a++) for (let b = -4; b <= 4; b++) {
    const v = src(lon + kLon * a / 4, lat + kLat * b / 4); if (v < lo) lo = v; if (v > hi) hi = v;
  }
  return `<dt>Slope ${badge('der', 'DERIVED')}</dt><dd>${slope.toFixed(1)}°<small>Over a ${fmtDist(2 * res)} baseline.${
            res > 1000 ? ' Coarse grid: real slopes are steeper.' : ''}</small></dd>
    <dt>Local relief</dt><dd>${fmtM(hi - lo)}<small>Range ${fmtM(lo)} to ${fmtM(hi)} within ${fmtDist(rr)}</small></dd>`;
}

const handler = new C.ScreenSpaceEventHandler(scene.canvas);
handler.setInputAction(e => {
  const picked = scene.pick(e.position);
  if (picked?.id === siteEnt) { $('site').hidden = false; return; }
  if (picked?.id?.featureIdx !== undefined) { showFeature(picked.id.featureIdx); return; }
  if (picked?.id?.ezId !== undefined) { showEz(picked.id.ezId); return; }
  if (toolMode === 'pan') return;
  const p = pickDeg(e.position);
  if (!p) return;
  inspect(p.lon, p.lat);
  if (toolMode === 'fly') flyToPoint(p.lon, p.lat);
}, C.ScreenSpaceEventType.LEFT_CLICK);
// Double-click anywhere on Mars flies there, in every tool mode; each double-click goes closer
handler.setInputAction(e => {
  if (toolMode === 'fly') return;   // its single clicks already fly
  const p = pickDeg(e.position);
  if (!p) return;
  inspect(p.lon, p.lat);
  flyToPoint(p.lon, p.lat);
  $('hint').hidden = true;
}, C.ScreenSpaceEventType.LEFT_DOUBLE_CLICK);
handler.setInputAction(e => {
  const hov = scene.pick(e.endPosition)?.id;
  scene.canvas.style.cursor = hov === siteEnt || hov?.featureIdx !== undefined || hov?.ezId !== undefined ? 'pointer'
    : toolMode === 'inspect' ? 'crosshair' : toolMode === 'fly' ? 'zoom-in' : '';
}, C.ScreenSpaceEventType.MOUSE_MOVE);
document.querySelectorAll('[data-close]').forEach(b => b.onclick = () => {
  $(b.dataset.close).hidden = true;
  if (b.dataset.close === 'insp') pickEnt.show = false;
});


// ---------- Map tools ----------
// Inspect: a click opens the inspector. Fly to: a click inspects and flies there. Navigate: clicks only
// move the map. The site marker opens its panel in every mode; double-click flies in every mode.
let toolMode = 'inspect';
function setTool(mode) {
  toolMode = mode;
  $('tool-pan').classList.toggle('on', mode === 'pan');
  $('tool-insp').classList.toggle('on', mode === 'inspect');
  $('tool-fly').classList.toggle('on', mode === 'fly');
}
$('tool-pan').onclick = () => setTool('pan');
$('tool-insp').onclick = () => setTool('inspect');
$('tool-fly').onclick = () => setTool('fly');

// Map type: Imagery = real imagery (CTX on, Jezero elevation colours off); Elevation = the reverse.
// The button reflects the elevation-colour layer.
function syncMapType() {
  const elev = $('l-elev').checked;
  $('mt-elev').classList.toggle('on', elev);
  $('mt-img').classList.toggle('on', !elev);
}
for (const id of ['l-ctx', 'l-elev']) $(id).addEventListener('change', syncMapType);
$('mt-elev').onclick = () => { setLayer('l-elev', true); syncMapType(); };
$('mt-img').onclick = () => { setLayer('l-elev', false); syncMapType(); };
if ($('l-ctx').disabled) $('mt-img').disabled = true;

$('fs-btn').onclick = () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else $('mapwrap').requestFullscreen?.();
};

// ---------- Camera ----------
function syncMode() { $('mode').value = scene.mode === C.SceneMode.SCENE2D ? '2d' : '3d'; }
scene.morphComplete.addEventListener(syncMode);
function ensure3D() {
  if (scene.mode === C.SceneMode.SCENE3D) return Promise.resolve();
  return new Promise(res => {
    const off = scene.morphComplete.addEventListener(() => { off(); res(); });
    scene.morphTo3D(1.0);
  });
}
function fly(v, duration = 2.5) {
  return new Promise(res => {
    const dest = C.Cartesian3.fromDegrees(v.lon, v.lat, v.h, ell);
    if (scene.mode === C.SceneMode.SCENE2D) {
      camera.flyTo({ destination: dest, duration, complete: res, cancel: res });
    } else {
      camera.flyTo({ destination: dest, duration, complete: res, cancel: res,
        orientation: { heading: C.Math.toRadians(v.heading || 0), pitch: C.Math.toRadians(v.pitch ?? -90), roll: 0 } });
    }
  });
}
// Orbit-style flight that keeps a terrain point centred, whatever the exaggeration
function flyAim(a, duration = 3) {
  return new Promise(res => {
    const h = $('l-terrain').checked ? height(a.lon, a.lat) * scene.verticalExaggeration : 0;
    const target = C.Cartesian3.fromDegrees(a.lon, a.lat, h, ell);
    camera.flyToBoundingSphere(new C.BoundingSphere(target, 0), {
      offset: new C.HeadingPitchRange(C.Math.toRadians(a.heading), C.Math.toRadians(a.pitch), a.range),
      duration, complete: res, cancel: res });
  });
}
// Fly to any point on Mars, centred on the surface there. From far away it goes about a third of the
// way in, so repeated double-clicks keep zooming, like a web map.
function flyToPoint(lon, lat) {
  stopTour(); stopOrbit();
  const clamp = (x, a, b) => Math.min(Math.max(x, a), b);
  if (scene.mode === C.SceneMode.SCENE2D) {
    const h = camera.positionCartographic.height;
    return fly({ lon, lat, h: clamp(h * 0.35, 3000, 2e7) }, 1.6);
  }
  const hs = $('l-terrain').checked ? height(lon, lat) * scene.verticalExaggeration : 0;
  const d = C.Cartesian3.distance(camera.positionWC, C.Cartesian3.fromDegrees(lon, lat, hs, ell));
  const range = clamp(d * 0.35, 2500, 4e6);
  const pitch = range > 1.5e6 ? -90 : range > 3e5 ? -60 : -40;
  return flyAim({ lon, lat, range, heading: C.Math.toDegrees(camera.heading), pitch }, 2);
}

// Orbit: circle the camera around a surface point until the user touches the map
let orbit = null;
function startOrbit(lon, lat) {
  stopTour(); stopOrbit(); camera.cancelFlight();
  ensure3D().then(() => {
    const hs = $('l-terrain').checked ? height(lon, lat) * scene.verticalExaggeration : 0;
    const target = C.Cartesian3.fromDegrees(lon, lat, hs, ell);
    const range = Math.min(Math.max(C.Cartesian3.distance(camera.positionWC, target), 4000), 2e6);
    orbit = { target, range, heading: camera.heading, pitch: Math.min(camera.pitch, C.Math.toRadians(-20)) };
    $('insp-orbit').classList.add('on'); $('insp-orbit').textContent = 'Stop orbit';
  });
}
function stopOrbit() {
  if (!orbit) return;
  orbit = null;
  camera.lookAtTransform(C.Matrix4.IDENTITY);
  $('insp-orbit').classList.remove('on'); $('insp-orbit').textContent = 'Orbit this point';
}
let lastOrbitT = 0;
scene.preUpdate.addEventListener((_, time) => {
  const now = performance.now();
  if (orbit) {
    orbit.heading += 0.00035 * Math.min(now - lastOrbitT, 50);   // ~20Â°/s
    camera.lookAt(orbit.target, new C.HeadingPitchRange(orbit.heading, orbit.pitch, orbit.range));
  }
  lastOrbitT = now;
});
for (const ev of ['pointerdown', 'wheel']) scene.canvas.addEventListener(ev, stopOrbit, { capture: true });
$('insp-fly').onclick = () => inspected && flyToPoint(inspected.lon, inspected.lat);
$('insp-orbit').onclick = () => orbit ? stopOrbit() : inspected && startOrbit(inspected.lon, inspected.lat);

// Controls hint: shown at start, hidden after the first double-click or its Ã—; "?" brings it back
$('hint-x').onclick = () => { $('hint').hidden = true; };
$('help-btn').onclick = () => { $('hint').hidden = !$('hint').hidden; };

const VIEW_JEZERO = { lon: SITE.lon, lat: SITE.lat - 1.25, h: 45000, heading: 0, pitch: -30 };
const VIEW_JEZERO_2D = { lon: SITE.lon, lat: SITE.lat, h: 160000 };
const VIEW_GLOBE = { lon: SITE.lon, lat: SITE.lat, h: 12e6, pitch: -90 };
const goJezero = () => fly(scene.mode === C.SceneMode.SCENE2D ? VIEW_JEZERO_2D : VIEW_JEZERO);
// Camera presets for whichever site is selected under View â†’ Site (Jezero or an Exploration Zone).
// Distances scale with the site's size, so each preset frames the site the same way.
function currentSite() {
  const id = $('sitesel').value;
  const s = id !== 'jezero' && ezSites.find(x => x.id === id);
  if (!s) return { lon: SITE.lon, lat: SITE.lat, km: 60 };
  return { lon: s.lon, lat: s.lat, km: Math.max((s.e - s.w) * Math.cos(C.Math.toRadians(s.lat)), s.n - s.s) * Math.PI / 180 * R_MARS / 1000 };
}
const SITE_VIEWS = {
  overview: { range: 1.6, pitch: -40 },   // tilted, whole site in view
  topdown:  { range: 1.9, pitch: -90 },   // map-like, straight down
  low:      { range: 0.9, pitch: -12 },   // near the horizon, relief stands out
  orbit:    { range: 1.3, pitch: -30 },   // then circle around the centre
};
async function siteView(kind) {
  stopTour(); stopOrbit();
  const s = currentSite();
  if (kind === 'globe') return fly({ lon: s.lon, lat: s.lat, h: 12e6, pitch: -90 });
  const v = SITE_VIEWS[kind] || SITE_VIEWS.overview;
  if (scene.mode === C.SceneMode.SCENE2D) return fly({ lon: s.lon, lat: s.lat, h: s.km * 1000 * v.range * 1.6 });
  await ensure3D();
  await flyAim({ lon: s.lon, lat: s.lat, range: s.km * 1000 * v.range, heading: 0, pitch: v.pitch }, 2.5);
  if (kind === 'orbit' && $('camsel').value === 'orbit') startOrbit(s.lon, s.lat);
}
$('camsel').onchange = e => siteView(e.target.value);
$('mode').onchange = e => {
  stopTour();
  if (e.target.value === '2d') { if (scene.mode !== C.SceneMode.SCENE2D) scene.morphTo2D(1.0); }
  else ensure3D();
};
// Reset: the selected site's overview, north up, 3D
$('b-reset').onclick = () => { $('camsel').value = 'overview'; siteView('overview'); };

// Zoom by a fraction of the distance to whatever is at the view centre
function zoomBy(f) {
  const w = scene.canvas.clientWidth, h = scene.canvas.clientHeight;
  const centre = pickCartesian(new C.Cartesian2(w / 2, h / 2));
  const d = centre ? C.Cartesian3.distance(camera.positionWC, centre)
                   : C.Cartographic.fromCartesian(camera.positionWC, ell)?.height || 1e6;
  f > 0 ? camera.zoomIn(d * f) : camera.zoomOut(d * -f);
}
$('zoom-in').onclick = () => zoomBy(0.5);
$('zoom-out').onclick = () => zoomBy(-1);

// ---------- Exaggeration ----------
function setExag(v) {
  scene.verticalExaggeration = v;
  placeNames();
  $('ex').value = v;
  $('exv').textContent = `${(+v).toFixed(1)}Ã—`;
}
$('ex').oninput = e => setExag(+e.target.value);
$('ex-true').onclick = () => setExag(1);

// ---------- Compass and scale ----------
const needle = $('needle');
$('compass').onclick = () => {
  const centre = pickCartesian(new C.Cartesian2(scene.canvas.clientWidth / 2, scene.canvas.clientHeight / 2));
  if (scene.mode === C.SceneMode.SCENE3D && centre) {
    const range = C.Cartesian3.distance(camera.positionWC, centre);
    camera.flyToBoundingSphere(new C.BoundingSphere(centre, 0),
      { offset: new C.HeadingPitchRange(0, camera.pitch, range), duration: 0.8 });
  } else {
    camera.setView({ orientation: { heading: 0, pitch: camera.pitch, roll: 0 } });
  }
};
function niceBelow(x) {
  const p = 10 ** Math.floor(Math.log10(x));
  for (const m of [5, 2, 1]) if (m * p <= x) return m * p;
  return p;
}
let lastScale = 0;
scene.postRender.addEventListener(() => {
  needle.style.transform = `rotate(${-C.Math.toDegrees(camera.heading)}deg)`;
  const now = performance.now();
  if (now - lastScale < 200) return;
  lastScale = now;
  const w = scene.canvas.clientWidth, h = scene.canvas.clientHeight;
  const a = pickDeg(new C.Cartesian2(w / 2 - 50, h / 2)), b = pickDeg(new C.Cartesian2(w / 2 + 50, h / 2));
  if (!a || !b) { $('scale').hidden = true; return; }
  const mPerPx = surfaceDist(a.lon, a.lat, b.lon, b.lat) / 100;
  if (!(mPerPx > 0)) { $('scale').hidden = true; return; }
  const nice = niceBelow(mPerPx * 90);
  $('scalebar').style.width = `${nice / mPerPx}px`;
  $('scale-label').textContent = nice >= 1000 ? `${nice / 1000} km` : `${nice} m`;
  $('scale').hidden = false;
});

// ---------- Lat/lon grid ----------
function drawGrid() { drawGridOverlay(labelRects, rectsOverlap, height); }
$('l-grid').onchange = drawGrid;

// ---------- Sharper terrain on demand ----------
const toast = (msg, ms) => {
  $('toast').textContent = msg; $('toast').hidden = !msg;
  clearTimeout(toast.t); if (msg && ms) toast.t = setTimeout(() => { $('toast').hidden = true; }, ms);
};
function maybeLoadDetail() { return maybeLoadDetailModule(viewer, () => refreshTerrain()); }
camera.moveEnd.addEventListener(() => { drawGrid(); maybeLoadDetail(); updateEzImagery(); });

$('feat-fly').onclick = () => {
  const f = shownFeature;
  if (!f) return;
  stopTour(); stopOrbit();
  ensure3D().then(() => flyAim({ lon: f.lon, lat: f.lat, heading: C.Math.toDegrees(camera.heading),
    range: Math.min(Math.max((f.d || 20) * 2200, 6000), 4e6), pitch: f.d > 700 ? -90 : -50 }, 2.2));
};

// ---------- Explore Jezero ----------
const JEZERO_STEPS = [
  { title: 'Jezero crater in context', aim: { lon: 77.6, lat: 18.4, range: 110000, heading: 0, pitch: -35 },
    layers: { 'l-elev': true },
    text: `An impact crater 47.5 km across (IAU gazetteer) on the western edge of Isidis Planitia. Relief comes from the MOLA
           463 m DEM (NASA PDS), drawn with vertical exaggeration; on the crop, colours encode elevation.` },
  { title: 'Crater floor and rim', aim: { lon: 77.6, lat: 18.4, range: 42000, heading: 315, pitch: -18 },
    layers: { 'l-elev': true },
    text: `Looking north-west across the floor. In this 1Â° crop, MOLA elevations run from ${fmtM(min)} to
           ${fmtM(max)} relative to the areoid. Shading is a hillshade derived from the same DEM.` },
  { title: 'Western delta in CTX imagery', aim: { lon: 77.40, lat: 18.50, range: 20000, heading: 270, pitch: -35 },
    layers: { 'l-elev': false, 'l-ctx': true },
    text: `The fan-shaped delta deposit on the crater's western side, seen in CTX 6 m imagery (MRO, mosaic by USGS
           for Mars 2020), colourised with Viking unless you switch that off. The relief under it is 463 m MOLA, so the delta's form here comes from the image, not the terrain.` },
  { title: 'Perseverance landing area', aim: { lon: LANDING.lon, lat: LANDING.lat, range: 12000, heading: 0, pitch: -50 },
    layers: { 'l-elev': false, 'l-ctx': true }, landing: true,
    text: `NASA's Perseverance rover landed near ${LANDING.lat.toFixed(2)}Â° N, ${LANDING.lon.toFixed(2)}Â° E on
           18 February 2021 (NASA-reported, rounded). At 6 m/px, CTX shows the terrain; rover-scale detail would need HiRISE.` },
  { title: 'Exploration zone and data coverage', aim: { lon: 77.6, lat: 18.4, range: 450000, heading: 0, pitch: -90 },
    layers: { 'l-zone': true, 'l-cov': true },
    text: `Yellow: the 100 km exploration zone. Blue: the MOLA DEM crop (â‰ˆ${demEW.toFixed(0)} Ã— ${demNS.toFixed(0)} km).
           White dashed: the CTX footprint (â‰ˆ${ctxEW.toFixed(0)} Ã— ${ctxNS.toFixed(0)} km). Beyond the crop, relief is the coarse ~7 km global MOLA grid.` },
];
const DWELL = 7000;
const tour = { on: false, i: 0, playing: true, timer: 0, saved: null, token: 0 };
// Tour steps for a zone, generated from its own terrain and names
function zoneSteps(s) {
  const st = zoneStats(s);
  const km = Math.max((s.e - s.w) * Math.cos(C.Math.toRadians(s.lat)), s.n - s.s) * Math.PI / 180 * R_MARS / 1000;
  const near = (lon, lat) => { let best = null, bd = Infinity; for (const f of names) { const d = gcKm(lon, lat, f.lon, f.lat); if (d < bd) { bd = d; best = f; } } return best ? `${best.n} (${best.t.toLowerCase()}), ${Math.round(bd)} km away` : 'no named feature nearby'; };
  return [
    { title: `${s.name}: overview`, aim: { lon: s.lon, lat: s.lat, range: km * 1600, heading: 0, pitch: -40 },
      text: `A NASA candidate human Exploration Zone, about ${Math.round(km)} km across, centred at ${fmtLat(s.lat)}, ${fmtLon(s.lon)}.
             MOLA elevations here run from ${fmtM(st.lo.z)} to ${fmtM(st.hi.z)}. ${st.inside.length} IAU-named features lie inside.` },
    { title: 'Zone centre', aim: { lon: s.lon, lat: s.lat, range: km * 400, heading: 30, pitch: -45 },
      text: `The centre sits at ${fmtM(height(s.lon, s.lat))}. Nearest named feature: ${near(s.lon, s.lat)}.` },
    ...(s.hires ? [{ title: 'Full-resolution close-up', aim: { lon: (s.hires.w + s.hires.e) / 2, lat: (s.hires.s + s.hires.n) / 2, range: 26000, heading: 20, pitch: -35 },
      text: `Inside the white dashed box, CTX at its native ~${s.hires.tex_m.toFixed(0)} m/px, as at Jezero. Nearest named feature: ${near((s.hires.w + s.hires.e) / 2, (s.hires.s + s.hires.n) / 2)}.` }] : []),
    { title: 'Lowest point sampled', aim: { lon: st.lo.lon, lat: st.lo.lat, range: km * 300, heading: 0, pitch: -35 },
      text: `${fmtM(st.lo.z)} at ${fmtLat(st.lo.lat)}, ${fmtLon(st.lo.lon)} (41 Ã— 41 MOLA samples across the zone). Nearest named feature: ${near(st.lo.lon, st.lo.lat)}.` },
    { title: 'Highest point sampled', aim: { lon: st.hi.lon, lat: st.hi.lat, range: km * 300, heading: 180, pitch: -35 },
      text: `${fmtM(st.hi.z)} at ${fmtLat(st.hi.lat)}, ${fmtLon(st.hi.lon)}: ${fmtM(st.hi.z - st.lo.z)} above the lowest point. Nearest named feature: ${near(st.hi.lon, st.hi.lat)}.` },
    { title: 'Footprint and exploration range', aim: { lon: s.lon, lat: s.lat, range: km * 2200, heading: 0, pitch: -90 },
      text: `Dashed cyan: the zone's imaged footprint. Yellow: a 100 km radius around its centre, the exploration range used for Jezero.${s.hires ? ' Dashed white: the ~5 m full-resolution patch.' : ''}` },
  ];
}
let STEPS = JEZERO_STEPS;
$('t-dots').innerHTML = STEPS.map(() => '<i></i>').join('');

async function showStep(i) {
  clearTimeout(tour.timer);
  tour.i = (i + STEPS.length) % STEPS.length;
  const s = STEPS[tour.i], token = ++tour.token;
  $('t-step').textContent = `VIEWPOINT ${tour.i + 1} / ${STEPS.length}`;
  $('t-title').textContent = s.title;
  $('t-text').textContent = s.text.replace(/\s+/g, ' ');
  [...$('t-dots').children].forEach((d, k) => d.classList.toggle('on', k === tour.i));
  for (const [id, on] of Object.entries(s.layers || {})) setLayer(id, on);
  syncMapType();
  landingEnt.show = !!s.landing;
  await ensure3D();
  await flyAim(s.aim, 3);
  if (tour.on && tour.playing && token === tour.token) tour.timer = setTimeout(() => showStep(tour.i + 1), DWELL);
}
function startTour() {
  if (tour.on) return;
  stopOrbit();
  STEPS = shownEz ? zoneSteps(shownEz) : JEZERO_STEPS;
  $('t-dots').innerHTML = STEPS.map(() => '<i></i>').join('');
  $('hint').hidden = true;
  tour.on = true; tour.playing = true;
  tour.saved = ['l-terrain', 'l-viking', 'l-themis', 'l-ctxg', 'l-elev', 'l-ctx', 'l-ctx-colour', 'l-cov', 'l-zone'].map(id => [id, $(id).checked]);
  $('t-play').textContent = 'âšâš'; $('t-play').setAttribute('aria-label', 'Pause');
  $('tour').hidden = false;
  $('explore').textContent = 'â–  Stop Guided Tour';
  showStep(0);
}
function stopTour() {
  if (!tour.on) return;
  tour.on = false; tour.token++;
  clearTimeout(tour.timer);
  camera.cancelFlight();
  landingEnt.show = false;
  for (const [id, on] of tour.saved) setLayer(id, on);
  syncMapType();
  $('tour').hidden = true;
  $('explore').textContent = `â–¶ Explore ${shownEz ? shownEz.name : 'Jezero'} (Guided Tour)`;
}
$('explore').onclick = () => tour.on ? stopTour() : startTour();
$('t-exit').onclick = stopTour;
$('t-next').onclick = () => showStep(tour.i + 1);
$('t-prev').onclick = () => showStep(tour.i - 1);
$('t-play').onclick = () => {
  tour.playing = !tour.playing;
  $('t-play').textContent = tour.playing ? 'âšâš' : 'â–¶ï¸Ž';
  $('t-play').setAttribute('aria-label', tour.playing ? 'Pause' : 'Play');
  clearTimeout(tour.timer);
  if (tour.playing) tour.timer = setTimeout(() => showStep(tour.i + 1), DWELL / 2);
};

// ---------- Go to coordinates ----------
const search = $('search');
$('search-btn').onclick = () => { search.hidden = !search.hidden; if (!search.hidden) search.focus(); };
search.addEventListener('keydown', async e => {
  if (e.key === 'Escape') { search.hidden = true; return; }
  if (e.key !== 'Enter') return;
  const m = search.value.match(/(-?\d+(?:\.\d+)?)\s*Â°?\s*[NS]?\s*[,\s]\s*(-?\d+(?:\.\d+)?)/i);
  const lat = m && +m[1], lon = m && +m[2];
  if (!m || Math.abs(lat) > 90 || Math.abs(lon) > 360) {
    search.classList.add('bad'); search.value = ''; search.placeholder = 'Use "lat, lon" in degrees, e.g. 18.44, 77.45';
    return;
  }
  search.classList.remove('bad');
  stopTour(); stopOrbit();
  await ensure3D();
  flyAim({ lon, lat, range: 30000, heading: 0, pitch: -45 }, 2.5);
  inspect(lon, lat);
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') stopTour(); });

// ---------- Start ----------
camera.setView({ destination: C.Cartesian3.fromDegrees(SITE.lon, SITE.lat, 12e6, ell) });
syncMode();
syncMapType();
drawGrid();
setTimeout(() => { if (!tour.on) goJezero(); }, 1500);
status(`MOLA ${dem ? `${dem.w}Ã—${dem.h}` : 'missing'} Â· names ${names.length} Â· global ${globalDem ? `${globalDem.w}Ã—${globalDem.h}` : 'missing'} Â· CTX ${ctxLayer ? `${CTX_PX.w}Ã—${CTX_PX.h}` : 'missing'} Â· Cesium ${C.VERSION}`);
if (!globalDem) $('terrain-meta').textContent =
  '3D relief for the Jezero crop only (463 m/px). Global grid not found: run fetch-mola-global.sh. Elsewhere the globe is a flat placeholder.';
window.smoke = { viewer, dem: dem ? { min, max, mean } : null, inspect, startTour, stopTour, showStep, tour, setTool, ezSites, updateEzImagery };

