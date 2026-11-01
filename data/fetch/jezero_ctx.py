from .common import fetch_one, manifest_add, record_failure
from .net import USGOV, s3_list, s3_url

DATASET = "jezero_ctx"
CITATION = "USGS Astrogeology / JPL Mars 2020 CTX Jezero science investigation map products; R1 research."
PREFIX = "mosaic/mars2020_trn/CTX/ScienceInvestigationMaps_JPL/"
FILES = ("M20_JezeroCrater_CTXDEM_20m.tif", "M20_JezeroCrater_CTXortho_mosaic_5m.tif")


def main():
    try:
        rows = {x["key"].rsplit("/", 1)[-1]: x for x in s3_list(PREFIX)}
        missing = [name for name in FILES if name not in rows]
        if missing:
            raise RuntimeError(f"S3 keys missing: {missing}")
        done = []
        for name in FILES:
            x = rows[name]
            done.append(fetch_one(DATASET, name, s3_url(x["key"]), expected_size=x["size"],
                                  licence=USGOV, citation=CITATION))
        manifest_add(DATASET, done, s3_url(PREFIX), USGOV, CITATION, "Jezero CTX DEM and 5 m orthomosaic")
    except Exception as exc:
        record_failure(DATASET, s3_url(PREFIX), USGOV, CITATION, str(exc))
        raise


if __name__ == "__main__":
    main()
