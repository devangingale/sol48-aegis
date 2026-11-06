/**
 * sites-store.js — Exploration Zones & Candidate Sites Store (Stub)
 * 
 * Later stages (F-2 / Ingest Engine sites.json) will implement:
 * - Ingestion and normalization of the engine `sites.json` contract (260 sites)
 * - Pareto frontier identification
 * - 5-layer weight filtering and dynamic client-side re-ranking
 * - Veto condition tracking and styling
 */

export class SitesStore {
  constructor() {
    this.sites = [];
    this.ranked = [];
    this.weights = { terrain: 0.2, climate: 0.2, science: 0.2, solar: 0.2, protection: 0.2 };
  }

  async load(url) {
    console.info('[sites-store] Stub load:', url);
    return [];
  }
}

export const sitesStore = new SitesStore();
