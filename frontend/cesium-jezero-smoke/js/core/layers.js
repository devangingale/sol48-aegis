import {
  TREK_VIKING, TREK_THEMIS, ESRI_CTX, CTX_URL, CTX_COLOUR_URL,
  CTX_PX, CTX, BOX, SITE, R_MARS
} from '../config.js';
import { viewer, scene, camera, ell, $, inBox } from './viewer.js';
import { height, dem, hs, min, max, featherWeight } from './terrain.js';

const C = window.Cesium;

// 1. Viking base global layer
export const vikingProvider = new C.UrlTemplateImageryProvider({
  url: `${TREK_VIKING}/{z}/{reverseY}/{x}.jpg`,
  tilingScheme: new C.GeographicTilingScheme({ ellipsoid: ell }),
  rectangle: new C.GeographicTilingScheme({ ellipsoid: ell }).rectangle,
  minimumLevel: 0,
  maximumLevel: 7,
  hasAlphaChannel: false,
  ellipsoid: ell,
  credit: 'Viking MDIM 2.1: NASA/JPL/USGS via NASA Mars Trek',
});
export const vikingLayer = viewer.imageryLayers.addImageryProvider(vikingProvider);

// 2. THEMIS 100 m daytime IR layer
export const themisProvider = new C.UrlTemplateImageryProvider({
  url: `${TREK_THEMIS}/{z}/{reverseY}/{x}.png`,
  tilingScheme: new C.GeographicTilingScheme({ ellipsoid: ell }),
  rectangle: new C.GeographicTilingScheme({ ellipsoid: ell }).rectangle,
  minimumLevel: 0,
  maximumLevel: 9,
  hasAlphaChannel: true,
  ellipsoid: ell,
  credit: 'THEMIS Day IR: NASA/JPL/ASU via NASA Mars Trek',
});
export const themisLayer = viewer.imageryLayers.addImageryProvider(themisProvider);
themisLayer.alpha = 0.7;
themisLayer.minimumTerrainLevel = 5;

// 3. Jezero elevation + hillshade drape canvas
export let elevLayer = null;
const STOPS = [
  [0, [30, 60, 150]], [0.15, [40, 110, 180]], [0.3, [60, 170, 150]],
  [0.45, [130, 190, 90]], [0.6, [210, 185, 60]],
  [0.8, [230, 110, 30]], [1, [200, 40, 40]]
];

export function ramp(t) {
  for (let k = 1; k < STOPS.length; k++) {
    if (t <= STOPS[k][0]) {
      const [t0, a] = STOPS[k - 1], [t1, b] = STOPS[k], u = (t - t0) / (t1 - t0);
      return a.map((c, i) => c + (b[i] - c) * u);
    }
  }
  return STOPS[STOPS.length - 1][1];
}

export function initElevLayer() {
  if (dem && hs) {
    const cv = document.createElement('canvas');
    cv.width = dem.w + 2;
    cv.height = dem.h + 2;
    const ctx = cv.getContext('2d');
    const img = ctx.createImageData(dem.w, dem.h);
    for (let k = 0; k < dem.data.length; k++) {
      const rgb = ramp((dem.data[k] - min) / (max - min));
      const shade = Math.min(1.25, 0.25 + hs.data[k] / 255);
      for (let c = 0; c < 3; c++) img.data[4 * k + c] = Math.min(255, rgb[c] * shade);
      const i = k % dem.w, j = Math.floor(k / dem.w);
      const lon = BOX.w + (i + 0.5) * (BOX.e - BOX.w) / dem.w;
      const lat = BOX.n - (j + 0.5) * (BOX.n - BOX.s) / dem.h;
      img.data[4 * k + 3] = Math.round(255 * featherWeight(lon, lat));
    }
    ctx.putImageData(img, 1, 1);
    const px = (BOX.e - BOX.w) / dem.w, py = (BOX.n - BOX.s) / dem.h;
    elevLayer = viewer.imageryLayers.addImageryProvider(new C.SingleTileImageryProvider({
      url: cv.toDataURL(),
      rectangle: C.Rectangle.fromDegrees(BOX.w - px, BOX.s - py, BOX.e + px, BOX.n + py),
      tileWidth: cv.width,
      tileHeight: cv.height,
      ellipsoid: ell,
    }));
  } else {
    console.info('[smoke] Jezero elevation drape skipped (POC DEM missing)');
    if ($('l-elev')) {
      $('l-elev').checked = false;
      $('l-elev').disabled = true;
      $('l-elev').parentElement?.classList.add('disabled');
    }
  }
}

