from .common import fetch_one, record_failure

DATASET = "omni"
URL = "https://spdf.gsfc.nasa.gov/pub/data/omni/low_res_omni/omni_01_av.dat"
LICENCE = "NASA US Government work; public domain"
CITATION = "NASA GSFC Space Physics Data Facility, OMNI low-resolution daily data; key numbers #25–26."


def main():
    try:
        fetch_one(DATASET, "omni_01_av.dat", URL, licence=LICENCE, citation=CITATION,
                  notes="Daily OMNI; sunspot number word 40 and F10.7 word 51 per spec §10.")
    except Exception as exc:
        record_failure(DATASET, URL, LICENCE, CITATION, str(exc))
        raise


if __name__ == "__main__":
    main()
