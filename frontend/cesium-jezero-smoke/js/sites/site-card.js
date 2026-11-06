import { SITE, BOX, CTX, CTX_PX, R_MARS } from '../config.js';
import { viewer, camera, ell, $, fmtLat, fmtLon, fmtM, inBox, boxKm, badge } from '../core/viewer.js';
import {
  height, dem, min, max, globalKm, dtm, sampleDem,
  zoneDem, buildMips, fetchGrid, refreshTerrain,
  detailOn, cellAt, cells, cellKey, loadCells, toast
} from '../core/terrain.js';
import { ctxLayer, ctxColourLayer, ctxGreyLayer, ZoneStreamProvider, ctxGlobalLayer } from '../core/layers.js';
import { names, gcKm, nearestNames } from '../overlays/names.js';
import { ezSites, ezBoxEnt, ezRingEnt, ezHiresEnt, ringAround, boxLine } from './markers.js';

const C = window.Cesium;

export let shownEz = null;

export function initSitePanel() {
  const [ctxEW, ctxNS] = boxKm(CTX), [demEW, demNS] = boxKm(BOX);
  if (ctxLayer) {
    const meta = $('ctx-meta');
    if (meta) meta.textContent = `MRO Context Camera orthomosaic (USGS for Mars 2020), 6 m/px, ${CTX_PX.w} × ${CTX_PX.h} px, ≈${ctxEW.toFixed(0)} × ${ctxNS.toFixed(0)} km.`;
  }

  const siteElev = sampleDem(SITE.lon, SITE.lat);
  const siteDl = $('site-dl');
  if (siteDl) {
    siteDl.innerHTML = `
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
  }
}

export function zoneStats(s) {
  const n = 41;
  let lo = { z: Infinity }, hi = { z: -Infinity }, sum = 0, cnt = 0, slopeSum = 0, slopeN = 0;
  const grid = [];
  for (let r = 0; r < n; r++) {
    const row = [], lat = s.n - (s.n - s.s) * r / (n - 1);
    for (let c = 0; c < n; c++) {
      const lon = s.w + (s.e - s.w) * c / (n - 1), z = height(lon, lat);
      row.push(z); sum += z; cnt++;
      if (z < lo.z) lo = { z, lon, lat };
      if (z > hi.z) hi = { z, lon, lat };
    }
    grid.push(row);
  }
  const dx = R_MARS * C.Math.toRadians((s.e - s.w) / (n - 1)) * Math.cos(C.Math.toRadians(s.lat)),
        dy = R_MARS * C.Math.toRadians((s.n - s.s) / (n - 1));
  for (let r = 1; r < n - 1; r++) {
    for (let c = 1; c < n - 1; c++) {
      const gx = (grid[r][c + 1] - grid[r][c - 1]) / (2 * dx),
            gy = (grid[r - 1][c] - grid[r + 1][c]) / (2 * dy);
      slopeSum += Math.atan(Math.hypot(gx, gy)) * 180 / Math.PI;
      slopeN++;
    }
  }
  const inside = names.filter(f => f.lon >= s.w && f.lon <= s.e && f.lat >= s.s && f.lat <= s.n);
  const types = {};
  for (const f of inside) types[f.t] = (types[f.t] || 0) + 1;
  let full = 0;
  for (let a = Math.floor(s.w); a <= Math.floor(s.e); a++) {
    for (let b = Math.floor(s.s); b <= Math.floor(s.n); b++) {
      if (cells.has(cellKey(a, b))) full++;
    }
  }
  const total = (Math.floor(s.e) - Math.floor(s.w) + 1) * (Math.floor(s.n) - Math.floor(s.s) + 1);
  return {
    lo, hi, mean: sum / cnt, slope: slopeSum / slopeN, spacingKm: Math.max(dx, dy) / 1000, inside, types,
    res: zoneDem.id === s.id ? `HRSC + MOLA ~${s.dem200.res_m} m${s.dem20 ? ', HiRISE DTM ~20 m where it covers' : ''}`
       : s.dem200 ? `MOLA ~${globalKm.toFixed(1)} km grid (200 m loading)`
       : full === total ? '463 m MOLA (preloaded)' : `MOLA ~${globalKm.toFixed(1)} km grid${full ? ' (463 m still loading)' : ''}`
  };
}

export function latBand(lat) {
  const a = Math.abs(lat);
  return a < 30 ? 'Equatorial (<30°)' : a < 60 ? 'Mid-latitude (30–60°)' : 'High-latitude (>60°)';
}

export async function loadZoneDem(s) {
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
    if (shownEz !== s) return;
    zoneDem.id = s.id;
    zoneDem.layers = layers;
    refreshTerrain(viewer, true);
    toast(`Sharper terrain ready for ${s.name} (${((performance.now() - t0) / 1000).toFixed(1)} s)`, 3000);
    showEz(s.id, true);
  } catch (e) {
    if (shownEz === s) toast(`Couldn't load the elevation for ${s.name} (${e.message}).`, 6000);
  }
}

