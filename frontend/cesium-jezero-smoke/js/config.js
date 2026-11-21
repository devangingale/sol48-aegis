// Configuration and constants for Sol 48 / AEGIS Mars Viewer

const params = typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : new URLSearchParams();

// Data roots
export const ENGINE_DATA = params.get('engine') || './data/engine/';
export const LOCAL_DATA = './data/';
export const POC_QGIS_DATA = '../../poc-qgis/';

// CDN dependencies and versions
export const CESIUM_VERSION = '1.146.0';
export const GEOTIFF_VERSION = '3.0.5';

// Mars physical constants (Ellipsoid.MARS)
export const R_MARS = 3396190;
export const R_POLAR = 3376200;

// Default bounds & Jezero site parameters (planetocentric, east-positive)
export const BOX = { w: 77.1015625, e: 78.1015625, s: 17.90625, n: 18.90625 };
export const SITE = { lon: 77.6, lat: 18.4 };
export const LANDING = { lon: 77.45, lat: 18.44 };

// Jezero CTX parameters
export const CTX_URL = LOCAL_DATA + 'jezero_ctx_6m.webp';
export const CTX_COLOUR_URL = LOCAL_DATA + 'jezero_ctx_6m_colour.webp';
export const CTX_PX = { w: 5322, h: 5040 };
export const CTX_M = { ulx: 4573663.251, uly: 1109693.140, lrx: 4605595.251, lry: 1079453.140 };
export const m2deg = m => m / R_MARS * 180 / Math.PI;
export const CTX = { w: m2deg(CTX_M.ulx), e: m2deg(CTX_M.lrx), s: m2deg(CTX_M.lry), n: m2deg(CTX_M.uly) };

// Terrain rasters
export const GLOBAL_URL = LOCAL_DATA + 'mola_global_7km.tif';
export const DTM_URL = LOCAL_DATA + 'jezero_ctx_dtm_20m.tif';
export const DTM_FEATHER = 0.02;   // ≈ 1.2 km
export const FEATHER = 0.083;       // Jezero crop feather ≈ 5 km
export const MOLA_NODATA = -32768;

// Streaming layers & remote endpoints
export const TREK_VIKING = 'https://trek.nasa.gov/tiles/Mars/EQ/Mars_Viking_MDIM21_ClrMosaic_global_232m/1.0.0/default/default028mm';
export const TREK_THEMIS = 'https://trek.nasa.gov/tiles/Mars/EQ/Mars_Odyssey_THEMIS-IR-Day_Global_ClrMosaic_100m/1.0.0/default/default028mm';
export const ESRI_CTX = 'https://astro.arcgis.com/arcgis/rest/services/OnMars/CTX/MapServer/tile/{z}/{y}/{x}';

// Vector & metadata assets
export const SITES_URL = LOCAL_DATA + 'sites/sites.json';
export const NAMES_URL = LOCAL_DATA + 'mars_names.json';
