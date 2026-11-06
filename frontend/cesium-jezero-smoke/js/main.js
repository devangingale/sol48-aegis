import { fromArrayBuffer } from 'https://cdn.jsdelivr.net/npm/geotiff@3.0.5/+esm';

const C = window.Cesium;
const $ = id => document.getElementById(id);
const statusEl = $('status');
const status = (t, err) => { statusEl.textContent = t; statusEl.classList.toggle('err', !!err); console.log('[smoke]', t); };
window.addEventListener('error', e => status('Error: ' + e.message, true));
window.addEventListener('unhandledrejection', e => status('Error: ' + (e.reason?.message || e.reason), true));

// Bounds from poc-qgis/README.md (planetocentric, east-positive)
const BOX = { w: 77.1015625, e: 78.1015625, s: 17.90625, n: 18.90625 };
const SITE = { lon: 77.6, lat: 18.4 };
const R_MARS = 3396190;

// CTX orthomosaic bounds in metres (gdalinfo), same Mars 2000 sphere equirectangular CRS as the DEM
const CTX_URL = 'data/jezero_ctx_6m.webp';
const CTX_COLOUR_URL = 'data/jezero_ctx_6m_colour.webp';
const CTX_PX = { w: 5322, h: 5040 };  // source size, before the 1 px border
const CTX_M = { ulx: 4573663.251, uly: 1109693.140, lrx: 4605595.251, lry: 1079453.140 };
const m2deg = m => m / R_MARS * 180 / Math.PI;
const CTX = { w: m2deg(CTX_M.ulx), e: m2deg(CTX_M.lrx), s: m2deg(CTX_M.lry), n: m2deg(CTX_M.uly) };

async function readTif(url) {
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

// Devang's POC files, read in place; serve the repo root so this path resolves
const DATA = '../../poc-qgis/';
let dem = null, hs = null;
let min = -2500, max = -2100, mean = -2400;
try {
  const [d, h] = await Promise.all([readTif(DATA + 'jezero_dem_poc.tif'), readTif(DATA + 'jezero_hillshade_poc.tif')]);
  if (d && h) {
    dem = d; hs = h;
    min = Infinity; max = -Infinity; let sum = 0;
    for (const v of dem.data) { if (v < min) min = v; if (v > max) max = v; sum += v; }
    mean = sum / dem.data.length;
  } else {
    console.info('[smoke] Optional Jezero POC DEM/hillshade not loaded (files missing)');
  }
} catch (e) {
  console.info('[smoke] Optional Jezero POC DEM/hillshade not loaded:', e.message);
}

// Bilinear sample at pixel centres, clamped to the box edge
function sampleDem(lon, lat) {
  if (!dem) return NaN;
  const fx = (lon - BOX.w) / (BOX.e - BOX.w) * dem.w - 0.5;
  const fy = (BOX.n - lat) / (BOX.n - BOX.s) * dem.h - 0.5;
  const cx = Math.min(Math.max(fx, 0), dem.w - 1), cy = Math.min(Math.max(fy, 0), dem.h - 1);
  const x0 = Math.floor(cx), y0 = Math.floor(cy);
  const x1 = Math.min(x0 + 1, dem.w - 1), y1 = Math.min(y0 + 1, dem.h - 1);
  const tx = cx - x0, ty = cy - y0, g = (x, y) => dem.data[y * dem.w + x];
  return (g(x0, y0) * (1 - tx) + g(x1, y0) * tx) * (1 - ty) + (g(x0, y1) * (1 - tx) + g(x1, y1) * tx) * ty;
}

// Coarse global MOLA grid (fetch-mola-global.sh): 2880 x 1440, ~7.4 km/px, -180..180° E, 90..-90° N,
// metres relative to the MOLA areoid like the crop. Optional: without it the globe is a flat placeholder.
const GLOBAL_URL = 'data/mola_global_7km.tif';
const MOLA_NODATA = -32768;
let globalDem = null;
try { globalDem = await readTif(GLOBAL_URL); } catch (e) { console.info('[smoke] global MOLA grid not loaded:', e.message); }
const globalKm = globalDem ? 2 * Math.PI * R_MARS / globalDem.w / 1000 : 0;

// 20 m CTX elevation model under the Jezero CTX image (fetch-ctx-dtm.sh): Mars 2020 TRN product from
// MRO CTX stereo, tied to MOLA (mean difference from the MOLA crop −2.9 m over 4,420 MOLA pixels).
// Optional. Its outer DTM_FEATHER degrees blend into the MOLA surface below.
const DTM_URL = 'data/jezero_ctx_dtm_20m.tif', DTM_FEATHER = 0.02;   // ≈ 1.2 km
let dtm = null, dtmOn = true;
try {
  const res = await fetch(DTM_URL);
  if (!res.ok) {
    console.info(`[smoke] Optional CTX DTM not found (${DTM_URL}): HTTP ${res.status}`);
  } else {
    const img = await (await fromArrayBuffer(await res.arrayBuffer())).getImage();
    const [band] = await img.readRasters();
    const [x0, y0, x1, y1] = img.getBoundingBox();
    dtm = { data: band, w: img.getWidth(), h: img.getHeight(), box: { w: m2deg(x0), e: m2deg(x1), s: m2deg(y0), n: m2deg(y1) } };
  }
} catch (e) { console.info('[smoke] CTX DTM not loaded:', e.message); }
function sampleDtm(lon, lat) {
  const { data, w, h, box } = dtm;
  const fx = Math.min(Math.max((lon - box.w) / (box.e - box.w) * w - 0.5, 0), w - 1);
  const fy = Math.min(Math.max((box.n - lat) / (box.n - box.s) * h - 0.5, 0), h - 1);
  const x0 = Math.min(Math.floor(fx), w - 2), y0 = Math.min(Math.floor(fy), h - 2), tx = fx - x0, ty = fy - y0, i = y0 * w + x0;
  const a = data[i], b = data[i + 1], c = data[i + w], d = data[i + w + 1];
  if (a < -1e30 || b < -1e30 || c < -1e30 || d < -1e30) return NaN;          // nodata
  return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty;
}
// Finer elevation for the selected Exploration Zone (fetch-ez-dem.sh): HRSC + MOLA ~200 m over the whole zone,
// then a ~20 m HiRISE DTM where USGS has one (Gale, Hadriacus Palus). Both are blended in over their edges.
const zoneDem = { id: null, layers: [] };            // each: { data, w, h, box, nodata, feather }
// Averaged copies at 1/2, 1/4, ... resolution, so coarse terrain tiles see the mean of what finer tiles see
// (point-sampling steep 200 m relief at coarse spacing makes neighbouring tiles disagree: visible steps)
function buildMips(L) {
  let cur = { data: L.data instanceof Float32Array ? L.data : Float32Array.from(L.data, v => v === L.nodata ? NaN : v), w: L.w, h: L.h };
  L.mips = [{ data: cur.data, w: L.w, h: L.h, box: L.box, nodata: NaN }];
  while (cur.w > 32 && cur.h > 32) {
    const w = cur.w >> 1, h = cur.h >> 1, d = new Float32Array(w * h);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      let s = 0, c = 0;
      for (let k = 0; k < 4; k++) { const v = cur.data[(2 * y + (k >> 1)) * cur.w + 2 * x + (k & 1)]; if (v === v) { s += v; c++; } }
      d[y * w + x] = c ? s / c : NaN;
    }
    cur = { data: d, w, h };
    L.mips.push({ data: d, w, h, box: L.box, nodata: NaN });
  }
}
function sampleGrid(L, lon, lat, spacing) {
  if (spacing && L.mips) {
    const k = Math.min(L.mips.length - 1, Math.max(0, Math.floor(Math.log2(spacing / ((L.box.e - L.box.w) / L.w)))));
    L = L.mips[k];
  }
  const { data, w, h, box, nodata } = L;
  const fx = Math.min(Math.max((lon - box.w) / (box.e - box.w) * w - 0.5, 0), w - 1);
  const fy = Math.min(Math.max((box.n - lat) / (box.n - box.s) * h - 0.5, 0), h - 1);
  const x0 = Math.min(Math.floor(fx), w - 2), y0 = Math.min(Math.floor(fy), h - 2), tx = fx - x0, ty = fy - y0, i = y0 * w + x0;
  const a = data[i], b = data[i + 1], c = data[i + w], d = data[i + w + 1];
  if (a === nodata || b === nodata || c === nodata || d === nodata) return NaN;   // NaN data also gives NaN
  return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty;
}
function gridWeight(L, lon, lat) {
  const b = L.box, d = Math.min(lon - b.w, b.e - lon, lat - b.s, b.n - lat);
  return d <= 0 ? 0 : d >= L.feather ? 1 : d / L.feather;
}
async function fetchGrid(url, Type) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  let buf = await r.arrayBuffer();
  const u8 = new Uint8Array(buf, 0, 2);
  if (u8[0] === 0x1f && u8[1] === 0x8b)                      // gzip (unless the server already decoded it)
    buf = await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
  return new Type(buf);
}
function dtmWeight(lon, lat) {
  const b = dtm.box, d = Math.min(lon - b.w, b.e - lon, lat - b.s, b.n - lat);
  return d <= 0 ? 0 : d >= DTM_FEATHER ? 1 : d / DTM_FEATHER;
}