export function clearZoneDem() {
  if (!zoneDem.layers.length) return;
  zoneDem.id = null;
  zoneDem.layers = [];
  refreshTerrain(viewer, true);
}

let preloadBusy = false;
export async function preloadZone(s) {
  if (s.dem200) return loadZoneDem(s);
  if (!detailOn || !$('l-terrain')?.checked || Math.abs(s.s) > 84 || Math.abs(s.n) > 84) return;
  const i0 = Math.floor(s.w), j0 = Math.floor(s.s), nx = Math.floor(s.e) - i0 + 1, ny = Math.floor(s.n) - j0 + 1;
  let missing = 0;
  for (let a = 0; a < nx; a++) {
    for (let b = 0; b < ny; b++) {
      if (!cells.has(cellKey(i0 + a, j0 + b))) missing++;
    }
  }
  if (!missing) return;

  while (preloadBusy) await new Promise(r => setTimeout(r, 500));
  preloadBusy = true;
  try {
    if (shownEz === s) toast(`Loading 463 m MOLA terrain for ${s.name} (${nx} × ${ny}°)…`);
    const t0 = performance.now();
    const added = await loadCells(i0, j0, nx, ny);
    if (added) refreshTerrain(viewer, true);
    if (shownEz === s) {
      toast(`Sharper terrain ready for ${s.name} (${((performance.now() - t0) / 1000).toFixed(0)} s)`, 3500);
      showEz(s.id, true);
    }
  } catch (e) {
    if (shownEz === s) toast(`Couldn't load sharper terrain for ${s.name} (${e.message}).`, 6000);
  } finally {
    preloadBusy = false;
  }
}

const EZ_NEAR = 2.5e6, EZ_FAR = 4e6;

export function ezWanted(s) {
  const colour = $('l-ctx-colour')?.checked;
  if (colour && s.detail) {
    return {
      key: (s.hires ? 'detail+hires' : 'detail') + ($('l-ez-stream')?.checked ? '+stream' : ''),
      parts: s.detail.quads.concat(s.hires ? s.hires.quads : [])
    };
  }
  const file = colour && s.file_colour ? s.file_colour : s.file;
  return { key: file, parts: [{ file, w: s.w, e: s.e, s: s.s, n: s.n, px: s.px }] };
}

export function dropEzLayers(s) {
  for (const l of s.layers || []) {
    l.imageryProvider?.destroy?.();
    viewer.imageryLayers.remove(l, true);
  }
  s.layers = null;
  s.layerKey = null;
}