// 4. Jezero CTX local drapes
export const ctxRect = (() => {
  const qx = (CTX.e - CTX.w) / CTX_PX.w, qy = (CTX.n - CTX.s) / CTX_PX.h;
  return C.Rectangle.fromDegrees(CTX.w - qx, CTX.s - qy, CTX.e + qx, CTX.n + qy);
})();

export async function addCtx(url, credit) {
  try {
    const res = await fetch(url);
    if (!res.ok) {
      console.info(`[smoke] Optional local raster not found (${url}): HTTP ${res.status}`);
      return null;
    }
    const blob = await res.blob();
    const blobUrl = URL.createObjectURL(blob);
    const provider = await C.SingleTileImageryProvider.fromUrl(blobUrl, {
      rectangle: ctxRect,
      ellipsoid: ell,
      credit
    });
    return viewer.imageryLayers.addImageryProvider(provider);
  } catch (e) {
    console.info(`[smoke] Optional local raster not loaded (${url}):`, e.message);
    return null;
  }
}

export let ctxGreyLayer = null;
export let ctxColourLayer = null;
export let ctxLayer = null;

export async function initJezeroCtx() {
  ctxGreyLayer = await addCtx(CTX_URL, 'CTX: NASA/JPL/MSSS, mosaic USGS Astrogeology');
  ctxColourLayer = await addCtx(CTX_COLOUR_URL, 'CTX: NASA/JPL/MSSS, mosaic USGS Astrogeology; colourised with Viking MDIM 2.1 (NASA/USGS)');
  ctxLayer = ctxGreyLayer || ctxColourLayer;
  if (!ctxLayer) {
    const meta = $('ctx-meta');
    if (meta) meta.textContent = 'Not found. Run fetch-ctx.sh to download it.';
    if ($('l-ctx')) {
      $('l-ctx').checked = false;
      $('l-ctx').disabled = true;
      $('row-ctx')?.classList.add('disabled');
    }
  }
}

export function applyCtx() {
  const on = $('l-ctx')?.checked, colour = $('l-ctx-colour')?.checked && !!ctxColourLayer;
  if (ctxColourLayer) ctxColourLayer.show = on && colour;
  if (ctxGreyLayer) ctxGreyLayer.show = on && (!colour || !ctxColourLayer);
}

// 5. Lazy Global Esri CTX layers (Bug #6)
export let ctxGlobalLayer = null;
export let ctxColourGlobalLayer = null;

let ctxWorkers = null;
const ctxPending = new Map();
let ctxNextId = 0;
let ctxInFlight = 0;
const CTX_MAX_IN_FLIGHT = 16;
const emptyTile = () => {
  const e = new OffscreenCanvas(1, 1);
  e.getContext('2d');
  return e.transferToImageBitmap();
};

function getCtxWorkers() {
  if (!ctxWorkers) {
    const workerUrl = new URL('../../workers/ctx-worker.js', import.meta.url).href;
    ctxWorkers = [new Worker(workerUrl), new Worker(workerUrl)];
    for (const w of ctxWorkers) {
      w.onmessage = ({ data: { id, bmp } }) => {
        ctxPending.get(id)?.(bmp);
        ctxPending.delete(id);
      };
    }
  }
  return ctxWorkers;
}