// Bilinear at pixel centres; wraps in longitude, clamps at the poles
function sampleGlobal(lon, lat) {
  const { data, w, h } = globalDem;
  const fx = ((((lon + 180) % 360) + 360) % 360) / 360 * w - 0.5;
  const fy = Math.min(Math.max((90 - lat) / 180 * h - 0.5, 0), h - 1);
  const x0 = Math.floor(fx), y0 = Math.floor(fy), tx = fx - x0, ty = fy - y0;
  const xa = (x0 + w) % w, xb = (x0 + 1 + w) % w, ra = y0 * w, rb = Math.min(y0 + 1, h - 1) * w;
  let a = data[ra + xa], b = data[ra + xb], c = data[rb + xa], d = data[rb + xb];
  if (a === MOLA_NODATA) a = mean; if (b === MOLA_NODATA) b = mean;   // the global grid has none; just in case
  if (c === MOLA_NODATA) c = mean; if (d === MOLA_NODATA) d = mean;
  return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty;
}
// 463 m MOLA on demand: when the camera stops near the surface, 1° x 1° cells around the view centre are
// read straight from the USGS global 463 m DEM with byte-range requests (the bucket allows CORS with
// Range), and blend into the global grid. Same source as fetch-mola-global.sh, at full resolution.
// Requests are latency-bound (~1 s each) and browsers allow 6 connections per host, so they are spread
// over S3's four official hostnames for the same bucket (all send CORS headers): ~24 in flight.
const MOLA463_PATH = 'mosaic/Mars_MGS_MOLA_DEM_mosaic_global_463m.tif';
const MOLA463 = { urls: ['https://asc-pds-services.s3.us-west-2.amazonaws.com/',
                         'https://s3.us-west-2.amazonaws.com/asc-pds-services/',
                         'https://asc-pds-services.s3.dualstack.us-west-2.amazonaws.com/',
                         'https://s3.dualstack.us-west-2.amazonaws.com/asc-pds-services/'].map(u => u + MOLA463_PATH),
                  w: 46080, h: 23040, first: 184973, ppd: 128 };
const CELL_PX = 132;                        // 128 px per degree plus a 2 px apron for bilinear across cells
const CELL_FEATHER = 0.083;                 // ° blend into the global grid where a neighbour cell is missing
const MAX_CELLS = 64;
const cells = new Map();                    // "lon0,lat0" -> { lon0, lat0, data: Int16Array }
// Numeric keys: this runs for every terrain sample (4,225 per tile), so no string building here
const cellKey = (i, j) => (i + 360) * 1000 + (j + 100);
const cellAt = (lon, lat) => cells.get(cellKey(Math.floor(lon), Math.floor(lat)));
// Pixel centres of the 463 m DEM sit at -180 + c/128 °E and about 90 - (r + 0.25)/128 °N (from its geotransform)
const colOf = lon => (lon + 180) * MOLA463.ppd;
const rowOf = lat => (90 - lat) * MOLA463.ppd - 0.25;
function sampleCell(c, lon, lat) {
  const fx = colOf(lon) - c.c0, fy = rowOf(lat) - c.r0;
  const x0 = Math.min(Math.max(Math.floor(fx), 0), CELL_PX - 2), y0 = Math.min(Math.max(Math.floor(fy), 0), CELL_PX - 2);
  const tx = fx - x0, ty = fy - y0, d = c.data, i = y0 * CELL_PX + x0;
  return (d[i] * (1 - tx) + d[i + 1] * tx) * (1 - ty) + (d[i + CELL_PX] * (1 - tx) + d[i + CELL_PX + 1] * tx) * ty;
}
// 1 inside a cell; falls to 0 at an edge whose neighbour isn't loaded
function cellWeight(c, lon, lat) {
  let t = 1;
  if (!c.nb[0]) t = Math.min(t, (lon - c.lon0) / CELL_FEATHER);
  if (!c.nb[1]) t = Math.min(t, (c.lon0 + 1 - lon) / CELL_FEATHER);
  if (!c.nb[2]) t = Math.min(t, (lat - c.lat0) / CELL_FEATHER);
  if (!c.nb[3]) t = Math.min(t, (c.lat0 + 1 - lat) / CELL_FEATHER);
  return t < 0 ? 0 : t;
}
// Which neighbours (W, E, S, N) each cell has, recomputed whenever cells are added or evicted
function updateNeighbours() {
  for (const c of cells.values())
    c.nb = [cells.has(cellKey(c.lon0 - 1, c.lat0)), cells.has(cellKey(c.lon0 + 1, c.lat0)),
            cells.has(cellKey(c.lon0, c.lat0 - 1)), cells.has(cellKey(c.lon0, c.lat0 + 1))];
}
let detailOn = true;
function baseHeight(lon, lat) {
  const g = globalDem ? sampleGlobal(lon, lat) : mean;
  const c = detailOn && cellAt(lon, lat);
  if (!c) return g;
  const t = cellWeight(c, lon, lat);
  return t === 1 ? sampleCell(c, lon, lat) : g + (sampleCell(c, lon, lat) - g) * t;
}
// Fetch an nx x ny block of cells whose south-west corner is (i0, j0), one range request per row
async function loadCells(i0, j0, nx, ny) {
  // Block spans the cells plus their aprons: columns colOf(i0)-1 .. colOf(i0+nx)+2, matching rows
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
        } catch (e) { if (attempt >= 3) throw e; await new Promise(r => setTimeout(r, 500 * 2 ** attempt)); }
      }
    }
  }
  await Promise.all(Array.from({ length: 24 }, (_, n) => worker(n)));
  let added = 0;
  for (let a = 0; a < nx; a++) for (let b = 0; b < ny; b++) {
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
  while (cells.size > MAX_CELLS) cells.delete(cells.keys().next().value);
  updateNeighbours();
  return added;
}

// Edge feather, inward only: the outer FEATHER degrees of the 463 m crop blend linearly into the base
// surface (global MOLA, or the flat placeholder without it), so nothing outside the crop is extrapolated.
// 0.083° ≈ 5 km ≈ 10 DEM pixels.
const FEATHER = 0.083;
// 0 at the crop edge (or outside), rising linearly to 1 at FEATHER degrees inside
function featherWeight(lon, lat) {
  const d = Math.min(lon - BOX.w, BOX.e - lon, lat - BOX.s, BOX.n - lat);
  return Math.min(Math.max(d / FEATHER, 0), 1);
}
function height(lon, lat, spacing) {
  const t = dem ? featherWeight(lon, lat) : 0;
  let z;
  if (t === 0) z = baseHeight(lon, lat);
  else if (t === 1) z = sampleDem(lon, lat);
  else { const base = baseHeight(lon, lat); z = base + (sampleDem(lon, lat) - base) * t; }
  for (const L of zoneDem.layers) {
    const u = gridWeight(L, lon, lat);
    if (u > 0) { const d = sampleGrid(L, lon, lat, spacing); if (d === d) z += (d - z) * u; }
  }
  // Finest of all: the 20 m CTX DTM, blended in over its outer ~1.2 km
  if (dtm && dtmOn) {
    const u = dtmWeight(lon, lat);
    if (u > 0) { const d = sampleDtm(lon, lat); if (d === d) z += (d - z) * u; }
  }
  return z;
}

