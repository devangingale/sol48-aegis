"""Shared helpers: raw-data paths, settings loading, provenance, JSON output.

Raw data is READ ONLY. Nothing in this project writes to the paths in RAW.
"""
import datetime as _dt
import hashlib
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
OUTPUTS = ROOT / "outputs"
FIGURES = ROOT / "figures"
SETTINGS_FILE = CONFIG / "settings.yaml"

_MSR = ROOT / "MSR_TRN_HiRISE_soc_003_USGS_release_aug2024_mosaics" / "MSR_TRN_HiRISE_soc_003_USGS_release_aug2024"

# Raw datasets (left where they are; never modified)
RAW = {
    "ctx_dem": ROOT / "M20_JezeroCrater_CTXDEM_20m.tif",
    "hirise_dtm": ROOT / "JEZ_hirise_soc_006_DTM_MOLAtopography_DeltaGeoid_1m_Eqc_latTs0_lon0_blend40.tif",
    "msr_dtm": _MSR / "mosaics" / "MSR_hirise_soc_003_DTM_MOLATopography_DeltaGeoid_1m_Eqc_latTs0_lon0_Blend40.tif",
    "msr_fom_confidence": _MSR / "mosaics" / "MSR_hirise_soc_003_FOM_Confidence_1m_Eqc_latTs0_lon0.tif",
    "msr_fom_color": _MSR / "mosaics" / "MSR_hirise_soc_003_FOM_ColorConfidence_1m_Eqc_latTs0_lon0.tif",
    "msr_readme": _MSR / "README.md",
    "hirise_image": ROOT / "ESP_088206_1985_RED.JP2",
    "rover_path": ROOT / "rover_path_full.geojson",
    "rover_points": ROOT / "rover_points_full.geojson",
    "geologic_gdb": ROOT / "sim3464_database" / "sim3464_JezeroNili_FINAL" / "Geodatabase" / "Nili.gdb",
    "dust_kriged_dir": ROOT / "krigedcdod_v2",
    "dust_gridded_dir": ROOT / "griddedcdod_v2",
    "swim_browse_dir": ROOT / "SWIMProducts",  # pictures only, not used for analysis
    # whole-Mars 200 m DEM (11.4 GB): never loaded whole, read in small windows per request
    "global_dem": ROOT / "Mars_HRSC_MOLA_BlendDEM_Global_200mp_v2.tif",
    # whole-Mars Viking colour mosaic, 925 m (0.8 GB): realistic colour for the 3D view
    "viking_color": ROOT / "Mars_Viking_ClrMosaic_global_925m.tif",
}

# Short citation per dataset, copied into every output's provenance
CITATIONS = {
    "viking_color": "Mars Viking colorized global mosaic 925 m (NASA/JPL/USGS Astrogeology) — TODO: add DOI/URL",
    "global_dem": "Fergason, Hare & Laura (2018), HRSC and MOLA Blended Digital Elevation Model at 200 m v2, "
                  "USGS Astrogeology PDS Annex — TODO: verify citation / add DOI",
    "ctx_dem": "Mars 2020 TRN CTX DEM of Jezero crater, 20 m (NASA/JPL/USGS) — TODO: add DOI/URL",
    "hirise_dtm": "JEZ HiRISE DTM soc_006, 1 m, delta geoid (USGS Astrogeology) — TODO: add DOI/URL",
    "msr_dtm": "USGS MSR HiRISE mosaics v003 (2024), doi:10.5066/P13CPYYU",
    "msr_fom_confidence": "USGS MSR HiRISE mosaics v003 (2024), doi:10.5066/P13CPYYU",
    "rover_points": "Perseverance waypoints (NASA/JPL) — TODO: add URL",
    "rover_path": "Perseverance traverse (NASA/JPL) — TODO: add URL",
    "geologic_gdb": "Sun & Stack (2020), USGS SIM 3464, doi:10.3133/sim3464 — TODO: verify",
    "dust_kriged_dir": "Montabone et al. 2015 doi:10.1016/j.icarus.2014.12.034; 2020 doi:10.1029/2019JE006111",
}


def load_settings(path=SETTINGS_FILE):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def setting(settings, dotted):
    """setting(s, "terrain.slope_easy_max") -> 5. Fails loudly if the value is still null."""
    node = settings
    for part in dotted.split("."):
        node = node[part]
    if node["value"] is None:
        raise ValueError(f"Setting '{dotted}' is not decided yet (value: null) — {node['reason']}")
    return node["value"]


def settings_hash(path=SETTINGS_FILE):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def provenance(dataset_keys, setting_keys=(), settings=None):
    """Block added to every output so anyone can see where the numbers came from."""
    settings = settings or load_settings()
    used = {}
    for k in setting_keys:
        node = settings
        for part in k.split("."):
            node = node[part]
        used[k] = {"value": node["value"], "unit": node["unit"], "source": node["source"]}
    return {
        "generated_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "datasets": {k: {"file": str(RAW[k].relative_to(ROOT)), "citation": CITATIONS.get(k, "")}
                     for k in dataset_keys},
        "settings_file": "config/settings.yaml",
        "settings_sha256_12": settings_hash(),
        "settings_used": used,
    }


def write_json(obj, name, folder=OUTPUTS):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, default=str)
    return path