class CtxProvider {
  constructor(mode) {
    this.mode = mode;
    this.tilingScheme = new C.GeographicTilingScheme({ ellipsoid: ell });
    this.rectangle = this.tilingScheme.rectangle;
    this.tileWidth = 512;
    this.tileHeight = 512;
    this.minimumLevel = 0;
    this.maximumLevel = 12;
    this.hasAlphaChannel = true;
    this.errorEvent = new C.Event();
    this.ready = true;
    this.credit = new C.Credit('CTX global mosaic: NASA/JPL/MSSS, Caltech Murray Lab, tiles Esri ArcGIS (third-party host)' +
      (mode === 'colour' ? '; colourised with Viking MDIM 2.1 (NASA/USGS) in the browser' : '; gaps: Viking MDIM 2.1 (NASA/USGS)'));
  }
  getTileCredits() { return undefined; }
  pickFeatures() { return undefined; }
  requestImage(x, y, level) {
    if (ctxInFlight >= CTX_MAX_IN_FLIGHT) return undefined;
    ctxInFlight++;
    const vz = Math.min(level, 7), d = level - vz, sw = 256 / (1 << d), span = 180 / (1 << level);
    const id = ctxNextId++;
    const done = new Promise(res => ctxPending.set(id, res));
    const workers = getCtxWorkers();
    workers[id % workers.length].postMessage({
      id, mode: this.mode,
      ctxUrl: ESRI_CTX.replace('{z}', level).replace('{y}', y).replace('{x}', x),
      vikUrl: `${TREK_VIKING}/${vz}/${y >> d}/${x >> d}.jpg`,
      sx: (x - ((x >> d) << d)) * sw, sy: (y - ((y >> d) << d)) * sw, sw,
      north: 90 - y * span, south: 90 - (y + 1) * span,
      ...(level >= 3 ? {
        coarseUrl: ESRI_CTX.replace('{z}', level - 3).replace('{y}', y >> 3).replace('{x}', x >> 3),
        cx: (x & 7) * 64, cy: (y & 7) * 64, cw: 64
      } : {}),
    });
    return done.then(b => b || emptyTile()).finally(() => { ctxInFlight--; });
  }
}

export function applyCtxGlobal() {
  const on = $('l-ctxg')?.checked, colour = $('l-ctx-colour')?.checked;
  if (on) {
    if (!ctxGlobalLayer) {
      ctxGlobalLayer = viewer.imageryLayers.addImageryProvider(new CtxProvider('raw'));
      ctxGlobalLayer.alpha = 0.9;
      ctxGlobalLayer.minimumTerrainLevel = 6;
    }
    if (!ctxColourGlobalLayer) {
      ctxColourGlobalLayer = viewer.imageryLayers.addImageryProvider(new CtxProvider('colour'));
      ctxColourGlobalLayer.alpha = 0.9;
      ctxColourGlobalLayer.minimumTerrainLevel = 6;
    }
    ctxColourGlobalLayer.show = !!colour;
    ctxGlobalLayer.show = !colour;
  } else {
    if (ctxColourGlobalLayer) ctxColourGlobalLayer.show = false;
    if (ctxGlobalLayer) ctxGlobalLayer.show = false;
  }
}

// 6. Elevation ramp globe material
export const PLANET = [-8200, 21200];
export const tint = { min: min, max: max, goal: [min, max], op: 0.65 };
const rampCanvas = document.createElement('canvas');
rampCanvas.width = 256;
rampCanvas.height = 1;

export function drawRamp() {
  const g = rampCanvas.getContext('2d'), im = g.createImageData(256, 1);
  for (let x = 0; x < 256; x++) {
    const c = ramp(x / 255);
    im.data.set([c[0], c[1], c[2], Math.round(255 * tint.op)], 4 * x);
  }
  g.putImageData(im, 0, 0);
}
drawRamp();

export const tintMat = C.Material.fromType('ElevationRamp', {
  image: rampCanvas,
  minimumHeight: min,
  maximumHeight: max
});

export function applyTint() {
  const on = $('l-elev')?.checked && $('l-terrain')?.checked;
  scene.globe.material = on ? tintMat : undefined;
  if (elevLayer) elevLayer.show = $('l-elev')?.checked;
  $('row-tint')?.classList.toggle('disabled', !$('l-elev')?.checked);
}

export function tintGoal(shownEz) {
  const mode = $('tint-range')?.value;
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
  for (let a = 0; a < N; a++) {
    for (let b = 0; b < N; b++) {
      let lon = r.w + (r.e - r.w) * (a + 0.5) / N;
      if (lon > 180) lon -= 360;
      zs.push(height(lon, r.s + (r.n - r.s) * (b + 0.5) / N));
    }
  }
  zs.sort((x, y) => x - y);
  let lo = zs[Math.floor(zs.length * 0.02)], hi = zs[Math.ceil(zs.length * 0.98) - 1];
  if (hi - lo < 50) { const m = (lo + hi) / 2; lo = m - 25; hi = m + 25; }
  return [lo, hi];
}

const fmtKm = v => Math.abs(v) >= 10000 ? `${(v / 1000).toFixed(1)} km` : `${Math.round(v).toLocaleString('en-US')} m`;

