// Web Worker for compositing Esri CTX tiles with Viking colour / brightness
const VIKING_MEAN = 96, GAIN = 0.74, VIKING_GREY_GAIN = 1.35;
const CTX_LAT = 70, CTX_FADE = 4;
const vik = new Map(), coarse = new Map();
const bmp = url => fetch(url).then(r => r.ok ? r.blob() : Promise.reject(r.status)).then(b => createImageBitmap(b));

function cached(map, url) {
  if (!map.has(url)) {
    map.set(url, bmp(url).catch(() => null));
    if (map.size > 300) map.delete(map.keys().next().value);
  }
  return map.get(url);
}

const vikingTile = url => cached(vik, url);
const send = (id, b) => postMessage({ id, bmp: b }, b ? [b] : []);

onmessage = async ({ data: { id, mode, ctxUrl, vikUrl, sx, sy, sw, north, south, coarseUrl, cx, cy, cw } }) => {
  try {
    // A few Esri tiles are truncated on the server and won't decode: those use Viking alone
    const [c, v, cc] = await Promise.all([
      bmp(ctxUrl).catch(() => null),
      vikingTile(vikUrl),
      mode === 'colour' && coarseUrl ? cached(coarse, coarseUrl) : null
    ]);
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
};
