import re
from urllib.parse import urljoin

from .common import download, manifest_add, raw_root, record_failure
from .net import html_links

DATASET = "msl_rad_rdr"
LICENCE = "NASA PDS public domain (US Government work)"
CITATION = "MSL-M-RAD-3-RDR-V1.0, PDS PPI; RAD RDR SIS v3.2, DOSIMETRY_TOTAL_DOSE_E in µGy/h."
BASE = "https://pds-ppi.igpp.ucla.edu/data/MSL-M-RAD-3-RDR-V1.0/DATA/"
SIS_URL = "https://pds-ppi.igpp.ucla.edu/volume/MSLRAD_1002/DOCUMENT/RAD_RDR_SIS.PDF"


def main():
    try:
        directories = sorted({href for href in html_links(BASE)
                              if href.startswith("SOL_") and href.endswith("/")})
        if not directories or "SOL_04710_04843/" not in directories:
            raise RuntimeError(f"Expected latest directory SOL_04710_04843/ (Sol 4,843); found {directories[-3:]}")
        latest = directories[-1]
        if latest != "SOL_04710_04843/":
            raise RuntimeError(f"Archive advanced from audited Sol 4,843; inspect before choosing latest: {latest}")
        links = html_links(urljoin(BASE, latest))
        stems = {}
        for href in links:
            match = re.match(r"(RAD_RDR_.*_([0-9]{4})_V[0-9]+)\.(TXT|LBL)$", href, re.I)
            if match:
                stems.setdefault(int(match.group(2)), {})[match.group(3).upper()] = href
        sols = sorted(stems)[-5:]
        if sols != [4839, 4840, 4841, 4842, 4843]:
            raise RuntimeError(f"Expected latest five sol products 4839–4843, found {sols}")
        files = []
        base = urljoin(BASE, latest)
        for sol in sols:
            for ext in ("TXT", "LBL"):
                href = stems[sol].get(ext)
                if not href:
                    raise RuntimeError(f"Missing {ext} file for sol {sol}")
                url = urljoin(base, href)
                dest = raw_root() / DATASET / latest.rstrip("/") / href
                digest = download(url, dest)
                files.append({"path": dest.resolve().relative_to(raw_root().resolve()).as_posix(),
                              "bytes": dest.stat().st_size, "sha256": digest})
        sis_dest = raw_root() / DATASET / "RAD_RDR_SIS.pdf"
        digest = download(SIS_URL, sis_dest)
        files.append({"path": sis_dest.resolve().relative_to(raw_root().resolve()).as_posix(),
                      "bytes": sis_dest.stat().st_size, "sha256": digest})
        manifest_add(DATASET, files, BASE, LICENCE, CITATION,
                     f"Cap-first subset: latest five sols {sols[0]}–{sols[-1]} from {latest}; five TXT tables and five labels plus SIS. Fetch more by extending the selected sol list, subject to 12 GB cap.")
    except Exception as exc:
        record_failure(DATASET, BASE, LICENCE, CITATION, str(exc))
        raise


if __name__ == "__main__":
    main()