const ell = C.Ellipsoid.MARS;
C.Ellipsoid.default = ell;
const tiling = new C.GeographicTilingScheme({ ellipsoid: ell });
const N = 65;
const makeTerrainProvider = () => new C.CustomHeightmapTerrainProvider({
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
let terrainProvider = makeTerrainProvider();
const flatTerrain = new C.EllipsoidTerrainProvider({ ellipsoid: ell });

const viewer = new C.Viewer('c', {
  globe: new C.Globe(ell),
  skyAtmosphere: new C.SkyAtmosphere(ell),
  terrainProvider,
  baseLayer: false,
  baseLayerPicker: false,
  geocoder: false,
  timeline: false,
  animation: false,
  homeButton: false,
  navigationHelpButton: false,
  sceneModePicker: false,
  infoBox: false,
  selectionIndicator: false,
  fullscreenButton: false,
  // Render at the display's full pixel density (Retina): Cesium's default halves it on high-DPI screens
  useBrowserRecommendedResolution: false,
});
const scene = viewer.scene;
const camera = viewer.camera;
scene.globe.baseColor = C.Color.fromCssColorString('#7a4a33');
scene.verticalExaggeration = 3;
scene.globe.maximumScreenSpaceError = 1.5;   // a little finer than the default 2: sharper terrain and imagery LOD

// Global texture, streamed live from NASA Mars Trek (JPL): Viking MDIM 2.1 colour mosaic, 232 m source.
// Trek's EQ tile grid is 2 x 1 tiles at level 0, the same as Cesium's GeographicTilingScheme, rows from
// the north. Level 7 ≈ 330 m/px. Needs internet; without it the globe shows its base colour.
const TREK_VIKING = 'https://trek.nasa.gov/tiles/Mars/EQ/Mars_Viking_MDIM21_ClrMosaic_global_232m/1.0.0/default/default028mm';
const vikingProvider = new C.UrlTemplateImageryProvider({
  url: `${TREK_VIKING}/{z}/{y}/{x}.jpg`,
  tilingScheme: new C.GeographicTilingScheme({ ellipsoid: ell }),
  tileWidth: 256, tileHeight: 256, maximumLevel: 7, hasAlphaChannel: false,
  credit: 'Viking MDIM 2.1 colour mosaic: NASA / USGS Astrogeology · tiles: NASA Mars Trek (JPL)',
});
let vikingErrors = 0;
vikingProvider.errorEvent.addEventListener(() => {
  if (++vikingErrors === 1) $('viking-meta').textContent = 'Some tiles failed to load from trek.nasa.gov (offline?).';
});
const vikingLayer = viewer.imageryLayers.addImageryProvider(vikingProvider);

// Higher-resolution global imagery, also streamed from NASA Mars Trek: THEMIS daytime infrared
// controlled mosaic, 100 m source, levels 0–9 (~80 m/px). Greyscale, and its brightness is surface
// temperature (rock vs dust), not visible colour, so it's blended over Viking and only drawn once
// the view is zoomed in.
const TREK_THEMIS = 'https://trek.nasa.gov/tiles/Mars/EQ/THEMIS_DayIR_ControlledMosaics_100m_v2_oct2018/1.0.0/default/default028mm';
const themisLayer = viewer.imageryLayers.addImageryProvider(new C.UrlTemplateImageryProvider({
  url: `${TREK_THEMIS}/{z}/{y}/{x}.png`,
  tilingScheme: new C.GeographicTilingScheme({ ellipsoid: ell }),
  tileWidth: 256, tileHeight: 256, maximumLevel: 9,
  credit: 'THEMIS day IR 100 m mosaic: NASA / ASU (Mars Odyssey) · tiles: NASA Mars Trek (JPL)',
}));
themisLayer.alpha = 0.7;
themisLayer.minimumTerrainLevel = 5;

// Optional ~5 m global CTX mosaic (NASA MRO CTX images, Caltech Murray Lab mosaic). Mars Trek lists it,
// but the tiles come from Esri's ArcGIS servers, a third-party host, so it's off by default and labelled.
// Esri grid: 512 px tiles, 2 x 1 at level 0 on the Mars 2000 sphere; level 12 ≈ 5 m/px. Uncontrolled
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
const CTX_WORKER_SRC = `
const VIKING_MEAN = ${VIKING_MEAN}, GAIN = ${GAIN}, VIKING_GREY_GAIN = ${VIKING_GREY_GAIN};
const CTX_LAT = ${CTX_LAT}, CTX_FADE = ${CTX_FADE};
const vik = new Map(), coarse = new Map();
const bmp = url => fetch(url).then(r => r.ok ? r.blob() : Promise.reject(r.status)).then(b => createImageBitmap(b));
function cached(map, url) {
  if (!map.has(url)) { map.set(url, bmp(url).catch(() => null)); if (map.size > 300) map.delete(map.keys().next().value); }
  return map.get(url);
}
const vikingTile = url => cached(vik, url);
const send = (id, b) => postMessage({ id, bmp: b }, b ? [b] : []);
onmessage = async ({ data: { id, mode, ctxUrl, vikUrl, sx, sy, sw, north, south, coarseUrl, cx, cy, cw } }) => {
  try {
    // A few Esri tiles are truncated on the server and won't decode: those use Viking alone
    const [c, v, cc] = await Promise.all([bmp(ctxUrl).catch(() => null), vikingTile(vikUrl),
                                          mode === 'colour' && coarseUrl ? cached(coarse, coarseUrl) : null]);
    if (!c && !v) return send(id, null);
    const cv = new OffscreenCanvas(512, 512), g = cv.getContext('2d', { willReadFrequently: true });
    let vd = null, cd = null;
    if (v) {
      g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
      g.drawImage(v, sx, sy, sw, sw, 0, 0, 512, 512);
      vd = g.getImageData(0, 0, 512, 512).data;
      g.clearRect(0, 0, 512, 512);
    }
    let pd = null;
    if (cc) {
      g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
      g.drawImage(cc, cx, cy, cw, cw, 0, 0, 512, 512);
      pd = g.getImageData(0, 0, 512, 512).data;
      g.clearRect(0, 0, 512, 512);
    }
    if (c) { g.drawImage(c, 0, 0, 512, 512); cd = g.getImageData(0, 0, 512, 512).data; }
    const out = new ImageData(512, 512), o = out.data;
    for (let row = 0; row < 512; row++) {
      const lat = north - (row + 0.5) / 512 * (north - south);
      const fade = Math.min(Math.max((CTX_LAT - Math.abs(lat)) / CTX_FADE, 0), 1);
      if (fade === 0) continue;
      for (let col = 0, i = row * 2048; col < 512; col++, i += 4) {
        const ca = cd ? cd[i + 3] : 0;
        let r, gg, b, a;
        if (mode === 'colour' && vd) {
          if (ca > 0) {
            let k;
            if (pd && pd[i + 3] > 0) k = Math.min(Math.max((cd[i] + 4) / (pd[i] + 4), 0.3), 2.5);   // detail ratio
            else { const vi = (vd[i] + vd[i + 1] + vd[i + 2]) / 3 + 1; k = cd[i] * GAIN * Math.sqrt(vi / VIKING_MEAN) / vi; }
            r = vd[i] * k; gg = vd[i + 1] * k; b = vd[i + 2] * k;
          } else { r = vd[i]; gg = vd[i + 1]; b = vd[i + 2]; }
          a = 255;
        } else if (ca > 0) {
          r = gg = b = cd[i]; a = ca;                                   // raw CTX, unchanged
        } else if (vd) {
          r = gg = b = (vd[i] + vd[i + 1] + vd[i + 2]) / 3 * VIKING_GREY_GAIN; a = 255;   // grey Viking in gaps
        } else continue;
        o[i] = Math.min(255, r); o[i + 1] = Math.min(255, gg); o[i + 2] = Math.min(255, b); o[i + 3] = a * fade;
      }
    }
    // Pre-flipped, as Cesium's own image loaders make them (WebGL doesn't flip ImageBitmaps on upload)
    send(id, await createImageBitmap(out, { imageOrientation: 'flipY' }));
  } catch (e) { send(id, null); }
};`;
const ctxWorkerUrl = URL.createObjectURL(new Blob([CTX_WORKER_SRC], { type: 'text/javascript' }));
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
// when zoomed in (levels 10–12, ~10–5 m/px). Colour: the stored ~40 m colour layer times the finer CTX detail,
// out = colour40 * ctx / ctx40, with ctx40 the same overview level the 40 m layer was made from, so the stream is
// identical to the layer under it at 40 m scale and only adds detail (no tile edges).
// Tiles are declared 256 px but drawn at 512–1024: Cesium picks the level from the terrain's geometric error,
// which for our 65-post heightmaps is coarse, so this keeps them as sharp as the source.
const ZONE_STREAM_MIN = 10, ZONE_STREAM_MAX = 12, ZONE_STREAM_IN_FLIGHT = 8;
const ZONE_WORKER_SRC = `
import { fromUrl, getDecoder } from 'https://cdn.jsdelivr.net/npm/geotiff@3.0.5/+esm';
// geotiff.js only parses the file structure; tiles are fetched here with merged parallel range requests (its
// own block reader was ~30 s per tile on these files) and decoded with its decoders.
let imgs = null, ready = null, colour = null;
const quads = new Map();
const quadBitmap = url => {
  if (!quads.has(url)) quads.set(url, fetch(url).then(r => r.ok ? r.blob() : Promise.reject(r.status)).then(b => createImageBitmap(b)).catch(() => null));
  return quads.get(url);
};
// The level whose width matches the stored colour layer's (fetch-ez-detail.sh read the same level)
const pick40 = () => imgs.list.reduce((a, b) => Math.abs(b.W - colour.W) < Math.abs(a.W - colour.W) ? b : a);
async function field(fd, k) { let v = fd[k]; if (v === undefined && fd.loadValue) v = await fd.loadValue(k); if (v === undefined && fd.getValue) v = fd.getValue(k); return v; }
async function level(img, url) {
  const fd = img.fileDirectory, comp = await field(fd, 'Compression');
  const tw = img.getTileWidth(), th = img.getTileHeight();
  return { url, W: img.getWidth(), H: img.getHeight(), tw, th,
           offs: await field(fd, 'TileOffsets'), cnts: await field(fd, 'TileByteCounts'),
           decoder: comp === 1 ? null : await getDecoder(comp, { tileWidth: tw, tileHeight: th, planarConfiguration: 1,
                                                                bitsPerSample: 8, predictor: (await field(fd, 'Predictor')) || 1 }) };
}
async function open(url) {
  const t = await fromUrl(url);
  const i0 = await t.getImage(0);
  const [x0, y0] = i0.getOrigin(), [rx, ry] = i0.getResolution();
  const base = await level(i0, url);
  const list = [Object.assign(base, { rx, ry: -ry })];
  try {
    const o = await fromUrl(url + '.ovr');
    const n = await o.getImageCount();
    for (let k = 0; k < Math.min(n, 4); k++) {                        // down to ~80 m is all we use
      const L = await level(await o.getImage(k), url + '.ovr');
      list.push(Object.assign(L, { rx: rx * base.W / L.W, ry: -ry * base.H / L.H }));
    }
  } catch (e) {}
  list.sort((a, b) => a.rx - b.rx);
  imgs = { list, x0, y0 };
}
const tileCache = new Map();
async function rangeFetch(url, a, b) {
  for (let k = 0; ; k++) {
    try {
      const r = await fetch(url, { headers: { Range: 'bytes=' + a + '-' + (b - 1) } });
      if (r.status !== 206 && r.status !== 200) throw new Error('HTTP ' + r.status);
      return new Uint8Array(await r.arrayBuffer());
    } catch (e) { if (k >= 2) throw e; }
  }
}
// Fetch and decode the tiles idx[] of level L (merging tiles stored back to back), into tileCache
async function fetchTiles(L, idx) {
  const need = idx.filter(i => !tileCache.has(L.url + i + '@' + L.W) && L.cnts[i] > 0).sort((a, b) => L.offs[a] - L.offs[b]);
  const runs = [];
  for (const i of need) {
    const last = runs[runs.length - 1], o = Number(L.offs[i]), c = Number(L.cnts[i]);
    if (last && last.end === o && last.end - last.start < 2e6) { last.end = o + c; last.tiles.push(i); }
    else runs.push({ start: o, end: o + c, tiles: [i] });
  }
  await Promise.all(runs.map(async run => {
    const buf = await rangeFetch(L.url, run.start, run.end);
    for (const i of run.tiles) {
      const o = Number(L.offs[i]) - run.start, c = Number(L.cnts[i]);
      let px = buf.slice(o, o + c);
      if (L.decoder) px = new Uint8Array(await L.decoder.decode(px.buffer));
      tileCache.set(L.url + i + '@' + L.W, px);
      if (tileCache.size > 600) tileCache.delete(tileCache.keys().next().value);
    }
  }));
}
// Pick the coarsest image no coarser than res (deg/px) * slack
const pick = (res, slack) => { let best = imgs.list[0]; for (const L of imgs.list) if (L.rx <= res * slack) best = L; return best; };
// Read the window of image L covering [w,e,s,n] plus pad pixels; returns { a, px0, py0, ww, wh } or null
async function windowOf(L, w, e, s, n, pad) {
  const px0 = Math.max(0, Math.floor((w - imgs.x0) / L.rx) - pad), px1 = Math.min(L.W, Math.ceil((e - imgs.x0) / L.rx) + pad);
  const py0 = Math.max(0, Math.floor((imgs.y0 - n) / L.ry) - pad), py1 = Math.min(L.H, Math.ceil((imgs.y0 - s) / L.ry) + pad);
  if (px1 <= px0 || py1 <= py0) return null;
  const tilesX = Math.ceil(L.W / L.tw), tx0 = Math.floor(px0 / L.tw), tx1 = Math.floor((px1 - 1) / L.tw);
  const ty0 = Math.floor(py0 / L.th), ty1 = Math.floor((py1 - 1) / L.th);
  const idx = [];
  for (let ty = ty0; ty <= ty1; ty++) for (let tx = tx0; tx <= tx1; tx++) idx.push(ty * tilesX + tx);
  await fetchTiles(L, idx);
  const ww = px1 - px0, wh = py1 - py0, a = new Uint8Array(ww * wh);
  for (let ty = ty0; ty <= ty1; ty++) for (let tx = tx0; tx <= tx1; tx++) {
    const tp = tileCache.get(L.url + (ty * tilesX + tx) + '@' + L.W);
    if (!tp) continue;
    const xa = Math.max(px0, tx * L.tw), xb = Math.min(px1, (tx + 1) * L.tw), ya = Math.max(py0, ty * L.th), yb = Math.min(py1, (ty + 1) * L.th);
    for (let y = ya; y < yb; y++) {
      const src = (y - ty * L.th) * L.tw + (xa - tx * L.tw);
      a.set(tp.subarray(src, src + (xb - xa)), (y - py0) * ww + (xa - px0));
    }
  }
  return { a, px0, py0, ww, wh, L };
}
// Bilinear sample at (lon, lat), ignoring 0 (no data) pixels; NaN if none
function sample(win, lon, lat) {
  const { a, px0, py0, ww, wh, L } = win;
  const fx = (lon - imgs.x0) / L.rx - 0.5 - px0, fy = (imgs.y0 - lat) / L.ry - 0.5 - py0;
  const x = Math.floor(fx), y = Math.floor(fy), tx = fx - x, ty = fy - y;
  let sum = 0, wsum = 0;
  for (let dy = 0; dy < 2; dy++) for (let dx = 0; dx < 2; dx++) {
    const xx = x + dx, yy = y + dy;
    if (xx < 0 || yy < 0 || xx >= ww || yy >= wh) continue;
    const v = a[yy * ww + xx]; if (!v) continue;
    const wgt = (dx ? tx : 1 - tx) * (dy ? ty : 1 - ty);
    sum += v * wgt; wsum += wgt;
  }
  return wsum > 0.25 ? sum / wsum : NaN;
}
// One tile at a time: geotiff.js stalls when several reads hit the same file at once. Newest request first,
// so the tiles for where the camera is now come before stale ones; requests superseded by "cancel" are dropped.
const queue = [];
let busy = false;
onmessage = ({ data }) => {
  if (data.open) { colour = data.colour; ready = open(data.open).catch(e => { imgs = null; }); return; }
  queue.push(data);
  pump();
};
let running = 0;
async function pump() {
  busy = true;
  while (queue.length && running < 3) { running++; tile(queue.pop()).finally(() => { running--; pump(); }); }
  busy = running > 0;
}
async function tile(data) {
  const { id, w, e, s, n, N } = data;
  try {
    await ready;
    if (!imgs) return postMessage({ id, bmp: null });
    const res = (e - w) / N;
    const fine = await windowOf(pick(res, 1.25), w, e, s, n, 2);
    if (!fine) return postMessage({ id, bmp: null });
    // ctx40: the overview level the stored colour layer was made from (same pixel grid)
    const c40 = await windowOf(pick40(), w, e, s, n, 2);
    // colour40: the stored colour quadrants, drawn onto this tile (bilinear)
    const cv = new OffscreenCanvas(N, N), g = cv.getContext('2d', { willReadFrequently: true });
    g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
    let drew = false;
    for (const q of colour.quads) {
      if (q.e <= w || q.w >= e || q.n <= s || q.s >= n) continue;
      const bm = await quadBitmap(q.url);
      if (!bm) continue;
      const qw = bm.width - 2, qh = bm.height - 2;                    // 1 px transparent border
      const sx = 1 + (w - q.w) / (q.e - q.w) * qw, sy = 1 + (q.n - n) / (q.n - q.s) * qh;
      const sw = (e - w) / (q.e - q.w) * qw, sh = (n - s) / (q.n - q.s) * qh;
      g.drawImage(bm, sx, sy, sw, sh, 0, 0, N, N);
      drew = true;
    }
    if (!drew) return postMessage({ id, bmp: null });
    const cd = g.getImageData(0, 0, N, N).data;
    const out = new ImageData(N, N), o = out.data;
    let any = false;
    for (let row = 0; row < N; row++) {
      const lat = n - (row + 0.5) * (n - s) / N;
      for (let col = 0, i = row * N * 4; col < N; col++, i += 4) {
        if (cd[i + 3] < 250) continue;                                 // outside / at the edge of the 40 m layer
        const lon = w + (col + 0.5) * (e - w) / N;
        const c = sample(fine, lon, lat);
        if (c !== c) continue;
        const lo = c40 ? sample(c40, lon, lat) : NaN;
        const k = lo === lo ? Math.min(Math.max((c + 4) / (lo + 4), 0.3), 2.5) : 1;
        o[i] = Math.min(255, cd[i] * k); o[i + 1] = Math.min(255, cd[i + 1] * k); o[i + 2] = Math.min(255, cd[i + 2] * k); o[i + 3] = 255;
        any = true;
      }
    }
    if (!any) return postMessage({ id, bmp: null });
    // Cesium uploads ImageBitmaps without flipping them (WebGL ignores UNPACK_FLIP_Y for bitmaps), so its own
    // loaders create them pre-flipped; do the same
    const bmp = await createImageBitmap(out, { imageOrientation: 'flipY' });
    postMessage({ id, bmp }, [bmp]);
  } catch (err) { postMessage({ id, bmp: null }); }
}`;
const zoneWorkerUrl = URL.createObjectURL(new Blob([ZONE_WORKER_SRC], { type: 'text/javascript' }));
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
    const base = new URL('data/', location.href).href;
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
    // Pixels per tile: as many as the ~5 m source supports, 512–1024 (Cesium picks the level for 256)
    const px = Math.min(1024, Math.max(512, 2 ** Math.round(Math.log2(D(r.east - r.west) / this.nativeDeg))));
    this.worker.postMessage({ id, w: D(r.west), e: D(r.east), s: D(r.south), n: D(r.north), N: px });
    return done.then(b => b || emptyTile()).finally(() => { this.inFlight--; });
  }
  destroy() { this.worker.terminate(); for (const r of this.pending.values()) r(null); this.pending.clear(); }
}