export function tintLegend(shownEz) {
  const [lo, hi] = tint.goal;
  const ticks = $('lg-ticks');
  if (ticks) ticks.innerHTML = [lo, (lo + hi) / 2, hi].map(v => `<span>${fmtKm(v)}</span>`).join('');
  const mode = $('tint-range')?.value;
  const note = $('lg-note');
  if (note) {
    note.textContent = 'Relative to the MOLA areoid. ' + (mode === 'planet' ? 'Fixed: the full elevation range of Mars.'
      : mode === 'zone' ? `Stretched to ${shownEz ? shownEz.name : 'Jezero'} (2nd–98th percentile).`
      : 'Stretched to the heights in view (2nd–98th percentile); updates as you move.');
  }
}

export function updateTint(shownEz) {
  if ($('l-elev')?.checked) tint.goal = tintGoal(shownEz);
}

scene.preRender.addEventListener(() => {
  if (!scene.globe.material) return;
  const [g0, g1] = tint.goal;
  if (Math.abs(tint.min - g0) < 1 && Math.abs(tint.max - g1) < 1) return;
  tint.min += (g0 - tint.min) * 0.15;
  tint.max += (g1 - tint.max) * 0.15;
  if (Math.abs(tint.min - g0) < 1) tint.min = g0;
  if (Math.abs(tint.max - g1) < 1) tint.max = g1;
  tintMat.uniforms.minimumHeight = tint.min;
  tintMat.uniforms.maximumHeight = tint.max;
  tintLegend();
});

// 7. Exploration Zone 5 m GeoTIFF streaming provider (ZoneStreamProvider)
const ZONE_STREAM_MIN = 10, ZONE_STREAM_MAX = 12, ZONE_STREAM_IN_FLIGHT = 8;
const zoneWorkerUrl = new URL('../../workers/zone-stream-worker.js', import.meta.url).href;

export class ZoneStreamProvider {
  constructor(site) {
    this.tilingScheme = new C.GeographicTilingScheme({ ellipsoid: ell });
    this.rectangle = C.Rectangle.fromDegrees(site.w, site.s, site.e, site.n);
    this.tileWidth = 256;
    this.tileHeight = 256;
    this.minimumLevel = 0;
    this.maximumLevel = ZONE_STREAM_MAX;
    this.hasAlphaChannel = true;
    this.errorEvent = new C.Event();
    this.ready = true;
    this.credit = new C.Credit('Zone CTX mosaic at full resolution: NASA/JPL/MSSS, USGS Astrogeology (streamed); colour from the Viking-coloured 40 m layer');
    this.worker = new Worker(zoneWorkerUrl, { type: 'module' });
    this.pending = new Map();
    this.nextId = 0;
    this.inFlight = 0;
    this.worker.onmessage = ({ data: { id, bmp } }) => {
      this.pending.get(id)?.(bmp);
      this.pending.delete(id);
    };
    this.nativeDeg = site.native_m / (Math.PI / 180 * R_MARS);
    const base = new URL('data/', location.href).href;
    this.worker.postMessage({
      open: site.source,
      colour: {
        W: site.detail.px[0],
        quads: site.detail.quads.map(q => ({ url: base + q.file, w: q.w, e: q.e, s: q.s, n: q.n }))
      }
    });
  }
  getTileCredits() { return undefined; }
  pickFeatures() { return undefined; }
  requestImage(x, y, level) {
    if (level < ZONE_STREAM_MIN) return Promise.resolve(emptyTile());
    if (this.inFlight >= ZONE_STREAM_IN_FLIGHT) return undefined;
    this.inFlight++;
    const r = this.tilingScheme.tileXYToRectangle(x, y, level), D = C.Math.toDegrees;
    const id = this.nextId++;
    const done = new Promise(res => this.pending.set(id, res));
    const px = Math.min(1024, Math.max(512, 2 ** Math.round(Math.log2(D(r.east - r.west) / this.nativeDeg))));
    this.worker.postMessage({ id, w: D(r.west), e: D(r.east), s: D(r.south), n: D(r.north), N: px });
    return done.then(b => b || emptyTile()).finally(() => { this.inFlight--; });
  }
  destroy() {
    this.worker.terminate();
    for (const r of this.pending.values()) r(null);
    this.pending.clear();
  }
}