export async function updateEzImagery() {
  const on = $('l-ez-img')?.checked && !$('l-ctxg')?.checked;
  for (const s of ezSites) {
    if (s !== shownEz && !s.layers) continue;
    const d = C.Cartesian3.distance(camera.positionWC, C.Cartesian3.fromDegrees(s.lon, s.lat, 0, ell));
    const want = ezWanted(s);
    if (s.layers && (!on || d > EZ_FAR || s !== shownEz || s.layerKey !== want.key)) dropEzLayers(s);
    if (on && s === shownEz && d < EZ_NEAR && !s.layers && !s.loading) {
      s.loading = true;
      s.layers = [];
      s.layerKey = want.key;
      try {
        for (const part of want.parts) {
          if (s.layerKey !== want.key || s !== shownEz) break;
          const qx = (part.e - part.w) / part.px[0], qy = (part.n - part.s) / part.px[1];
          const prov = await C.SingleTileImageryProvider.fromUrl(`data/${part.file}`, {
            rectangle: C.Rectangle.fromDegrees(part.w - qx, part.s - qy, part.e + qx, part.n + qy),
            ellipsoid: ell,
            credit: 'Exploration Zone CTX mosaics: NASA/JPL/MSSS, USGS Astrogeology'
          });
          const layer = new C.ImageryLayer(prov);
          viewer.imageryLayers.add(layer, ctxGlobalLayer ? viewer.imageryLayers.indexOf(ctxGlobalLayer) : undefined);
          s.layers.push(layer);
          await new Promise(r => setTimeout(r, 250));
        }
        if (want.key.startsWith('detail') && s.layerKey === want.key && s === shownEz && $('l-ez-stream')?.checked) {
          const layer = new C.ImageryLayer(new ZoneStreamProvider(s));
          viewer.imageryLayers.add(layer, ctxGlobalLayer ? viewer.imageryLayers.indexOf(ctxGlobalLayer) : undefined);
          s.layers.push(layer);
        }
      } catch (e) {
        s.failed = true;
      } finally {
        s.loading = false;
      }
    }
  }
}

export function showEz(id, statsOnly = false, isTourRunning = false) {
  const s = ezSites.find(x => x.id === id);
  if (!s) return;
  if (statsOnly && $('ez')?.hidden) return;
  shownEz = s;

  const kmW = R_MARS * C.Math.toRadians(s.e - s.w) * Math.cos(C.Math.toRadians(s.lat)) / 1000;
  const kmH = R_MARS * C.Math.toRadians(s.n - s.s) / 1000;
  const z = height(s.lon, s.lat);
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
    <dt>Shown here</dt><dd>~${(s.detail && $('l-ctx-colour')?.checked ? s.detail.tex_m : s.tex_m).toFixed(0)} m/px<small>${
      s.detail && $('l-ctx-colour')?.checked ? `${s.detail.px[0]} × ${s.detail.px[1]} px, in 4 parts, coloured with Viking` : `${s.px[0]} × ${s.px[1]} px reduced level`}</small></dd>
    <dt>Coverage</dt><dd>${Math.round(s.coverage * 100)}%<small>Of the zone's bounding box</small></dd>
    ${s.hires ? `<dt>Full-resolution patch</dt><dd>~${s.hires.tex_m.toFixed(0)} m/px<small>${
      Math.round(gcKm(s.hires.w, (s.hires.s + s.hires.n) / 2, s.hires.e, (s.hires.s + s.hires.n) / 2))} × ${Math.round(gcKm(s.hires.w, s.hires.s, s.hires.w, s.hires.n))} km at native CTX resolution, like Jezero's; white dashed box${
      $('l-ctx-colour')?.checked ? '' : '. Shown when "Colourise CTX with Viking" is on'}</small></dd>` : ''}
    ${nearestNames(s.lon, s.lat)}`;
  
  if ($('ez-link')) $('ez-link').href = s.source;
  $('ez').hidden = false;
  ezBoxEnt.polyline.positions = C.Cartesian3.fromDegreesArray([s.w, s.s, s.e, s.s, s.e, s.n, s.w, s.n, s.w, s.s], ell);
  ezBoxEnt.show = $('l-ez')?.checked || false;
  ezRingEnt.polyline.positions = C.Cartesian3.fromDegreesArray(ringAround(s.lon, s.lat, 100), ell);
  if (s.hires) ezHiresEnt.polyline.positions = boxLine(s.hires);
  ezHiresEnt.show = !!s.hires && ($('l-cov')?.checked || false);
  ezRingEnt.show = ($('l-ez')?.checked || false) && ($('l-zone')?.checked || false);
  $('explore').textContent = isTourRunning ? '■ Stop Guided Tour' : `▶ Explore ${s.name} (Guided Tour)`;

  if (statsOnly) return;
  updateEzImagery();
  preloadZone(s);
}

export function clearEz() {
  shownEz = null;
  $('ez').hidden = true;
  ezBoxEnt.show = false;
  ezRingEnt.show = false;
  ezHiresEnt.show = false;
  clearZoneDem();
}