// Drawn at every zoom level: if CTX only appeared from some level on, tilted views would mix tiles made
// two different ways (plain Viking far away, Viking + CTX near) and show each tile edge as a patch.
const makeCtxLayer = mode => {
  const layer = new C.ImageryLayer(new CtxProvider(mode), { rectangle: ctxLatRect });
  viewer.imageryLayers.add(layer);
  return layer;
};
const ctxGlobalLayer = makeCtxLayer('raw');
const ctxColourGlobalLayer = makeCtxLayer('colour');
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
  label: { text: 'Perseverance landing (≈)', font: '600 13px system-ui, sans-serif', pixelOffset: new C.Cartesian2(0, -18),
           outlineColor: C.Color.BLACK, outlineWidth: 3, style: C.LabelStyle.FILL_AND_OUTLINE,
           heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY } });

// ---------- Helpers ----------
const fmtLat = d => `${Math.abs(d).toFixed(4)}° ${d >= 0 ? 'N' : 'S'}`;
const fmtLon = d => `${(((d % 360) + 360) % 360).toFixed(4)}° E`;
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

// ---------- Layers ----------
const bind = (id, fn) => { const el = $(id); el.onchange = () => fn(el.checked); fn(el.checked); };
bind('l-terrain', on => { viewer.terrainProvider = on ? terrainProvider : flatTerrain; });
// Rebuild the terrain provider so Cesium re-requests tiles after new height data arrives
// Swapping the provider makes Cesium drop and reload every terrain tile, so only do it when the camera is
// close enough for 463 m vs 7 km to show. From farther away the new data is used anyway as finer tiles
// load while zooming in. force: always swap (e.g. the detail toggle).
function refreshTerrain(force) {
  const w = scene.canvas.clientWidth, h = scene.canvas.clientHeight;
  const c = pickCartesian(new C.Cartesian2(w / 2, h / 2));
  const near = c && C.Cartesian3.distance(camera.positionWC, c) < 4e5;
  if (force || near) {
    terrainProvider = makeTerrainProvider();
    if ($('l-terrain').checked) viewer.terrainProvider = terrainProvider;
  } else {
    terrainProvider = makeTerrainProvider();   // next swap (or terrain toggle) picks it up
  }
  placeNames();
}
$('l-dtm').onchange = () => { dtmOn = $('l-dtm').checked; refreshTerrain(true); };
if (!dtm) {
  $('l-dtm').checked = false; $('l-dtm').disabled = true; $('row-dtm').classList.add('disabled');
  $('dtm-meta').textContent = 'Not found. Run fetch-ctx-dtm.sh to download it (9.7 MB, this site only).';
}
$('l-detail').onchange = () => { detailOn = $('l-detail').checked; if (cells.size) refreshTerrain(true); };
bind('l-viking', on => { vikingLayer.show = on; });
bind('l-themis', on => { themisLayer.show = on; });
function applyCtxGlobal() {
  const on = $('l-ctxg').checked, colour = $('l-ctx-colour').checked;
  ctxColourGlobalLayer.show = on && colour;
  ctxGlobalLayer.show = on && !colour;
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
  if (elevLayer) elevLayer.show = $('l-elev').checked;                         // Jezero's hillshaded 1° box
  $('row-tint').classList.toggle('disabled', !$('l-elev').checked);
}
// Heights in the current view (or the selected site), 2nd–98th percentile, so the colours always span it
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
    : mode === 'zone' ? `Stretched to ${shownEz ? shownEz.name : 'Jezero'} (2nd–98th percentile).`
    : 'Stretched to the heights in view (2nd–98th percentile); updates as you move.');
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
  `MRO Context Camera orthomosaic (USGS for Mars 2020), 6 m/px, ${CTX_PX.w} × ${CTX_PX.h} px, ≈${ctxEW.toFixed(0)} × ${ctxNS.toFixed(0)} km.`;

