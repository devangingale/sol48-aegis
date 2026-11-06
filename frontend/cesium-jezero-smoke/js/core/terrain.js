import { GEOTIFF_VERSION } from '../config.js';
const { fromArrayBuffer } = await import(`https://cdn.jsdelivr.net/npm/geotiff@${GEOTIFF_VERSION}/+esm`);
import {
  R_MARS, BOX, SITE, POC_QGIS_DATA, GLOBAL_URL, DTM_URL,
  DTM_FEATHER, FEATHER, MOLA_NODATA, m2deg
} from '../config.js';
import { ell, tiling, $, pickDeg } from './viewer.js';

const C = window.Cesium;

export async function readTif(url) {
  try {
    const res = await fetch(url);
    if (!res.ok) {
      console.info(`[smoke] Optional raster not found (${url}): HTTP ${res.status}`);
      return null;
    }
    const tif = await fromArrayBuffer(await res.arrayBuffer());
    const img = await tif.getImage();
    const [band] = await img.readRasters();
    return { data: band, w: img.getWidth(), h: img.getHeight() };
  } catch (e) {
    console.info(`[smoke] Optional raster not loaded (${url}):`, e.message);
    return null;
  }
}

// Jezero POC DEM & hillshade state
export let dem = null;
export let hs = null;
export let min = -2500, max = -2100, mean = -2400;

export async function loadPocDem() {
  try {
    const [d, h] = await Promise.all([
      readTif(POC_QGIS_DATA + 'jezero_dem_poc.tif'),
      readTif(POC_QGIS_DATA + 'jezero_hillshade_poc.tif')
    ]);
    if (d && h) {
      dem = d;
      hs = h;
      min = Infinity;
      max = -Infinity;
      let sum = 0;
      for (const v of dem.data) {
        if (v < min) min = v;
        if (v > max) max = v;
        sum += v;
      }
      mean = sum / dem.data.length;
    } else {
      console.info('[smoke] Optional Jezero POC DEM/hillshade not loaded (files missing)');
    }
  } catch (e) {
    console.info('[smoke] Optional Jezero POC DEM/hillshade not loaded:', e.message);
  }
  return { dem, hs, min, max, mean };
}

export function sampleDem(lon, lat) {
  if (!dem) return NaN;
  const fx = (lon - BOX.w) / (BOX.e - BOX.w) * dem.w - 0.5;
  const fy = (BOX.n - lat) / (BOX.n - BOX.s) * dem.h - 0.5;
  const cx = Math.min(Math.max(fx, 0), dem.w - 1), cy = Math.min(Math.max(fy, 0), dem.h - 1);
  const x0 = Math.floor(cx), y0 = Math.floor(cy);
  const x1 = Math.min(x0 + 1, dem.w - 1), y1 = Math.min(y0 + 1, dem.h - 1);
  const tx = cx - x0, ty = cy - y0, g = (x, y) => dem.data[y * dem.w + x];
  return (g(x0, y0) * (1 - tx) + g(x1, y0) * tx) * (1 - ty) + (g(x0, y1) * (1 - tx) + g(x1, y1) * tx) * ty;
}

// Global MOLA grid (~7.4 km)
export let globalDem = null;
export let globalKm = 0;

export async function loadGlobalDem() {
  try {
    globalDem = await readTif(GLOBAL_URL);
    if (globalDem) {
      globalKm = 2 * Math.PI * R_MARS / globalDem.w / 1000;
    }
  } catch (e) {
    console.info('[smoke] global MOLA grid not loaded:', e.message);
  }
  return globalDem;
}

export function sampleGlobal(lon, lat) {
  if (!globalDem) return mean;
  const { data, w, h } = globalDem;
  const fx = ((((lon + 180) % 360) + 360) % 360) / 360 * w - 0.5;
  const fy = Math.min(Math.max((90 - lat) / 180 * h - 0.5, 0), h - 1);
  const x0 = Math.floor(fx), y0 = Math.floor(fy), tx = fx - x0, ty = fy - y0;
  const xa = (x0 + w) % w, xb = (x0 + 1 + w) % w, ra = y0 * w, rb = Math.min(y0 + 1, h - 1) * w;
  let a = data[ra + xa], b = data[ra + xb], c = data[rb + xa], d = data[rb + xb];
  if (a === MOLA_NODATA) a = mean;
  if (b === MOLA_NODATA) b = mean;
  if (c === MOLA_NODATA) c = mean;
  if (d === MOLA_NODATA) d = mean;
  return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty;
}

