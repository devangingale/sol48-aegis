import { R_MARS, R_POLAR, SITE, BOX } from '../config.js';

const C = window.Cesium;
export const $ = id => document.getElementById(id);

export const ell = C.Ellipsoid.MARS;
C.Ellipsoid.default = ell;
export const tiling = new C.GeographicTilingScheme({ ellipsoid: ell });
export const flatTerrain = new C.EllipsoidTerrainProvider({ ellipsoid: ell });

export const viewer = new C.Viewer('c', {
  globe: new C.Globe(ell),
  skyAtmosphere: new C.SkyAtmosphere(ell),
  terrainProvider: flatTerrain, // Layers / terrain module updates this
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
  useBrowserRecommendedResolution: false,
});

export const scene = viewer.scene;
export const camera = viewer.camera;
scene.globe.baseColor = C.Color.fromCssColorString('#7a4a33');
scene.verticalExaggeration = 3;
scene.globe.maximumScreenSpaceError = 1.5;

// Our click handler owns selection; drop Cesium's double-click-to-track
viewer.cesiumWidget.screenSpaceEventHandler.removeInputAction(C.ScreenSpaceEventType.LEFT_DOUBLE_CLICK);

// Coordinate and formatting utilities
export const fmtLat = d => `${Math.abs(d).toFixed(4)}° ${d >= 0 ? 'N' : 'S'}`;
export const fmtLon = d => `${(((d % 360) + 360) % 360).toFixed(4)}° E`;
export const fmtM = m => `${Math.round(m).toLocaleString('en-US')} m`;
export const fmtDist = m => m >= 1000 ? `${(m / 1000).toFixed(m >= 10000 ? 1 : 2)} km` : `${Math.round(m)} m`;
export const inBox = (b, lon, lat) => lon >= b.w && lon <= b.e && lat >= b.s && lat <= b.n;

export const boxKm = b => {
  const latc = C.Math.toRadians((b.s + b.n) / 2);
  return [R_MARS * C.Math.toRadians(b.e - b.w) * Math.cos(latc) / 1000, R_MARS * C.Math.toRadians(b.n - b.s) / 1000];
};

export const surfaceDist = (lonA, latA, lonB, latB) => new C.EllipsoidGeodesic(
  C.Cartographic.fromDegrees(lonA, latA), C.Cartographic.fromDegrees(lonB, latB), ell).surfaceDistance;

export const badge = (k, t) => `<span class="badge b-${k}">${t}</span>`;

/**
 * Antimeridian midpoint / circular mean for longitude (Review finding #4).
 * Handles zones spanning 180° / -180° (e.g. w 175°, e -175° -> centre 180°).
 */
export function lonMidpoint(w, e) {
  let diff = (e - w) % 360;
  if (diff < 0) diff += 360;
  let mid = w + diff / 2;
  while (mid > 180) mid -= 360;
  while (mid < -180) mid += 360;
  if (mid === -180 && w > 0) mid = 180;
  return mid;
}

// Ray-picking
export function pickCartesian(win) {
  let p;
  if (scene.mode === C.SceneMode.SCENE3D) {
    const ray = camera.getPickRay(win);
    if (ray) p = scene.globe.pick(ray, scene);
  }
  return p || camera.pickEllipsoid(win, ell);
}

export function pickDeg(win) {
  const p = pickCartesian(win);
  if (!p) return null;
  const c = C.Cartographic.fromCartesian(p, ell);
  return c && { lon: C.Math.toDegrees(c.longitude), lat: C.Math.toDegrees(c.latitude) };
}

// Camera transitions
export function syncMode() {
  const m = $('mode');
  if (m) m.value = scene.mode === C.SceneMode.SCENE2D ? '2d' : '3d';
}
scene.morphComplete.addEventListener(syncMode);

export function ensure3D() {
  if (scene.mode === C.SceneMode.SCENE3D) return Promise.resolve();
  return new Promise(res => {
    const off = scene.morphComplete.addEventListener(() => { off(); res(); });
    scene.morphTo3D(1.0);
  });
}

export function fly(v, duration = 2.5) {
  return new Promise(res => {
    const dest = C.Cartesian3.fromDegrees(v.lon, v.lat, v.h, ell);
    if (scene.mode === C.SceneMode.SCENE2D) {
      camera.flyTo({ destination: dest, duration, complete: res, cancel: res });
    } else {
      camera.flyTo({
        destination: dest, duration, complete: res, cancel: res,
        orientation: { heading: C.Math.toRadians(v.heading || 0), pitch: C.Math.toRadians(v.pitch ?? -90), roll: 0 }
      });
    }
  });
}

export function flyAim(a, duration = 3, heightFn = null) {
  return new Promise(res => {
    const terrainOn = $('l-terrain')?.checked;
    const h = (terrainOn && heightFn) ? heightFn(a.lon, a.lat) * scene.verticalExaggeration : 0;
    const target = C.Cartesian3.fromDegrees(a.lon, a.lat, h, ell);
    camera.flyToBoundingSphere(new C.BoundingSphere(target, 0), {
      offset: new C.HeadingPitchRange(C.Math.toRadians(a.heading), C.Math.toRadians(a.pitch), a.range),
      duration, complete: res, cancel: res
    });
  });
}

// Orbit controller
let orbit = null;
let lastOrbitT = 0;

export function startOrbit(lon, lat, heightFn = null) {
  stopOrbit();
  camera.cancelFlight();
  ensure3D().then(() => {
    const terrainOn = $('l-terrain')?.checked;
    const hs = (terrainOn && heightFn) ? heightFn(lon, lat) * scene.verticalExaggeration : 0;
    const target = C.Cartesian3.fromDegrees(lon, lat, hs, ell);
    const range = Math.min(Math.max(C.Cartesian3.distance(camera.positionWC, target), 4000), 2e6);
    orbit = { target, range, heading: camera.heading, pitch: Math.min(camera.pitch, C.Math.toRadians(-20)) };
    const btn = $('insp-orbit');
    if (btn) { btn.classList.add('on'); btn.textContent = 'Stop orbit'; }
  });
}

export function stopOrbit() {
  if (!orbit) return;
  orbit = null;
  camera.lookAtTransform(C.Matrix4.IDENTITY);
  const btn = $('insp-orbit');
  if (btn) { btn.classList.remove('on'); btn.textContent = 'Orbit this point'; }
}

export function isOrbiting() {
  return !!orbit;
}

scene.preUpdate.addEventListener(() => {
  const now = performance.now();
  if (orbit) {
    orbit.heading += 0.00035 * Math.min(now - lastOrbitT, 50); // ~20°/s
    camera.lookAt(orbit.target, new C.HeadingPitchRange(orbit.heading, orbit.pitch, orbit.range));
  }
  lastOrbitT = now;
});

for (const ev of ['pointerdown', 'wheel']) {
  scene.canvas.addEventListener(ev, stopOrbit, { capture: true });
}
