import { SITES_URL, SITE, BOX, CTX, LANDING, R_MARS } from '../config.js';
import { viewer, scene, camera, ell, $ } from '../core/viewer.js';
import { circularMidpoint } from '../coordinates.js';
import { height } from '../core/terrain.js';
import { declutter } from '../overlays/names.js';

const C = window.Cesium;

export let ezSites = [];
export const ezLabels = scene.primitives.add(new C.LabelCollection({ scene }));
export const ezPoints = scene.primitives.add(new C.PointPrimitiveCollection());
export const EZ_COLOR = C.Color.fromCssColorString('#5fe0ff');

// Ring coordinates
export function ringAround(lon, lat, km) {
  const pts = [], la = C.Math.toRadians(lat), lo = C.Math.toRadians(lon), ang = km * 1000 / R_MARS;
  for (let b = 0; b <= 360; b += 3) {
    const br = C.Math.toRadians(b);
    const la2 = Math.asin(Math.sin(la) * Math.cos(ang) + Math.cos(la) * Math.sin(ang) * Math.cos(br));
    const lo2 = lo + Math.atan2(Math.sin(br) * Math.sin(ang) * Math.cos(la), Math.cos(ang) - Math.sin(la) * Math.sin(la2));
    pts.push(C.Math.toDegrees(lo2), C.Math.toDegrees(la2));
  }
  return pts;
}

// Jezero 100 km ring
export const ring = ringAround(SITE.lon, SITE.lat, 100);
export const boxLine = b => C.Cartesian3.fromDegreesArray([b.w, b.s, b.e, b.s, b.e, b.n, b.w, b.n, b.w, b.s], ell);

export const zoneEnt = viewer.entities.add({
  polyline: {
    positions: C.Cartesian3.fromDegreesArray(ring, ell), width: 3,
    material: C.Color.fromCssColorString('#ffd400'), clampToGround: true
  }
});

export const demBoxEnt = viewer.entities.add({
  polyline: {
    positions: boxLine(BOX), width: 2,
    material: C.Color.fromCssColorString('#33ccff'), clampToGround: true
  }
});

export const ctxBoxEnt = viewer.entities.add({
  polyline: {
    positions: boxLine(CTX), width: 2,
    material: new C.PolylineDashMaterialProperty({ color: C.Color.WHITE, dashLength: 12 }), clampToGround: true
  }
});

export const siteEnt = viewer.entities.add({
  position: C.Cartesian3.fromDegrees(SITE.lon, SITE.lat, 0, ell),
  point: {
    pixelSize: 10, color: C.Color.WHITE, outlineColor: C.Color.BLACK, outlineWidth: 2,
    heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY
  },
  label: {
    text: 'Jezero', font: '600 14px system-ui, sans-serif', pixelOffset: new C.Cartesian2(0, -20),
    outlineColor: C.Color.BLACK, outlineWidth: 3, style: C.LabelStyle.FILL_AND_OUTLINE,
    heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY
  }
});

export const landingEnt = viewer.entities.add({
  show: false,
  position: C.Cartesian3.fromDegrees(LANDING.lon, LANDING.lat, 0, ell),
  point: {
    pixelSize: 9, color: C.Color.fromCssColorString('#4cc3ff'), outlineColor: C.Color.BLACK, outlineWidth: 2,
    heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY
  },
  label: {
    text: 'Perseverance landing (≈)', font: '600 13px system-ui, sans-serif', pixelOffset: new C.Cartesian2(0, -18),
    outlineColor: C.Color.BLACK, outlineWidth: 3, style: C.LabelStyle.FILL_AND_OUTLINE,
    heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY
  }
});

export const ezBoxEnt = viewer.entities.add({
  show: false,
  polyline: {
    positions: [], width: 2,
    material: new C.PolylineDashMaterialProperty({ color: EZ_COLOR, dashLength: 16 }), clampToGround: true
  }
});

export const ezHiresEnt = viewer.entities.add({
  show: false,
  polyline: {
    positions: [], width: 2,
    material: new C.PolylineDashMaterialProperty({ color: C.Color.WHITE, dashLength: 12 }), clampToGround: true
  }
});

export const ezRingEnt = viewer.entities.add({
  show: false,
  polyline: {
    positions: [], width: 2,
    material: C.Color.fromCssColorString('#ffd400'), clampToGround: true
  }
});

export function placeSites(heightFn = height) {
  const exag = scene.verticalExaggeration, on = $('l-terrain')?.checked;
  for (const s of ezSites) {
    if (s.label && s.point) {
      s.label.position = s.point.position =
        C.Cartesian3.fromDegrees(s.lon, s.lat, (on ? heightFn(s.lon, s.lat) * exag : 0) + 300, ell);
    }
  }
}

export async function loadEzSites() {
  try {
    const r = await fetch(SITES_URL, { cache: 'no-cache' });
    if (r.ok) {
      ezSites = (await r.json()).filter(s => s.id !== 'jezero');
    } else {
      console.info('[smoke] Optional sites.json not found: HTTP ' + r.status);
    }
  } catch (e) {
    console.info('[smoke] Optional sites.json not loaded:', e.message);
  }

  for (const s of ezSites) {
    // Antimeridian circular mean bug fix (review #4)
    s.lon = circularMidpoint(s.w, s.e);
    s.lat = (s.s + s.n) / 2;
    s.label = ezLabels.add({
      id: { ezId: s.id }, text: s.name, font: '600 13px Roboto, system-ui, sans-serif',
      fillColor: EZ_COLOR, outlineColor: C.Color.BLACK, outlineWidth: 3, style: C.LabelStyle.FILL_AND_OUTLINE,
      pixelOffset: new C.Cartesian2(0, -17), horizontalOrigin: C.HorizontalOrigin.CENTER, verticalOrigin: C.VerticalOrigin.CENTER,
      disableDepthTestDistance: 3e5, show: false
    });
    s.point = ezPoints.add({
      id: { ezId: s.id }, color: EZ_COLOR, pixelSize: 9, outlineColor: C.Color.BLACK, outlineWidth: 2,
      disableDepthTestDistance: 3e5
    });
    const sitesel = $('sitesel');
    if (sitesel) sitesel.add(new Option(s.name, s.id));
  }

  placeSites();

  if (!ezSites.length) {
    const meta = $('ez-meta');
    if (meta) meta.textContent = 'Not found. Run fetch-ez-sites.sh to download them (~60 MB for 39 sites).';
    for (const id of ['l-ez', 'l-ez-img']) {
      const el = $(id);
      if (el) { el.checked = false; el.disabled = true; }
    }
    $('row-ez')?.classList.add('disabled');
    $('row-ez-img')?.classList.add('disabled');
  }

  return ezSites;
}