// 20 m CTX elevation model (Jezero)
export let dtm = null;
export let dtmOn = true;

export async function loadCtxDtm() {
  try {
    const res = await fetch(DTM_URL);
    if (!res.ok) {
      console.info(`[smoke] Optional CTX DTM not found (${DTM_URL}): HTTP ${res.status}`);
      return null;
    }
    const img = await (await fromArrayBuffer(await res.arrayBuffer())).getImage();
    const [band] = await img.readRasters();
    const [x0, y0, x1, y1] = img.getBoundingBox();
    dtm = { data: band, w: img.getWidth(), h: img.getHeight(), box: { w: m2deg(x0), e: m2deg(x1), s: m2deg(y0), n: m2deg(y1) } };
  } catch (e) {
    console.info('[smoke] CTX DTM not loaded:', e.message);
  }
  return dtm;
}

export function setDtmOn(val) {
  dtmOn = val;
}

export function sampleDtm(lon, lat) {
  if (!dtm) return NaN;
  const { data, w, h, box } = dtm;
  const fx = Math.min(Math.max((lon - box.w) / (box.e - box.w) * w - 0.5, 0), w - 1);
  const fy = Math.min(Math.max((box.n - lat) / (box.n - box.s) * h - 0.5, 0), h - 1);
  const x0 = Math.min(Math.floor(fx), w - 2), y0 = Math.min(Math.floor(fy), h - 2), tx = fx - x0, ty = fy - y0, i = y0 * w + x0;
  const a = data[i], b = data[i + 1], c = data[i + w], d = data[i + w + 1];
  if (a < -1e30 || b < -1e30 || c < -1e30 || d < -1e30) return NaN;
  return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty;
}

export function dtmWeight(lon, lat) {
  if (!dtm) return 0;
  const b = dtm.box, d = Math.min(lon - b.w, b.e - lon, lat - b.s, b.n - lat);
  return d <= 0 ? 0 : d >= DTM_FEATHER ? 1 : d / DTM_FEATHER;
}

// Selected zone DEM layers
export const zoneDem = { id: null, layers: [] };

export function buildMips(L) {
  let cur = { data: L.data instanceof Float32Array ? L.data : Float32Array.from(L.data, v => v === L.nodata ? NaN : v), w: L.w, h: L.h };
  L.mips = [{ data: cur.data, w: L.w, h: L.h, box: L.box, nodata: NaN }];
  while (cur.w > 32 && cur.h > 32) {
    const w = cur.w >> 1, h = cur.h >> 1, d = new Float32Array(w * h);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        let s = 0, c = 0;
        for (let k = 0; k < 4; k++) {
          const v = cur.data[(2 * y + (k >> 1)) * cur.w + 2 * x + (k & 1)];
          if (v === v) { s += v; c++; }
        }
        d[y * w + x] = c ? s / c : NaN;
      }
    }
    cur = { data: d, w, h };
    L.mips.push({ data: d, w, h, box: L.box, nodata: NaN });
  }
}

export function sampleGrid(L, lon, lat, spacing) {
  if (spacing && L.mips) {
    const k = Math.min(L.mips.length - 1, Math.max(0, Math.floor(Math.log2(spacing / ((L.box.e - L.box.w) / L.w)))));
    L = L.mips[k];
  }
  const { data, w, h, box, nodata } = L;
  const fx = Math.min(Math.max((lon - box.w) / (box.e - box.w) * w - 0.5, 0), w - 1);
  const fy = Math.min(Math.max((box.n - lat) / (box.n - box.s) * h - 0.5, 0), h - 1);
  const x0 = Math.min(Math.floor(fx), w - 2), y0 = Math.min(Math.floor(fy), h - 2), tx = fx - x0, ty = fy - y0, i = y0 * w + x0;
  const a = data[i], b = data[i + 1], c = data[i + w], d = data[i + w + 1];
  if (a === nodata || b === nodata || c === nodata || d === nodata) return NaN;
  return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty;
}