// ---------- Legend ----------
const grad = STOPS.map(([t, [r, g, b]]) => `rgb(${r},${g},${b}) ${t * 100}%`).join(',');
$('lg-bar').style.background = `linear-gradient(to right, ${grad})`;
$('lg-ticks').innerHTML = [min, (min + max) / 2, max].map(v => `<span>${Math.round(v)}</span>`).join('');

// ---------- Site panel ----------
const siteElev = sampleDem(SITE.lon, SITE.lat);
$('site-dl').innerHTML = `
  <dt>Latitude</dt><dd>${fmtLat(SITE.lat)}</dd>
  <dt>Longitude</dt><dd>${fmtLon(SITE.lon)}</dd>
  <dt>Elevation ${badge('src', 'MOLA')}</dt><dd>${siteElev === siteElev ? fmtM(siteElev) : '—'}
    <small>At the marker, bilinear between 463 m DEM posts. Relative to the MOLA areoid.</small></dd>
  <div class="kicker" style="grid-column:1/-1">Terrain (DEM)</div>
  <dt>Dataset</dt><dd>MGS MOLA MEGDR<small>NASA PDS Geosciences Node</small></dd>
  <dt>Resolution</dt><dd>463 m/px<small>128 px/degree</small></dd>
  <dt>Coverage</dt><dd>${BOX.w.toFixed(2)}–${BOX.e.toFixed(2)}° E<br>${BOX.s.toFixed(2)}–${BOX.n.toFixed(2)}° N
    <small>1° × 1° crop, ≈${demEW.toFixed(0)} × ${demNS.toFixed(0)} km${dem ? `, ${dem.w} × ${dem.h} px` : ' · not loaded'}</small></dd>
  <dt>Elevation range</dt><dd>${dem ? `${fmtM(min)} to ${fmtM(max)}` : '—'}<small>Within this crop</small></dd>
  <div class="kicker" style="grid-column:1/-1">Imagery (CTX)</div>
  <dt>Dataset</dt><dd>MRO CTX orthomosaic<small>Mars 2020 TRN, USGS Astrogeology</small></dd>
  <dt>Resolution</dt><dd>6 m/px<small>${CTX_PX.w} × ${CTX_PX.h} px</small></dd>
  <dt>Coverage</dt><dd>${CTX.w.toFixed(2)}–${CTX.e.toFixed(2)}° E<br>${CTX.s.toFixed(2)}–${CTX.n.toFixed(2)}° N
    <small>≈${ctxEW.toFixed(0)} × ${ctxNS.toFixed(0)} km${ctxLayer ? '' : ' · not loaded'}</small></dd>
  <dt>Marker in CTX</dt><dd>${inBox(CTX, SITE.lon, SITE.lat) ? 'Yes' : 'No'}</dd>
  <dt>Relief here</dt><dd>${dtm ? 'CTX DTM 20 m' : 'MOLA 463 m'}<small>${dtm
    ? 'Mars 2020 CTX elevation model, same footprint as the image' : 'Run fetch-ctx-dtm.sh for 20 m relief'}</small></dd>`;

