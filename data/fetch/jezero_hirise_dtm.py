from .common import fetch_one, record_failure
from .net import USGOV, s3_list, s3_url

DATASET = "jezero_hirise_dtm"
CITATION = "USGS Astrogeology, Mars 2020 TRN HiRISE DTM mosaic; R1 deep-dive data research (01/11/2026)."
PREFIX = "mosaic/mars2020_trn/HiRISE/"


def main():
    try:
        rows = s3_list(PREFIX)
        matches = [x for x in rows if "JEZ_hirise_soc_006_DTM" in x["key"]
                   and "_1m_" in x["key"] and "blend40" in x["key"] and x["key"].lower().endswith(".tif")]
        if len(matches) != 1:
            raise RuntimeError(f"Expected one exact Jezero 1 m blend40 DTM key, found {len(matches)}")
        x = matches[0]
        fetch_one(DATASET, x["key"].rsplit("/", 1)[-1], s3_url(x["key"]), expected_size=x["size"],
                  licence=USGOV, citation=CITATION, notes=f"Selected by exact key prefix from S3 {PREFIX}")
    except Exception as exc:
        record_failure(DATASET, s3_url(PREFIX), USGOV, CITATION, str(exc))
        raise


if __name__ == "__main__":
    main()