export function gridWeight(L, lon, lat) {
  const b = L.box, d = Math.min(lon - b.w, b.e - lon, lat - b.s, b.n - lat);
  return d <= 0 ? 0 : d >= L.feather ? 1 : d / L.feather;
}

export async function fetchGrid(url, Type) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  let buf = await r.arrayBuffer();
  const u8 = new Uint8Array(buf, 0, 2);
  if (u8[0] === 0x1f && u8[1] === 0x8b) {
    buf = await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
  }
  return new Type(buf);
}

// 463 m MOLA on demand
const MOLA463_PATH = 'mosaic/Mars_MGS_MOLA_DEM_mosaic_global_463m.tif';
const MOLA463 = {
  urls: [
    'https://asc-pds-services.s3.us-west-2.amazonaws.com/',
    'https://s3.us-west-2.amazonaws.com/asc-pds-services/',
    'https://asc-pds-services.s3.dualstack.us-west-2.amazonaws.com/',
    'https://s3.dualstack.us-west-2.amazonaws.com/asc-pds-services/'
  ].map(u => u + MOLA463_PATH),
  w: 46080, h: 23040, first: 184973, ppd: 128
};

const CELL_PX = 132;
const CELL_FEATHER = 0.083;
const MAX_CELLS = 64;
export const cells = new Map();

export const cellKey = (i, j) => {
  const normI = (((i + 180) % 360 + 360) % 360) - 180;
  return (normI + 360) * 1000 + (j + 100);
};

export const cellAt = (lon, lat) => cells.get(cellKey(Math.floor(lon), Math.floor(lat)));
export const colOf = lon => ((((lon + 180) % 360 + 360) % 360)) * MOLA463.ppd;
export const rowOf = lat => (90 - lat) * MOLA463.ppd - 0.25;

export function sampleCell(c, lon, lat) {
  const fx = colOf(lon) - c.c0, fy = rowOf(lat) - c.r0;
  const x0 = Math.min(Math.max(Math.floor(fx), 0), CELL_PX - 2), y0 = Math.min(Math.max(Math.floor(fy), 0), CELL_PX - 2);
  const tx = fx - x0, ty = fy - y0, d = c.data, i = y0 * CELL_PX + x0;
  return (d[i] * (1 - tx) + d[i + 1] * tx) * (1 - ty) + (d[i + CELL_PX] * (1 - tx) + d[i + CELL_PX + 1] * tx) * ty;
}

export function cellWeight(c, lon, lat) {
  let t = 1;
  if (!c.nb[0]) t = Math.min(t, (lon - c.lon0) / CELL_FEATHER);
  if (!c.nb[1]) t = Math.min(t, (c.lon0 + 1 - lon) / CELL_FEATHER);
  if (!c.nb[2]) t = Math.min(t, (lat - c.lat0) / CELL_FEATHER);
  if (!c.nb[3]) t = Math.min(t, (c.lat0 + 1 - lat) / CELL_FEATHER);
  return t < 0 ? 0 : t;
}

export function updateNeighbours() {
  for (const c of cells.values()) {
    c.nb = [
      cells.has(cellKey(c.lon0 - 1, c.lat0)),
      cells.has(cellKey(c.lon0 + 1, c.lat0)),
      cells.has(cellKey(c.lon0, c.lat0 - 1)),
      cells.has(cellKey(c.lon0, c.lat0 + 1))
    ];
  }
}

export let detailOn = true;
export function setDetailOn(val) { detailOn = val; }

export function baseHeight(lon, lat) {
  const g = globalDem ? sampleGlobal(lon, lat) : mean;
  const c = detailOn && cellAt(lon, lat);
  if (!c) return g;
  const t = cellWeight(c, lon, lat);
  return t === 1 ? sampleCell(c, lon, lat) : g + (sampleCell(c, lon, lat) - g) * t;
}

export function featherWeight(lon, lat) {
  const d = Math.min(lon - BOX.w, BOX.e - lon, lat - BOX.s, BOX.n - lat);
  return Math.min(Math.max(d / FEATHER, 0), 1);
}

