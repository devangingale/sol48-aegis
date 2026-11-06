// Begin loading the configured Cesium build before the app entry imports Cesium modules.
import { CESIUM_VERSION } from './config.js';

const cesiumBase = `https://cdn.jsdelivr.net/npm/cesium@${CESIUM_VERSION}/Build/Cesium/`;
window.CESIUM_BASE_URL = cesiumBase;
const widgets = document.createElement('link');
widgets.rel = 'stylesheet';
widgets.href = `${cesiumBase}Widgets/widgets.css`;
document.head.append(widgets);
const cesium = document.createElement('script');
  cesium.src = `${cesiumBase}Cesium.js`;
cesium.onload = () => window.__CESIUM_READY_RESOLVE__(window.Cesium);
cesium.onerror = () => window.__CESIUM_READY_REJECT__(new Error(`Could not load Cesium ${CESIUM_VERSION}`));
document.head.append(cesium);


