/**
 * Stub for F-2: Sol 48 / AEGIS Walking Router Web Worker.
 * 
 * Future Stages (W7 / Rover & Walking Pathfinding) will mount the A* pathfinding
 * algorithm over high-resolution elevation and hazard masks here.
 */

self.onmessage = function(e) {
  const { type } = e.data || {};
  console.info('[router-worker] Stub received message:', type);
  // Stub echoes back an empty path or acknowledgement
  self.postMessage({ type: 'ready', stub: true });
};