export function height(lon, lat, spacing) {
  const t = dem ? featherWeight(lon, lat) : 0;
  let z;
  if (t === 0) z = baseHeight(lon, lat);
  else if (t === 1) z = sampleDem(lon, lat);
  else {
    const base = baseHeight(lon, lat);
    z = base + (sampleDem(lon, lat) - base) * t;
  }
  for (const L of zoneDem.layers) {
    const u = gridWeight(L, lon, lat);
    if (u > 0) {
      const d = sampleGrid(L, lon, lat, spacing);
      if (d === d) z += (d - z) * u;
    }
  }
  if (dtm && dtmOn) {
    const u = dtmWeight(lon, lat);
    if (u > 0) {
      const d = sampleDtm(lon, lat);
      if (d === d) z += (d - z) * u;
    }
  }
  return z;
}

// Raw load for non-wrapping rectangular blocks
async function loadCellsRaw(i0, j0, nx, ny) {
  const cBase = Math.round(colOf(i0)) - 1, rBase = Math.floor(rowOf(j0 + ny)) - 1;
  const wpx = nx * MOLA463.ppd + 4, hpx = ny * MOLA463.ppd + 4;
  if (cBase < 0 || cBase + wpx > MOLA463.w || rBase < 0 || rBase + hpx > MOLA463.h) return 0;
  const block = new Int16Array(wpx * hpx);
  let next = 0;
  async function worker(n) {
    const url = MOLA463.urls[n % MOLA463.urls.length];
    while (next < hpx) {
      const k = next++, start = MOLA463.first + ((rBase + k) * MOLA463.w + cBase) * 2;
      for (let attempt = 0; ; attempt++) {
        try {
          const res = await fetch(url, { headers: { Range: `bytes=${start}-${start + wpx * 2 - 1}` } });
          if (res.status !== 206) throw new Error(`HTTP ${res.status}`);
          block.set(new Int16Array(await res.arrayBuffer()), k * wpx);
          break;
        } catch (e) {
          if (attempt >= 3) throw e;
          await new Promise(r => setTimeout(r, 500 * 2 ** attempt));
        }
      }
    }
  }
  await Promise.all(Array.from({ length: 24 }, (_, n) => worker(n)));
  let added = 0;
  for (let a = 0; a < nx; a++) {
    for (let b = 0; b < ny; b++) {
      const lon0 = i0 + a, lat0 = j0 + b, key = cellKey(lon0, lat0);
      if (cells.has(key)) continue;
      const c0 = Math.round(colOf(lon0)) - 1, r0 = Math.floor(rowOf(lat0 + 1)) - 1;
      const data = new Int16Array(CELL_PX * CELL_PX);
      for (let y = 0; y < CELL_PX; y++) {
        const src = (r0 - rBase + y) * wpx + (c0 - cBase);
        data.set(block.subarray(src, src + CELL_PX), y * CELL_PX);
      }
      for (let k = 0; k < data.length; k++) if (data[k] === MOLA_NODATA) data[k] = Math.round(mean);
      cells.set(key, { lon0, lat0, c0, r0, data });
      added++;
    }
  }
  while (cells.size > MAX_CELLS) cells.delete(cells.keys().next().value);
  updateNeighbours();
  return added;
}

// Seamless antimeridian handling: split blocks that cross ±180° so they never get rejected
export async function loadCells(i0, j0, nx, ny) {
  if (j0 < -90) j0 = -90;
  if (j0 + ny > 90) ny = 90 - j0;
  if (ny <= 0) return 0;

  const lonEnd = i0 + nx;
  if (i0 < -180) {
    const split = -180 - i0;
    const a1 = await loadCellsRaw(i0 + 360, j0, split, ny);
    const a2 = await loadCellsRaw(-180, j0, nx - split, ny);
    return a1 + a2;
  } else if (lonEnd > 180) {
    const split = 180 - i0;
    const a1 = await loadCellsRaw(i0, j0, split, ny);
    const a2 = await loadCellsRaw(-180, j0, nx - split, ny);
    return a1 + a2;
  } else {
    return await loadCellsRaw(i0, j0, nx, ny);
  }
}

