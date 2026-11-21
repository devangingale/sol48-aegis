import { viewer, scene, camera, ell, $, pickDeg } from '../core/viewer.js';
import { height } from '../core/terrain.js';

const C = window.Cesium;

export const gridDS = new C.CustomDataSource('grid');
viewer.dataSources.add(gridDS);

const GRID_STEPS = [30, 15, 10, 5, 2, 1, 0.5, 0.25];
const gridColor = C.Color.WHITE.withAlpha(0.35);

export const fmtGridLat = v => `${Math.abs(+v.toFixed(2))}°${v > 0 ? 'N' : v < 0 ? 'S' : ''}`;
export const fmtGridLon = v => `${+(((v % 360) + 360) % 360).toFixed(2)}°E`;

export function drawGrid(labelRects = [], rectsOverlap = null, heightFn = height) {
  gridDS.entities.removeAll();
  if (!$('l-grid')?.checked) return;
  const w = scene.canvas.clientWidth, hgt = scene.canvas.clientHeight;
  const centre = pickDeg(new C.Cartesian2(w / 2, hgt / 2));
  const alt = centre
    ? C.Cartesian3.distance(camera.positionWC, C.Cartesian3.fromDegrees(centre.lon, centre.lat, 0, ell))
    : camera.positionCartographic.height;
  const r = camera.computeViewRectangle(ell);

  let W = -180, E = 180, S = -90, N = 90;
  if (r && r.east > r.west) { W = C.Math.toDegrees(r.west); E = C.Math.toDegrees(r.east); }
  if (r) { S = C.Math.toDegrees(r.south); N = C.Math.toDegrees(r.north); }

  if (centre) {
    const half = Math.min(90, Math.max(0.05, alt / 1000 / 59.3 * 3));
    const halfLon = Math.min(180, half / Math.max(Math.cos(centre.lat * Math.PI / 180), 0.1));
    W = Math.max(W, centre.lon - halfLon); E = Math.min(E, centre.lon + halfLon);
    S = Math.max(S, centre.lat - half); N = Math.min(N, centre.lat + half);
    if (E <= W) { W = centre.lon - halfLon; E = centre.lon + halfLon; }
  }

  let k = alt > 6e6 ? 0 : alt > 2.5e6 ? 1 : alt > 1.2e6 ? 2 : alt > 5e5 ? 3 : alt > 2e5 ? 4 : alt > 8e4 ? 5 : alt > 3.5e4 ? 6 : 7;
  while (k > 0 && Math.max((E - W) / GRID_STEPS[k], (N - S) / GRID_STEPS[k]) > 24) k--;
  const step = GRID_STEPS[k];
  const s = Math.max(Math.floor(S / step) * step, -88), n = Math.min(Math.ceil(N / step) * step, 88);
  const wl = Math.floor(W / step) * step, el = Math.ceil(E / step) * step;
  const cLat = centre ? Math.min(Math.max(centre.lat, s), n) : 0, cLon = centre ? centre.lon : (W + E) / 2;

  const placed = [], exag = scene.verticalExaggeration, onT = $('l-terrain')?.checked;
  const lbl = (text, lon, lat, below) => {
    const p = C.SceneTransforms.worldToWindowCoordinates(scene,
      C.Cartesian3.fromDegrees(lon, lat, onT ? heightFn(lon, lat) * exag : 0, ell));
    const rect = { x: p?.x - 24, y: p?.y - 9, w: 48, h: 18 };
    if (!p || p.x < 0 || p.y < 0 || p.x > w || p.y > hgt || placed.some(q => Math.hypot(q.x - p.x, q.y - p.y) < 22) ||
        (rectsOverlap && labelRects.some(q => rectsOverlap(q, rect)))) return;
    placed.push(p);
    addLbl(text, lon, lat, below);
  };

  const addLbl = (text, lon, lat, below) => gridDS.entities.add({
    position: C.Cartesian3.fromDegrees(lon, lat, 0, ell),
    label: {
      text, font: '500 11px Roboto, system-ui, sans-serif', fillColor: C.Color.WHITE, showBackground: true,
      backgroundColor: C.Color.BLACK.withAlpha(0.45), backgroundPadding: new C.Cartesian2(4, 2),
      pixelOffset: new C.Cartesian2(below ? 0 : 6, below ? 10 : 0),
      horizontalOrigin: below ? C.HorizontalOrigin.CENTER : C.HorizontalOrigin.LEFT,
      heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY
    }
  });

  for (let lon = wl; lon <= el + 1e-9; lon += step) {
    gridDS.entities.add({
      polyline: {
        positions: C.Cartesian3.fromDegreesArray([lon, s, lon, n], ell),
        width: 1, material: gridColor, clampToGround: true
      }
    });
    lbl(fmtGridLon(lon), lon, cLat, true);
  }

  for (let lat = s; lat <= n + 1e-9; lat += step) {
    const pts = [];
    for (let lon = wl; lon <= el + 1e-9; lon += Math.max(step / 4, (el - wl) / 90)) pts.push(lon, lat);
    pts.push(el, lat);
    gridDS.entities.add({
      polyline: {
        positions: C.Cartesian3.fromDegreesArray(pts, ell),
        width: 1, material: gridColor, clampToGround: true, arcType: C.ArcType.RHUMB
      }
    });
    lbl(fmtGridLat(lat), cLon, lat, false);
  }
}
