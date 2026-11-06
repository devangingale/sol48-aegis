import { GEOTIFF_VERSION } from '../js/config.js';
const { fromUrl, getDecoder } = await import(`https://cdn.jsdelivr.net/npm/geotiff@${GEOTIFF_VERSION}/+esm`);

// Web Worker for Cloud-Optimized GeoTIFF Range-request streaming
let imgs = null, ready = null, colour = null;
const quads = new Map();

const quadBitmap = url => {
  if (!quads.has(url)) {
    quads.set(url, fetch(url)
      .then(r => r.ok ? r.blob() : Promise.reject(r.status))
      .then(b => createImageBitmap(b))
      .catch(() => null));
  }
  return quads.get(url);
};

// The level whose width matches the stored colour layer's (fetch-ez-detail.sh read the same level)
const pick40 = () => imgs.list.reduce((a, b) => Math.abs(b.W - colour.W) < Math.abs(a.W - colour.W) ? b : a);

async function field(fd, k) {
  let v = fd[k];
  if (v === undefined && fd.loadValue) v = await fd.loadValue(k);
  if (v === undefined && fd.getValue) v = fd.getValue(k);
  return v;
}

async function level(img, url) {
  const fd = img.fileDirectory, comp = await field(fd, 'Compression');
  const tw = img.getTileWidth(), th = img.getTileHeight();
  return {
    url, W: img.getWidth(), H: img.getHeight(), tw, th,
    offs: await field(fd, 'TileOffsets'), cnts: await field(fd, 'TileByteCounts'),
    decoder: comp === 1 ? null : await getDecoder(comp, {
      tileWidth: tw, tileHeight: th, planarConfiguration: 1,
      bitsPerSample: 8, predictor: (await field(fd, 'Predictor')) || 1
    })
  };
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
    for (let k = 0; k < Math.min(n, 4); k++) { // down to ~80 m is all we use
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
    } catch (e) {
      if (k >= 2) throw e;
    }
  }
}

// Fetch and decode the tiles idx[] of level L (merging tiles stored back to back), into tileCache
async function fetchTiles(L, idx) {
  const need = idx.filter(i => !tileCache.has(L.url + i + '@' + L.W) && L.cnts[i] > 0).sort((a, b) => L.offs[a] - L.offs[b]);
  const runs = [];
  for (const i of need) {
    const last = runs[runs.length - 1], o = Number(L.offs[i]), c = Number(L.cnts[i]);
    if (last && last.end === o && last.end - last.start < 2e6) {
      last.end = o + c;
      last.tiles.push(i);
    } else {
      runs.push({ start: o, end: o + c, tiles: [i] });
    }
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
const pick = (res, slack) => {
  let best = imgs.list[0];
  for (const L of imgs.list) if (L.rx <= res * slack) best = L;
  return best;
};

// Read the window of image L covering [w,e,s,n] plus pad pixels; returns { a, px0, py0, ww, wh } or null
async function windowOf(L, w, e, s, n, pad) {
  const px0 = Math.max(0, Math.floor((w - imgs.x0) / L.rx) - pad);
  const px1 = Math.min(L.W, Math.ceil((e - imgs.x0) / L.rx) + pad);
  const py0 = Math.max(0, Math.floor((imgs.y0 - n) / L.ry) - pad);
  const py1 = Math.min(L.H, Math.ceil((imgs.y0 - s) / L.ry) + pad);
  if (px1 <= px0 || py1 <= py0) return null;
  const tilesX = Math.ceil(L.W / L.tw);
  const tx0 = Math.floor(px0 / L.tw), tx1 = Math.floor((px1 - 1) / L.tw);
  const ty0 = Math.floor(py0 / L.th), ty1 = Math.floor((py1 - 1) / L.th);
  const idx = [];
  for (let ty = ty0; ty <= ty1; ty++) {
    for (let tx = tx0; tx <= tx1; tx++) {
      idx.push(ty * tilesX + tx);
    }
  }
  await fetchTiles(L, idx);
  const ww = px1 - px0, wh = py1 - py0, a = new Uint8Array(ww * wh);
  for (let ty = ty0; ty <= ty1; ty++) {
    for (let tx = tx0; tx <= tx1; tx++) {
      const tp = tileCache.get(L.url + (ty * tilesX + tx) + '@' + L.W);
      if (!tp) continue;
      const xa = Math.max(px0, tx * L.tw), xb = Math.min(px1, (tx + 1) * L.tw);
      const ya = Math.max(py0, ty * L.th), yb = Math.min(py1, (ty + 1) * L.th);
      for (let y = ya; y < yb; y++) {
        const src = (y - ty * L.th) * L.tw + (xa - tx * L.tw);
        a.set(tp.subarray(src, src + (xb - xa)), (y - py0) * ww + (xa - px0));
      }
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
  for (let dy = 0; dy < 2; dy++) {
    for (let dx = 0; dx < 2; dx++) {
      const xx = x + dx, yy = y + dy;
      if (xx < 0 || yy < 0 || xx >= ww || yy >= wh) continue;
      const v = a[yy * ww + xx];
      if (!v) continue;
      const wgt = (dx ? tx : 1 - tx) * (dy ? ty : 1 - ty);
      sum += v * wgt;
      wsum += wgt;
    }
  }
  return wsum > 0.25 ? sum / wsum : NaN;
}

const queue = [];
let busy = false;
let running = 0;

onmessage = ({ data }) => {
  if (data.open) {
    // Evict old quads bitmap cache across zone switches (Bug #5)
    for (const p of quads.values()) {
      p.then(bm => bm?.close?.()).catch(() => {});
    }
    quads.clear();
    tileCache.clear();
    colour = data.colour;
    ready = open(data.open).catch(e => { imgs = null; });
    return;
  }
  queue.push(data);
  pump();
};

async function pump() {
  busy = true;
  while (queue.length && running < 3) {
    running++;
    tile(queue.pop()).finally(() => {
      running--;
      pump();
    });
  }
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
    g.imageSmoothingEnabled = true;
    g.imageSmoothingQuality = 'high';
    let drew = false;
    for (const q of colour.quads) {
      if (q.e <= w || q.w >= e || q.n <= s || q.s >= n) continue;
      const bm = await quadBitmap(q.url);
      if (!bm) continue;
      const qw = bm.width - 2, qh = bm.height - 2; // 1 px transparent border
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
        if (cd[i + 3] < 250) continue; // outside / at the edge of the 40 m layer
        const lon = w + (col + 0.5) * (e - w) / N;
        const c = sample(fine, lon, lat);
        if (c !== c) continue;
        const lo = c40 ? sample(c40, lon, lat) : NaN;
        const k = lo === lo ? Math.min(Math.max((c + 4) / (lo + 4), 0.3), 2.5) : 1;
        o[i] = Math.min(255, cd[i] * k);
        o[i + 1] = Math.min(255, cd[i + 1] * k);
        o[i + 2] = Math.min(255, cd[i + 2] * k);
        o[i + 3] = 255;
        any = true;
      }
    }
    if (!any) return postMessage({ id, bmp: null });
    // Pre-flipped, as Cesium's own image loaders make them
    const bmp = await createImageBitmap(out, { imageOrientation: 'flipY' });
    postMessage({ id, bmp }, [bmp]);
  } catch (err) {
    postMessage({ id, bmp: null });
  }
}
