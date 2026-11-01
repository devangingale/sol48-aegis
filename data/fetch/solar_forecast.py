from urllib.error import HTTPError, URLError
import re

from .common import fetch_one, manifest_add, record_failure
from .net import get

DATASET = "solar_forecast"
LICENCE = "NASA and NOAA US Government public domain"
CITATION = "NOAA SWPC Solar Cycle Progression forecast; NASA MSFC monthly forecast tables (#45, #84)."
NOAA = "https://services.swpc.noaa.gov/json/solar-cycle/predicted-solar-cycle.json"
MSFC_ROOT = "https://www.nasa.gov/wp-content/uploads/"
NAMES = ("ssn-prd.txt", "f10-prd.txt", "f10-prd75.txt")


def main():
    try:
        files = [fetch_one(DATASET, "predicted-solar-cycle.json", NOAA, licence=LICENCE,
                           citation=CITATION, notes="Fields per key number #45; horizon should end 2030-12.")]
        # Try the audited October 2026 set first, then discover the newest date-coded month on the source page.
        month = "2026/10"
        urls = [MSFC_ROOT + month + "/oct2026" + name for name in NAMES]
        try:
            for name, url in zip(NAMES, urls):
                get(url)
        except (HTTPError, URLError):
            from .net import html_links
            page = "https://www.nasa.gov/solar-cycle-progression-and-forecast/"
            links = html_links(page)
            discovered = sorted({match.group(1) for link in links
                                 if (match := re.search(r"oct(\d{6})ssn-prd\.txt", link, re.I))})
            if not discovered:
                raise
            newest = discovered[-1]
            month = newest[:4] + "/" + newest[4:6]
            urls = [MSFC_ROOT + month + "/oct" + newest + name for name in NAMES]
        for name, url in zip(NAMES, urls):
            files.append(fetch_one(DATASET, "msfc_" + url.rsplit("/", 1)[-1], url,
                                   licence=LICENCE, citation=CITATION,
                                   notes=f"MSFC forecast month {month}; newest month fallback only if Oct 2026 absent."))
        manifest_add(DATASET, files, NOAA + "; " + MSFC_ROOT, LICENCE, CITATION,
                     f"NOAA monthly prediction plus MSFC sunspot/F10.7 text tables; MSFC month={month}.")
    except Exception as exc:
        record_failure(DATASET, NOAA + "; " + MSFC_ROOT, LICENCE, CITATION, str(exc))
        raise


if __name__ == "__main__":
    main()