// Terrain provider factory
const N = 65;
export const makeTerrainProvider = () => new C.CustomHeightmapTerrainProvider({
  width: N, height: N, tilingScheme: tiling, ellipsoid: ell,
  credit: 'MOLA MEGDR, NASA PDS',
  callback: (x, y, level) => {
    const r = tiling.tileXYToRectangle(x, y, level);
    const W = C.Math.toDegrees(r.west), E = C.Math.toDegrees(r.east);
    const S = C.Math.toDegrees(r.south), Nn = C.Math.toDegrees(r.north);
    const out = new Float32Array(N * N), sp = (E - W) / (N - 1);
    for (let j = 0; j < N; j++) {
      const lat = Nn - (Nn - S) * j / (N - 1);
      for (let i = 0; i < N; i++) out[j * N + i] = height(W + (E - W) * i / (N - 1), lat, sp);
    }
    return out;
  },
});

export let terrainProvider = makeTerrainProvider();

export function refreshTerrain(viewer, force, placeNamesCallback) {
  const scene = viewer.scene;
  const camera = viewer.camera;
  const w = scene.canvas.clientWidth, h = scene.canvas.clientHeight;
  const c = pickDeg(new C.Cartesian2(w / 2, h / 2));
  const near = c && C.Cartesian3.distance(camera.positionWC, C.Cartesian3.fromDegrees(c.lon, c.lat, 0, ell)) < 4e5;
  if (force || near) {
    terrainProvider = makeTerrainProvider();
    if ($('l-terrain')?.checked) viewer.terrainProvider = terrainProvider;
  } else {
    terrainProvider = makeTerrainProvider();
  }
  if (placeNamesCallback) placeNamesCallback();
}

// On-demand sharper terrain manager
let detailBusy = false;
export const toast = (msg, ms) => {
  const el = $('toast');
  if (!el) return;
  el.textContent = msg;
  el.hidden = !msg;
  clearTimeout(toast.t);
  if (msg && ms) toast.t = setTimeout(() => { el.hidden = true; }, ms);
};

export async function maybeLoadDetail(viewer, onRefresh) {
  const scene = viewer.scene;
  const camera = viewer.camera;
  if (detailBusy || !detailOn || !$('l-terrain')?.checked) return;
  const w = scene.canvas.clientWidth, h = scene.canvas.clientHeight;
  const c = pickDeg(new C.Cartesian2(w / 2, h / 2));
  if (!c || Math.abs(c.lat) > 84) return;

  const lon = ((c.lon + 540) % 360) - 180;
  const alt = C.Cartesian3.distance(camera.positionWC, C.Cartesian3.fromDegrees(lon, c.lat, 0, ell));
  if (alt > 1.5e6) return;

  const zb = zoneDem.layers[0]?.box;
  if (zb && lon > zb.w + 0.3 && lon < zb.e - 0.3 && c.lat > zb.s + 0.3 && c.lat < zb.n - 0.3) return;

  const i0 = Math.floor(lon) - 1, j0 = Math.floor(c.lat) - 1;
  let missing = 0;
  for (let a = 0; a < 3; a++) {
    for (let b = 0; b < 3; b++) {
      if (!cells.has(cellKey(i0 + a, j0 + b))) missing++;
    }
  }
  if (!missing) return;

  detailBusy = true;
  const fmtGridLat = d => `${Math.abs(d)}° ${d >= 0 ? 'N' : 'S'}`;
  const fmtGridLon = d => `${(((d % 360) + 360) % 360)}° E`;
  const span = `${fmtGridLat(j0)}–${fmtGridLat(j0 + 3)}, ${fmtGridLon(i0)}–${fmtGridLon(i0 + 3)}`;

  try {
    const t0 = performance.now();
    let added = 0;
    if (!cells.has(cellKey(i0 + 1, j0 + 1))) {
      toast(`Loading 463 m MOLA terrain at the view centre…`);
      added += await loadCells(i0 + 1, j0 + 1, 1, 1);
      if (added && onRefresh) onRefresh();
    }
    if (missing > 1 || !added) {
      toast(`Loading 463 m MOLA terrain around it: ${span}…`);
      const more = await loadCells(i0, j0, 3, 3);
      added += more;
      if (more && onRefresh) onRefresh();
    }
    toast(added ? `Sharper terrain loaded: ${span} (${((performance.now() - t0) / 1000).toFixed(1)} s)` : '', 3500);
  } catch (e) {
    toast(`Couldn't load sharper terrain (${e.message}). Showing the ~7 km global grid.`, 6000);
  } finally {
    detailBusy = false;
    setTimeout(() => maybeLoadDetail(viewer, onRefresh), 0);
  }
}
