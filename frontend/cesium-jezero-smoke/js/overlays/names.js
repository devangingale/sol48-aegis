import { NAMES_URL, R_MARS, SITE } from '../config.js';
import { viewer, scene, camera, ell, $, fmtLat, fmtLon } from '../core/viewer.js';
import { height } from '../core/terrain.js';

const C = window.Cesium;

export let names = [];
export const nameLabels = scene.primitives.add(new C.LabelCollection({ scene }));
export const nameRefs = [];

export async function loadNames(ezSites = []) {
  try {
    const r = await fetch(NAMES_URL);
    if (r.ok) {
      names = await r.json();
    } else {
      console.info('[smoke] Optional mars_names.json not found: HTTP ' + r.status);
    }
  } catch (e) {
    console.info('[smoke] Optional mars_names.json not loaded:', e.message);
  }

  for (let i = 0; i < names.length; i++) {
    const f = names[i];
    if (f.n === 'Jezero') continue;
    if (ezSites.some(s => s.name === f.n && Math.abs(s.lat - f.lat) < 3 && Math.abs(s.lon - f.lon) < 3)) continue;
    const big = f.d >= 1000, mid = f.d >= 150;
    nameRefs.push([
      nameLabels.add({
        id: { featureIdx: i }, text: big ? f.n.toUpperCase() : f.n,
        font: big ? '600 14px Roboto, system-ui, sans-serif' : mid ? '600 13px Roboto, system-ui, sans-serif' : '12px Roboto, system-ui, sans-serif',
        fillColor: big ? C.Color.fromCssColorString('#ffe9a8') : C.Color.WHITE,
        outlineColor: C.Color.BLACK, outlineWidth: 3, style: C.LabelStyle.FILL_AND_OUTLINE,
        horizontalOrigin: C.HorizontalOrigin.CENTER, verticalOrigin: C.VerticalOrigin.CENTER,
        disableDepthTestDistance: 3e5, show: false,
      }),
      f,
      Math.min(Math.max(f.d * 12000, 120e3), 9.5e6),
      big ? 9 : mid ? 8 : 7
    ]);
  }

  if (!names.length) {
    const meta = $('names-meta');
    if (meta) meta.textContent = 'Not found. Run fetch-names.sh to download them.';
    if ($('l-names')) {
      $('l-names').checked = false;
      $('l-names').disabled = true;
      $('row-names')?.classList.add('disabled');
    }
  }

  nameLabels.show = $('l-names')?.checked || false;
  return names;
}

export function placeNames(placeSitesCallback, heightFn = height) {
  if (placeSitesCallback) placeSitesCallback();
  const exag = scene.verticalExaggeration, on = $('l-terrain')?.checked;
  for (const [label, f] of nameRefs) {
    label.position = C.Cartesian3.fromDegrees(f.lon, f.lat, (on ? heightFn(f.lon, f.lat) * exag : 0) + 400, ell);
  }
}

export let labelRects = [];
export const rectsOverlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const lastView = new C.Matrix4();

export function declutter(ezSites = [], force = false, heightFn = height) {
  if (!force && C.Matrix4.equalsEpsilon(lastView, camera.viewMatrix, 1e-9)) return;
  C.Matrix4.clone(camera.viewMatrix, lastView);
  const w = scene.canvas.clientWidth, h = scene.canvas.clientHeight;
  const occ = scene.mode === C.SceneMode.SCENE3D ? new C.EllipsoidalOccluder(ell, camera.positionWC) : null;
  const rects = [];
  const sitePos = C.Cartesian3.fromDegrees(SITE.lon, SITE.lat, ($('l-terrain')?.checked ? heightFn(SITE.lon, SITE.lat) * scene.verticalExaggeration : 0), ell);
  const sp = C.SceneTransforms.worldToWindowCoordinates(scene, sitePos);
  if (sp) rects.push({ x: sp.x - 34, y: sp.y - 34, w: 68, h: 44 });

  const ezOn = $('l-ez')?.checked;
  for (const s of ezSites) {
    let show = false;
    if (ezOn && (!occ || occ.isPointVisible(C.Cartesian3.fromDegrees(s.lon, s.lat, 0, ell)))) {
      const p = C.SceneTransforms.worldToWindowCoordinates(scene, s.label.position);
      if (p && p.x > -60 && p.y > -10 && p.x < w + 60 && p.y < h + 10) {
        const tw = s.name.length * 8 + 8, r = { x: p.x - tw / 2, y: p.y - 26, w: tw, h: 32 };
        if (!rects.some(q => rectsOverlap(q, r))) { rects.push(r); show = true; }
      }
    }
    if (s.label) s.label.show = show;
  }

  const namesOn = $('l-names')?.checked;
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

export function gcKm(lon1, lat1, lon2, lat2) {
  const r = Math.PI / 180, a = Math.sin((lat2 - lat1) * r / 2) ** 2 +
    Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin((lon2 - lon1) * r / 2) ** 2;
  return 2 * R_MARS / 1000 * Math.asin(Math.min(1, Math.sqrt(a)));
}

export let shownFeature = null;

export function showFeature(i) {
  const f = names[i];
  if (!f) return;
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

export function nearestNames(lon, lat) {
  if (!names.length) return '';
  let inside = null, near = null, nearD = Infinity;
  for (const f of names) {
    const d = gcKm(lon, lat, f.lon, f.lat);
    if (f.d && d <= f.d / 2) {
      if (!inside || f.d < inside.f.d) inside = { f, d };
    } else if (d < nearD) {
      nearD = d;
      near = f;
    }
  }
  const nm = f => `${f.n.replace(/</g, '&lt;')}<small>${f.t}${f.d ? ', ' + f.d.toLocaleString('en-US') + ' km' : ''}</small>`;
  return (inside ? `<dt>Inside</dt><dd style="font-family:inherit">${nm(inside.f)}</dd>` : '') +
    (near ? `<dt>Nearest name</dt><dd style="font-family:inherit">${near.n.replace(/</g, '&lt;')}<small>${near.t}, ${
      Math.round(nearD).toLocaleString('en-US')} km from the centre</small></dd>` : '');
}
