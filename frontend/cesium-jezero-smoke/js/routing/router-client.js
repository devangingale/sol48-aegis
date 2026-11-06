/**
 * router-client.js — Bridge to Walking Router Web Worker (Stub)
 * 
 * Later stages (W7 Router Integration) will implement:
 * - Worker lifecycle management and message passing
 * - Ray-pick coordinate dispatch (lat/lon start and goal)
 * - Path request handling and cancellation
 */

export class RouterClient {
  constructor() {
    this.worker = null;
    this.ready = false;
  }

  init() {
    console.info('[router-client] Stub initialized');
  }

  async findRoute(start, goal) {
    console.info('[router-client] Stub findRoute called:', start, goal);
    return null;
  }
}

export const routerClient = new RouterClient();
