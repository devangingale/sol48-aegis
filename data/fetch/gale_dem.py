from .common import fetch_one, manifest_add, record_failure
from .net import USGOV, s3_list, s3_url

DATASET = "gale_dem"
CITATION = "USGS Astrogeology, MSL Gale HiRISE DTM and colour mosaic; research R1 (01/11/2026)."
PREFIX = "mosaic/Mars/MSL/"
FILES = ("MSL_Gale_DEM_Mosaic_1m_v3.tif", "MSL_Gale_HiRISE-LRGB_78quads_sharp_cog.tif")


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
        manifest_add(DATASET, done, s3_url(PREFIX), USGOV, CITATION,
                     "Excludes the 24 GB MSL_Gale_Orthophoto_Mosaic_25cm_v3.tif per task cap.")
    except Exception as exc:
        record_failure(DATASET, s3_url(PREFIX), USGOV, CITATION, str(exc))
        raise


if __name__ == "__main__":
    main()