// ---------- Exploration Zones ----------
// NASA's candidate human landing sites with a USGS CTX mosaic each (fetch-ez-sites.sh). Jezero is skipped
// here: it has its own, more detailed data. Markers and labels are primitives so the de-clutter can
// manage them; each site's ~80 m texture is only added while the camera is within EZ_NEAR.
let ezSites = [];
try {
  const r = await fetch('data/sites/sites.json', { cache: 'no-cache' });
  if (r.ok) ezSites = (await r.json()).filter(s => s.id !== 'jezero');
  else console.info('[smoke] Optional sites.json not found: HTTP ' + r.status);
} catch (e) {
  console.info('[smoke] Optional sites.json not loaded:', e.message);
}
const ezLabels = scene.primitives.add(new C.LabelCollection({ scene }));
const ezPoints = scene.primitives.add(new C.PointPrimitiveCollection());
const EZ_COLOR = C.Color.fromCssColorString('#5fe0ff');
for (const s of ezSites) {
  s.lon = (s.w + s.e) / 2; s.lat = (s.s + s.n) / 2;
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
          const prov = await C.SingleTileImageryProvider.fromUrl(`data/${part.file}`, {
            rectangle: C.Rectangle.fromDegrees(part.w - qx, part.s - qy, part.e + qx, part.n + qy), ellipsoid: ell,
            credit: 'Exploration Zone CTX mosaics: NASA/JPL/MSSS, USGS Astrogeology' });
          const layer = new C.ImageryLayer(prov);
          viewer.imageryLayers.add(layer, viewer.imageryLayers.indexOf(ctxGlobalLayer));
          s.layers.push(layer);
          await new Promise(r => setTimeout(r, 250));                     // spread the texture uploads out
        }
        // Then the full-resolution stream for the whole zone, on top (colour mode only)
        if (want.key.startsWith('detail') && s.layerKey === want.key && s === shownEz && $('l-ez-stream').checked) {
          const layer = new C.ImageryLayer(new ZoneStreamProvider(s));
          viewer.imageryLayers.add(layer, viewer.imageryLayers.indexOf(ctxGlobalLayer));
          s.layers.push(layer);
        }
      } catch (e) { s.failed = true; } finally { s.loading = false; }
    }
  }
}
$('l-ez-img').onchange = updateEzImagery;
$('l-ez-stream').onchange = updateEzImagery;
// Also re-check every second: a fly-to doesn't always end with a moveEnd once it has settled
setInterval(() => { if (shownEz || ezSites.some(s => s.layers)) updateEzImagery(); }, 1000);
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
function latBand(lat) { const a = Math.abs(lat); return a < 30 ? 'Equatorial (<30°)' : a < 60 ? 'Mid-latitude (30–60°)' : 'High-latitude (>60°)'; }
async function loadZoneDem(s) {
  if (zoneDem.id === s.id || !s.dem200) return;
  const t0 = performance.now();
  try {
    toast(`Loading ${s.dem20 ? '200 m and 20 m' : '200 m'} elevation for ${s.name}…`);
    const layers = [];
    for (const [d, Type, feather] of [[s.dem200, Int16Array, 0.05], [s.dem20, Float32Array, 0.02]]) {
      if (!d) continue;
      const data = await fetchGrid(`data/${d.file}`, Type);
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
    if (shownEz === s) toast(`Loading 463 m MOLA terrain for ${s.name} (${nx} × ${ny}°)…`);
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
    <dt>Extent</dt><dd>${fmtLon(s.w).replace(/\.\d+/, m => m.slice(0, 3))} – ${fmtLon(s.e).replace(/\.\d+/, m => m.slice(0, 3))}<br>${
      fmtLat(s.s).replace(/\.\d+/, m => m.slice(0, 3))} – ${fmtLat(s.n).replace(/\.\d+/, m => m.slice(0, 3))}<small>≈${kmW.toFixed(0)} × ${kmH.toFixed(0)} km</small></dd>
    <dt>Area</dt><dd>≈${Math.round(kmW * kmH * s.coverage).toLocaleString('en-US')} km²<small>Imaged part of the bounding box</small></dd>
    <dt>Latitude band</dt><dd style="font-family:inherit">${latBand(s.lat)}</dd>
    <dt>From Jezero</dt><dd>${Math.round(gcKm(SITE.lon, SITE.lat, s.lon, s.lat)).toLocaleString('en-US')} km<small>Great-circle distance</small></dd>
    <div class="kicker">Terrain ${badge('src', zoneDem.id === s.id ? 'HRSC + MOLA' : 'MOLA')}</div>
    <dt>At the centre</dt><dd>${fmtM(z)}</dd>
    <dt>Range</dt><dd>${fmtM(st.lo.z)} to ${fmtM(st.hi.z)}<small>Relief ${fmtM(st.hi.z - st.lo.z)} · mean ${fmtM(st.mean)}</small></dd>
    <dt>Mean slope ${badge('der', 'DERIVED')}</dt><dd>${st.slope.toFixed(1)}°<small>Over ~${st.spacingKm.toFixed(0)} km steps; local slopes are steeper</small></dd>
    <dt>Source</dt><dd style="font-family:inherit">${st.res}<small>41 × 41 samples across the zone</small></dd>
    ${s.dem20 ? `<dt>20 m elevation</dt><dd style="font-family:inherit">${s.dem20.source.replace(/, 1 m, read at 20 m$/, '')}<small>${
      Math.round(gcKm(s.dem20.box.w, (s.dem20.box.s + s.dem20.box.n) / 2, s.dem20.box.e, (s.dem20.box.s + s.dem20.box.n) / 2))} × ${
      Math.round(gcKm(s.dem20.box.w, s.dem20.box.s, s.dem20.box.w, s.dem20.box.n))} km, 1 m HiRISE stereo read at 20 m, like Jezero's 20 m DTM</small></dd>` : ''}
    <div class="kicker">Named features (IAU)</div>
    <dt>Inside the zone</dt><dd style="font-family:inherit">${st.inside.length ? `${st.inside.length}: ${typeList}` : 'None named'}</dd>
    ${st.inside.length ? `<dt>Largest</dt><dd style="font-family:inherit">${biggest}</dd>` : ''}
    <div class="kicker">Imagery</div>
    <dt>CTX mosaic</dt><dd>~${s.native_m.toFixed(0)} m/px<small>USGS block-adjusted mosaic of NASA MRO CTX images</small></dd>
    <dt>Shown here</dt><dd>~${(s.detail && $('l-ctx-colour').checked ? s.detail.tex_m : s.tex_m).toFixed(0)} m/px<small>${
      s.detail && $('l-ctx-colour').checked ? `${s.detail.px[0]} × ${s.detail.px[1]} px, in 4 parts, coloured with Viking` : `${s.px[0]} × ${s.px[1]} px reduced level`}</small></dd>
    <dt>Coverage</dt><dd>${Math.round(s.coverage * 100)}%<small>Of the zone's bounding box</small></dd>
    ${s.hires ? `<dt>Full-resolution patch</dt><dd>~${s.hires.tex_m.toFixed(0)} m/px<small>${
      Math.round(gcKm(s.hires.w, (s.hires.s + s.hires.n) / 2, s.hires.e, (s.hires.s + s.hires.n) / 2))} × ${Math.round(gcKm(s.hires.w, s.hires.s, s.hires.w, s.hires.n))} km at native CTX resolution, like Jezero's; white dashed box${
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
  $('explore').textContent = tour.on ? '■ Stop Guided Tour' : `▶ Explore ${s.name} (Guided Tour)`;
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
    $('explore').textContent = '▶ Explore Jezero (Guided Tour)';
    $('camsel').value = 'overview'; siteView('overview');
  }
  else flyToEz(ezSites.find(s => s.id === id));
};

// ---------- Place names ----------
// IAU/USGS Gazetteer (fetch-names.sh). Each name shows once the camera is within ~12x its feature's
// diameter (120 km minimum). Jezero is skipped: the site marker already labels it.
let names = [];
try {
  const r = await fetch('data/mars_names.json');
  if (r.ok) names = await r.json();
  else console.info('[smoke] Optional mars_names.json not found: HTTP ' + r.status);
} catch (e) {
  console.info('[smoke] Optional mars_names.json not loaded:', e.message);
}
const nameLabels = scene.primitives.add(new C.LabelCollection({ scene }));
const nameRefs = [];
for (let i = 0; i < names.length; i++) {
  const f = names[i];
  if (f.n === 'Jezero') continue;
  // A zone marker with the same name nearby (e.g. Gale) already labels it
  if (ezSites.some(s => s.name === f.n && Math.abs(s.lat - f.lat) < 3 && Math.abs(s.lon - f.lon) < 3)) continue;
  const big = f.d >= 1000, mid = f.d >= 150;
  nameRefs.push([nameLabels.add({
    id: { featureIdx: i }, text: big ? f.n.toUpperCase() : f.n,
    font: big ? '600 14px Roboto, system-ui, sans-serif' : mid ? '600 13px Roboto, system-ui, sans-serif' : '12px Roboto, system-ui, sans-serif',
    fillColor: big ? C.Color.fromCssColorString('#ffe9a8') : C.Color.WHITE,
    outlineColor: C.Color.BLACK, outlineWidth: 3, style: C.LabelStyle.FILL_AND_OUTLINE,
    horizontalOrigin: C.HorizontalOrigin.CENTER, verticalOrigin: C.VerticalOrigin.CENTER,
    disableDepthTestDistance: 3e5, show: false,
  }), f, Math.min(Math.max(f.d * 12000, 120e3), 9.5e6), big ? 9 : mid ? 8 : 7]);   // label, feature, max distance, px per char
}
// Put each label on the rendered surface (terrain height x exaggeration, plus a little lift)
function placeNames() {
  placeSites();
  const exag = scene.verticalExaggeration, on = $('l-terrain').checked;
  for (const [label, f] of nameRefs)
    label.position = C.Cartesian3.fromDegrees(f.lon, f.lat, (on ? height(f.lon, f.lat) * exag : 0) + 400, ell);
}
placeNames();
nameLabels.show = $('l-names').checked;
$('l-names').onchange = () => { nameLabels.show = $('l-names').checked; declutter(true); };

// De-clutter: Cesium draws every label even when they overlap. Each time the view changes, show labels in
// priority order (site marker, then larger features first) and hide any that would overlap one already
// placed, sit behind the planet, or be farther than their feature's display distance. The grid uses the
// result to keep its labels clear of names.
let labelRects = [];
const rectsOverlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const lastView = new C.Matrix4();
function declutter(force) {
  if (!force && C.Matrix4.equalsEpsilon(lastView, camera.viewMatrix, 1e-9)) return;
  C.Matrix4.clone(camera.viewMatrix, lastView);
  const w = scene.canvas.clientWidth, h = scene.canvas.clientHeight;
  const occ = scene.mode === C.SceneMode.SCENE3D ? new C.EllipsoidalOccluder(ell, camera.positionWC) : null;
  const rects = [];
  const sitePos = C.Cartesian3.fromDegrees(SITE.lon, SITE.lat, ($('l-terrain').checked ? height(SITE.lon, SITE.lat) * scene.verticalExaggeration : 0), ell);
  const sp = C.SceneTransforms.worldToWindowCoordinates(scene, sitePos);
  if (sp) rects.push({ x: sp.x - 34, y: sp.y - 34, w: 68, h: 44 });      // "Jezero" label + marker
  // Exploration Zone labels next, ahead of ordinary place names
  const ezOn = $('l-ez').checked;
  for (const s of ezSites) {
    let show = false;
    if (ezOn && (!occ || occ.isPointVisible(C.Cartesian3.fromDegrees(s.lon, s.lat, 0, ell)))) {
      const p = C.SceneTransforms.worldToWindowCoordinates(scene, s.label.position);
      if (p && p.x > -60 && p.y > -10 && p.x < w + 60 && p.y < h + 10) {
        const tw = s.name.length * 8 + 8, r = { x: p.x - tw / 2, y: p.y - 26, w: tw, h: 32 };
        if (!rects.some(q => rectsOverlap(q, r))) { rects.push(r); show = true; }
      }
    }
    s.label.show = show;
  }
  const namesOn = $('l-names').checked;
  for (const [label, f, far, cw] of nameRefs) {
    let show = false;
    if (namesOn && C.Cartesian3.distance(camera.positionWC, label.position) < far &&
        (!occ || occ.isPointVisible(C.Cartesian3.fromDegrees(f.lon, f.lat, 0, ell)))) {
      const p = C.SceneTransforms.worldToWindowCoordinates(scene, label.position);
      if (p && p.x > -40 && p.y > -10 && p.x < w + 40 && p.y < h + 10) {
        const tw = label.text.length * cw + 8, r = { x: p.x - tw / 2, y: p.y - 9, w: tw, h: 18 };
        if (!rects.some(q => rectsOverlap(q, r))) { rects.push(r); show = true; }
      }
    }
    label.show = show;
  }
  labelRects = rects;
}
let lastDeclutter = 0;
scene.postRender.addEventListener(() => {
  const now = performance.now();
  if (now - lastDeclutter > 120) { lastDeclutter = now; declutter(); }
});
if (!names.length) {
  $('names-meta').textContent = 'Not found. Run fetch-names.sh to download them.';
  $('l-names').checked = false; $('l-names').disabled = true; $('row-names').classList.add('disabled');
}
// Great-circle distance on the Mars sphere, km
function gcKm(lon1, lat1, lon2, lat2) {
  const r = Math.PI / 180, a = Math.sin((lat2 - lat1) * r / 2) ** 2 +
    Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin((lon2 - lon1) * r / 2) ** 2;
  return 2 * R_MARS / 1000 * Math.asin(Math.min(1, Math.sqrt(a)));
}
let shownFeature = null;
function showFeature(i) {
  const f = names[i];
  shownFeature = f;
  $('feat-name').textContent = f.n;
  $('feat-sub').textContent = `${f.t}${f.q ? ' · ' + f.q + ' quadrangle' : ''}`;
  $('feat-dl').innerHTML = `
    <dt>Type</dt><dd>${f.t}</dd>
    <dt>Diameter</dt><dd>${f.d ? f.d.toLocaleString('en-US') + ' km' : '—'}</dd>
    <dt>Centre</dt><dd>${fmtLat(f.lat)}<br>${fmtLon(f.lon)}</dd>
    <dt>Named after</dt><dd style="font-family:inherit">${f.o ? f.o.replace(/</g, '&lt;') : '—'}</dd>
    <dt>Status</dt><dd style="font-family:inherit">${f.a}${f.y ? ', ' + f.y : ''}</dd>
    <dt>Source</dt><dd style="font-family:inherit">IAU / USGS Gazetteer of Planetary Nomenclature</dd>`;
  $('feat-link').href = f.u || 'https://planetarynames.wr.usgs.gov/';
  $('feat').hidden = false;
}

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
// The named feature the point lies in (smallest containing one), and the nearest other one
function nearestNames(lon, lat) {
  if (!names.length) return '';
  let inside = null, near = null, nearD = Infinity;
  for (const f of names) {
    const d = gcKm(lon, lat, f.lon, f.lat);
    if (f.d && d <= f.d / 2) { if (!inside || f.d < inside.f.d) inside = { f, d }; }
    else if (d < nearD) { nearD = d; near = f; }
  }
  const nm = f => `${f.n.replace(/</g, '&lt;')}<small>${f.t}${f.d ? ', ' + f.d.toLocaleString('en-US') + ' km' : ''}</small>`;
  return (inside ? `<dt>Inside</dt><dd style="font-family:inherit">${nm(inside.f)}</dd>` : '') +
    (near ? `<dt>Nearest name</dt><dd style="font-family:inherit">${near.n.replace(/</g, '&lt;')}<small>${near.t}, ${
      Math.round(nearD).toLocaleString('en-US')} km from the centre</small></dd>` : '');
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
    orbit.heading += 0.00035 * Math.min(now - lastOrbitT, 50);   // ~20°/s
    camera.lookAt(orbit.target, new C.HeadingPitchRange(orbit.heading, orbit.pitch, orbit.range));
  }
  lastOrbitT = now;
});
for (const ev of ['pointerdown', 'wheel']) scene.canvas.addEventListener(ev, stopOrbit, { capture: true });
$('insp-fly').onclick = () => inspected && flyToPoint(inspected.lon, inspected.lat);
$('insp-orbit').onclick = () => orbit ? stopOrbit() : inspected && startOrbit(inspected.lon, inspected.lat);

// Controls hint: shown at start, hidden after the first double-click or its ×; "?" brings it back
$('hint-x').onclick = () => { $('hint').hidden = true; };
$('help-btn').onclick = () => { $('hint').hidden = !$('hint').hidden; };

const VIEW_JEZERO = { lon: SITE.lon, lat: SITE.lat - 1.25, h: 45000, heading: 0, pitch: -30 };
const VIEW_JEZERO_2D = { lon: SITE.lon, lat: SITE.lat, h: 160000 };
const VIEW_GLOBE = { lon: SITE.lon, lat: SITE.lat, h: 12e6, pitch: -90 };
const goJezero = () => fly(scene.mode === C.SceneMode.SCENE2D ? VIEW_JEZERO_2D : VIEW_JEZERO);
// Camera presets for whichever site is selected under View → Site (Jezero or an Exploration Zone).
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
  $('exv').textContent = `${(+v).toFixed(1)}×`;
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
// Redrawn when the camera stops: lines over the visible area at a spacing picked from the altitude,
// labelled along the parallel and meridian through the view centre. East longitude 0–360°.
const gridDS = new C.CustomDataSource('grid');
viewer.dataSources.add(gridDS);
const GRID_STEPS = [30, 15, 10, 5, 2, 1, 0.5, 0.25];
const gridColor = C.Color.WHITE.withAlpha(0.35);
const fmtGridLat = v => `${Math.abs(+v.toFixed(2))}°${v > 0 ? 'N' : v < 0 ? 'S' : ''}`;
const fmtGridLon = v => `${+(((v % 360) + 360) % 360).toFixed(2)}°E`;
function drawGrid() {
  gridDS.entities.removeAll();
  if (!$('l-grid').checked) return;
  const w = scene.canvas.clientWidth, hgt = scene.canvas.clientHeight;
  const centre = pickDeg(new C.Cartesian2(w / 2, hgt / 2));
  const alt = centre ? C.Cartesian3.distance(camera.positionWC, C.Cartesian3.fromDegrees(centre.lon, centre.lat, 0, ell))
                     : camera.positionCartographic.height;
  const r = camera.computeViewRectangle(ell);
  let W = -180, E = 180, S = -90, N = 90;
  if (r && r.east > r.west) { W = C.Math.toDegrees(r.west); E = C.Math.toDegrees(r.east); }
  if (r) { S = C.Math.toDegrees(r.south); N = C.Math.toDegrees(r.north); }
  // In low, tilted views the view rectangle reaches the horizon (tens of degrees), so also clip to a
  // window around the view centre sized by altitude (±3 altitudes, at ~59 km per degree)
  if (centre) {
    const half = Math.min(90, Math.max(0.05, alt / 1000 / 59.3 * 3));
    const halfLon = Math.min(180, half / Math.max(Math.cos(centre.lat * Math.PI / 180), 0.1));
    W = Math.max(W, centre.lon - halfLon); E = Math.min(E, centre.lon + halfLon);
    S = Math.max(S, centre.lat - half); N = Math.min(N, centre.lat + half);
    if (E <= W) { W = centre.lon - halfLon; E = centre.lon + halfLon; }
  }
  // Spacing from the altitude, then coarsened until at most ~24 lines cross the view each way
  let k = alt > 6e6 ? 0 : alt > 2.5e6 ? 1 : alt > 1.2e6 ? 2 : alt > 5e5 ? 3 : alt > 2e5 ? 4 : alt > 8e4 ? 5 : alt > 3.5e4 ? 6 : 7;
  while (k > 0 && Math.max((E - W) / GRID_STEPS[k], (N - S) / GRID_STEPS[k]) > 24) k--;
  const step = GRID_STEPS[k];
  const s = Math.max(Math.floor(S / step) * step, -88), n = Math.min(Math.ceil(N / step) * step, 88);
  const wl = Math.floor(W / step) * step, el = Math.ceil(E / step) * step;
  const cLat = centre ? Math.min(Math.max(centre.lat, s), n) : 0, cLon = centre ? centre.lon : (W + E) / 2;
  // Skip labels that would be off-screen or crowd one already placed (parallels bunch up toward the horizon)
  const placed = [], exag = scene.verticalExaggeration, onT = $('l-terrain').checked;
  const lbl = (text, lon, lat, below) => {
    const p = C.SceneTransforms.worldToWindowCoordinates(scene,
      C.Cartesian3.fromDegrees(lon, lat, onT ? height(lon, lat) * exag : 0, ell));
    const r = { x: p?.x - 24, y: p?.y - 9, w: 48, h: 18 };
    if (!p || p.x < 0 || p.y < 0 || p.x > w || p.y > hgt || placed.some(q => Math.hypot(q.x - p.x, q.y - p.y) < 22) ||
        labelRects.some(q => rectsOverlap(q, r))) return;
    placed.push(p);
    addLbl(text, lon, lat, below);
  };
  const addLbl = (text, lon, lat, below) => gridDS.entities.add({ position: C.Cartesian3.fromDegrees(lon, lat, 0, ell),
    label: { text, font: '500 11px Roboto, system-ui, sans-serif', fillColor: C.Color.WHITE, showBackground: true,
             backgroundColor: C.Color.BLACK.withAlpha(0.45), backgroundPadding: new C.Cartesian2(4, 2),
             pixelOffset: new C.Cartesian2(below ? 0 : 6, below ? 10 : 0),
             horizontalOrigin: below ? C.HorizontalOrigin.CENTER : C.HorizontalOrigin.LEFT,
             heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY } });
  for (let lon = wl; lon <= el + 1e-9; lon += step) {
    gridDS.entities.add({ polyline: { positions: C.Cartesian3.fromDegreesArray([lon, s, lon, n], ell),
      width: 1, material: gridColor, clampToGround: true } });
    lbl(fmtGridLon(lon), lon, cLat, true);
  }
  for (let lat = s; lat <= n + 1e-9; lat += step) {
    const pts = [];
    for (let lon = wl; lon <= el + 1e-9; lon += Math.max(step / 4, (el - wl) / 90)) pts.push(lon, lat);
    pts.push(el, lat);
    gridDS.entities.add({ polyline: { positions: C.Cartesian3.fromDegreesArray(pts, ell),
      width: 1, material: gridColor, clampToGround: true, arcType: C.ArcType.RHUMB } });
    lbl(fmtGridLat(lat), cLon, lat, false);
  }
}
$('l-grid').onchange = drawGrid;

// ---------- Sharper terrain on demand ----------
const toast = (msg, ms) => {
  $('toast').textContent = msg; $('toast').hidden = !msg;
  clearTimeout(toast.t); if (msg && ms) toast.t = setTimeout(() => { $('toast').hidden = true; }, ms);
};
let detailBusy = false;
async function maybeLoadDetail() {
  if (detailBusy || !detailOn || !$('l-terrain').checked) return;
  const w = scene.canvas.clientWidth, h = scene.canvas.clientHeight;
  const c = pickDeg(new C.Cartesian2(w / 2, h / 2));
  if (!c || Math.abs(c.lat) > 84) return;
  const lon = ((c.lon + 540) % 360) - 180;
  const alt = C.Cartesian3.distance(camera.positionWC, C.Cartesian3.fromDegrees(lon, c.lat, 0, ell));
  if (alt > 1.5e6) return;
  // Inside the selected zone the 200 m elevation (fetch-ez-dem.sh) is already finer than these cells
  const zb = zoneDem.layers[0]?.box;
  if (zb && lon > zb.w + 0.3 && lon < zb.e - 0.3 && c.lat > zb.s + 0.3 && c.lat < zb.n - 0.3) return;
  const i0 = Math.floor(lon) - 1, j0 = Math.floor(c.lat) - 1;
  let missing = 0;
  for (let a = 0; a < 3; a++) for (let b = 0; b < 3; b++) if (!cells.has(cellKey(i0 + a, j0 + b))) missing++;
  if (!missing) return;
  detailBusy = true;
  const span = `${fmtGridLat(j0)}–${fmtGridLat(j0 + 3)}, ${fmtGridLon(i0)}–${fmtGridLon(i0 + 3)}`;
  try {
    const t0 = performance.now();
    let added = 0;
    // The cell under the view centre first, so what you look at sharpens soonest; then its neighbours
    if (!cells.has(cellKey(i0 + 1, j0 + 1))) {
      toast(`Loading 463 m MOLA terrain at the view centre…`);
      added += await loadCells(i0 + 1, j0 + 1, 1, 1);
      if (added) refreshTerrain();
    }
    if (missing > 1 || !added) {
      toast(`Loading 463 m MOLA terrain around it: ${span}…`);
      const more = await loadCells(i0, j0, 3, 3);
      added += more;
      if (more) refreshTerrain();
    }
    toast(added ? `Sharper terrain loaded: ${span} (${((performance.now() - t0) / 1000).toFixed(1)} s)` : '', 3500);
  } catch (e) {
    toast(`Couldn't load sharper terrain (${e.message}). Showing the ~7 km global grid.`, 6000);
  } finally {
    detailBusy = false;
    setTimeout(maybeLoadDetail, 0);   // the camera may have moved on while this area loaded
  }
}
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
    text: `Looking north-west across the floor. In this 1° crop, MOLA elevations run from ${fmtM(min)} to
           ${fmtM(max)} relative to the areoid. Shading is a hillshade derived from the same DEM.` },
  { title: 'Western delta in CTX imagery', aim: { lon: 77.40, lat: 18.50, range: 20000, heading: 270, pitch: -35 },
    layers: { 'l-elev': false, 'l-ctx': true },
    text: `The fan-shaped delta deposit on the crater's western side, seen in CTX 6 m imagery (MRO, mosaic by USGS
           for Mars 2020), colourised with Viking unless you switch that off. The relief under it is 463 m MOLA, so the delta's form here comes from the image, not the terrain.` },
  { title: 'Perseverance landing area', aim: { lon: LANDING.lon, lat: LANDING.lat, range: 12000, heading: 0, pitch: -50 },
    layers: { 'l-elev': false, 'l-ctx': true }, landing: true,
    text: `NASA's Perseverance rover landed near ${LANDING.lat.toFixed(2)}° N, ${LANDING.lon.toFixed(2)}° E on
           18 February 2021 (NASA-reported, rounded). At 6 m/px, CTX shows the terrain; rover-scale detail would need HiRISE.` },
  { title: 'Exploration zone and data coverage', aim: { lon: 77.6, lat: 18.4, range: 450000, heading: 0, pitch: -90 },
    layers: { 'l-zone': true, 'l-cov': true },
    text: `Yellow: the 100 km exploration zone. Blue: the MOLA DEM crop (≈${demEW.toFixed(0)} × ${demNS.toFixed(0)} km).
           White dashed: the CTX footprint (≈${ctxEW.toFixed(0)} × ${ctxNS.toFixed(0)} km). Beyond the crop, relief is the coarse ~7 km global MOLA grid.` },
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
      text: `${fmtM(st.lo.z)} at ${fmtLat(st.lo.lat)}, ${fmtLon(st.lo.lon)} (41 × 41 MOLA samples across the zone). Nearest named feature: ${near(st.lo.lon, st.lo.lat)}.` },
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
  $('t-play').textContent = '❚❚'; $('t-play').setAttribute('aria-label', 'Pause');
  $('tour').hidden = false;
  $('explore').textContent = '■ Stop Guided Tour';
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
  $('explore').textContent = `▶ Explore ${shownEz ? shownEz.name : 'Jezero'} (Guided Tour)`;
}
$('explore').onclick = () => tour.on ? stopTour() : startTour();
$('t-exit').onclick = stopTour;
$('t-next').onclick = () => showStep(tour.i + 1);
$('t-prev').onclick = () => showStep(tour.i - 1);
$('t-play').onclick = () => {
  tour.playing = !tour.playing;
  $('t-play').textContent = tour.playing ? '❚❚' : '▶︎';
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
  const m = search.value.match(/(-?\d+(?:\.\d+)?)\s*°?\s*[NS]?\s*[,\s]\s*(-?\d+(?:\.\d+)?)/i);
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
status(`MOLA ${dem ? `${dem.w}×${dem.h}` : 'missing'} · names ${names.length} · global ${globalDem ? `${globalDem.w}×${globalDem.h}` : 'missing'} · CTX ${ctxLayer ? `${CTX_PX.w}×${CTX_PX.h}` : 'missing'} · Cesium ${C.VERSION}`);
if (!globalDem) $('terrain-meta').textContent =
  '3D relief for the Jezero crop only (463 m/px). Global grid not found: run fetch-mola-global.sh. Elsewhere the globe is a flat placeholder.';
window.smoke = { viewer, dem: dem ? { min, max, mean } : null, inspect, startTour, stopTour, showStep, tour, setTool, ezSites, updateEzImagery };
