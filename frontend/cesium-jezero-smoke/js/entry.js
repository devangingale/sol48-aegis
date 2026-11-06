// Wait for Cesium's classic-script global before evaluating modules that use it.
await window.CESIUM_READY;
await import('./main.js');


