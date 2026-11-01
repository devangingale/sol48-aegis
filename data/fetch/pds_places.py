from .common import fetch_one, manifest_add, record_failure

DATASET = "pds_places"
LICENCE = "NASA PDS public domain (US Government work)"
CITATION = "NASA PDS PLACES localization tables; Mars2020 and MSL bundles (research R2; audit-R2)."
URLS = {
    "best_interp.csv": "https://pds-geosciences.wustl.edu/m2020/urn-nasa-pds-mars2020_rover_places/data_localizations/best_interp.csv",
    "localized_interp.csv": "https://planetarydata.jpl.nasa.gov/img/data/msl/msl_places/data_localizations/localized_interp.csv",
}


def main():
    try:
        files = [fetch_one(DATASET, name, url, licence=LICENCE, citation=CITATION)
                 for name, url in URLS.items()]
        manifest_add(DATASET, files, "; ".join(URLS.values()), LICENCE, CITATION,
                     "Join rover images by mission + sol + site + drive; source coordinates remain mission-specific.")
    except Exception as exc:
        record_failure(DATASET, "; ".join(URLS.values()), LICENCE, CITATION, str(exc))
        raise


if __name__ == "__main__":
    main()
