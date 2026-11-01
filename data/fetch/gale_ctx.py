from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .common import manifest_add, raw_root, record_failure
from .net import USGOV, collect_files, s3_list, s3_url

DATASET = "gale_ctx"
CITATION = "USGS Astrogeology CTX DEM for Gale; S3 MSL products and PDS HEZ DEM index."
PREFIX = "mosaic/Mars/MSL/"
CAP = 500 * 1024 * 1024


def _hez_gale_ctx_names(workbook: Path) -> list[str]:
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(workbook) as archive:
        strings_doc = ET.fromstring(archive.read("xl/sharedStrings.xml"))
        strings = ["".join(node.text or "" for node in item.findall(".//m:t", ns))
                   for item in strings_doc.findall("m:si", ns)]
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    names, nearest = [], []
    for row in sheet.findall(".//m:row", ns):
        values = {}
        for cell in row.findall("m:c", ns):
            column = "".join(c for c in cell.get("r", "") if c.isalpha())
            value = cell.findtext("m:v", default="", namespaces=ns)
            if cell.get("t") == "s" and value:
                value = strings[int(value)]
            values[column] = value
        try:
            lat, lon = float(values["F"]), float(values["G"])
        except (KeyError, ValueError):
            continue
        dlon = (lon - 137.4 + 180) % 360 - 180
        distance = ((lat + 4.6) * 111.2) ** 2 + (dlon * 111.2 * 0.997) ** 2
        if distance <= 100 ** 2:
            nearest.append((distance, values.get("D", ""), values.get("E", "")))
    for _, first, second in sorted(nearest):
        names.extend((first, second))
    return list(dict.fromkeys(name for name in names if name))


def main():
    try:
        # Inspect both prescribed indexes before selecting. HEZ workbook is local to the build root.
        workbook = raw_root() / "hez_dem_index" / "dem_index_v1.xlsx"
        if not workbook.exists():
            raise FileNotFoundError(f"HEZ DEM index missing: {workbook}")
        hez_names = _hez_gale_ctx_names(workbook)
        rows = s3_list(PREFIX)
        candidates = [x for x in rows if "ctx" in x["key"].lower()
                      and ("dem" in x["key"].lower() or "dtm" in x["key"].lower())
                      and x["key"].lower().endswith((".tif", ".tiff"))]
        # Only keep products whose key indicates Gale or whose footprint index has Gale records.
        gale = [x for x in candidates if "gale" in x["key"].lower()
                or any(name.lower() in x["key"].lower() for name in hez_names)]
        selected, total = [], 0
        for x in sorted(gale, key=lambda item: item["size"]):
            if total + x["size"] <= CAP:
                selected.append(x); total += x["size"]
        if not selected:
            dest = raw_root() / DATASET
            dest.mkdir(parents=True, exist_ok=True)
            manifest_add(DATASET, [], s3_url(PREFIX), USGOV, CITATION,
                         "none, fallback MOLA–HRSC blend; listed mosaic/Mars/MSL/ and inspected "
                         f"hez_dem_index Gale 100 km CTX names={hez_names[:6]}; S3 CTX candidates={len(candidates)}.",
                         status="no matching product")
            return
        collect_files(DATASET, selected, licence=USGOV, citation=CITATION,
                      notes=f"CTX candidate subset <=500 MB; HEZ index Gale names={hez_names[:6]}.")
    except Exception as exc:
        record_failure(DATASET, s3_url(PREFIX), USGOV, CITATION, str(exc))
        raise


if __name__ == "__main__":
    main()
