import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';
import fs from 'node:fs';
import path from 'node:path';

const require = createRequire('D:/NASA - P11/tools/fe-test/package.json');
const { chromium } = require('playwright');
const repo = 'D:/NASA - P11/wt/fe-boot';
const out = 'D:/NASA - P11/orchestration/out/fe-shots/F-1-BOOT-MODULES';
const port = Number(process.env.FE_PORT || 8777);
const python = 'D:/NASA - P11/tools/gdal-env/python.exe';
fs.mkdirSync(out, { recursive: true });
const server = spawn(python, ['-m', 'http.server', String(port), '--bind', '127.0.0.1'], { cwd: repo, windowsHide: true, stdio: 'ignore' });
let browser;
try {
  const base = `http://127.0.0.1:${port}/frontend/cesium-jezero-smoke/`;
  for (let i = 0; i < 80; i++) {
    try { if ((await fetch(base)).ok) break; } catch {}
    await delay(250);
  }
  browser = await chromium.launch({ headless: true, executablePath: path.join(process.env.LOCALAPPDATA, 'ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-win64/chrome-headless-shell.exe'), args: ['--enable-webgl', '--ignore-gpu-blocklist'] });
  const selected = process.env.FE_SCENARIO ? [process.env.FE_SCENARIO] : ['no-data', 'engine-staged'];
  for (const scenario of selected) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    const errors = [], failed = [], optional404 = [];
    page.on('console', msg => { if (msg.type() === 'error') errors.push(msg.text()); });
    page.on('pageerror', err => errors.push(err.message));
    page.on('requestfailed', req => failed.push(`${req.url()} :: ${req.failure()?.errorText}`));
    page.on('response', res => { if (res.status() === 404 && /\/data\/|poc-qgis/.test(res.url())) optional404.push(res.url()); });
    // Missing local rasters/data are optional by contract. Convert only their local 404s to empty 204s,
    // so Chromium's automatic failed-resource console message does not count as an app console error.
    await page.route('**/*', async route => {
      const req = route.request();
      if (/^http:\/\/127\.0\.0\.1:\d+\/(?:poc-qgis\/|frontend\/cesium-jezero-smoke\/data\/)/.test(req.url())) {
        const res = await route.fetch();
        if (res.status() === 404) { await route.fulfill({ status: 204, body: '' }); return; }
        await route.fulfill({ response: res }); return;
      }
      await route.continue();
    });
    await page.goto(base, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForFunction(() => !!window.smoke?.viewer, null, { timeout: 60000 });
    await page.waitForFunction(() => window.smoke.viewer.scene.globe.tilesLoaded, null, { timeout: 60000 });
    await page.evaluate(async () => {
      const v = window.smoke.viewer;
      window.smoke.stopTour?.();
      for (let i = 0; i < 35; i++) { v.scene.render(); await new Promise(r => requestAnimationFrame(r)); }
    });
    const setView = async (name) => {
      await page.evaluate(async name => {
        const v = window.smoke.viewer, C = window.Cesium, ell = C.Ellipsoid.MARS;
        if (name === 'jezero-tour-step-3' && typeof window.smoke.showStep === 'function') {
          await window.smoke.showStep(2); if (window.smoke.tour) { clearTimeout(window.smoke.tour.timer); window.smoke.tour.playing = false; }
          return;
        }
        const [lon, lat, h, pitch] = name === 'globe' ? [77.6, 18.4, 12e6, -90] : name === 'gale-overview' ? [137.4, -4.6, 96000, -40] : [77.6, 18.4, 96000, -40];
        if (name === 'globe') v.camera.flyTo({ destination: C.Cartesian3.fromDegrees(lon, lat, h, ell), orientation: { heading: 0, pitch: C.Math.toRadians(pitch), roll: 0 }, duration: 0 });
        else { v.camera.lookAt(C.Cartesian3.fromDegrees(lon, lat, 0, ell), new C.HeadingPitchRange(0, C.Math.toRadians(pitch), h)); v.camera.lookAtTransform(C.Matrix4.IDENTITY); }
      }, name);
      await page.evaluate(async () => { const v = window.smoke.viewer; for (let i = 0; i < 35; i++) { v.scene.render(); await new Promise(r => requestAnimationFrame(r)); } });
      await page.screenshot({ path: path.join(out, `${scenario}-${name}.png`) });
    };
    for (const view of ['globe', 'jezero-overview', 'gale-overview', 'jezero-tour-step-3']) await setView(view);
    console.log(JSON.stringify({ scenario, consoleErrors: errors.length, failedRequests: failed.length, optional404, errors, failed }));
    if (errors.length || failed.length) throw new Error(`${scenario}: console or request failures`);
    await page.close();
  }
} finally {
  await browser?.close();
  server.kill();
}
