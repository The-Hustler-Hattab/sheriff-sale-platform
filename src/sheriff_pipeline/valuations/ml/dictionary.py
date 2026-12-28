"""Profile only private development and current feature columns, excluding personal data."""

import csv
import json
from pathlib import Path

import duckdb

from .archive import CURRENT
from .archive import PROJECTION as SOURCE
from .comparables import COMPS, DATA, MARKET
from .dataset import CATEGORICAL, GEO, PHYSICAL, PRIOR, PROJECTION, TIME, VALUES
from .study import commit

DIRECT = dict(
    area="FINISHEDLIVINGAREA",
    lot="LOTAREA",
    bedrooms="BEDROOMS",
    full_baths="FULLBATHS",
    half_baths="HALFBATHS",
    rooms="TOTALROOMS",
    stories="STORIES",
    built="YEARBLT",
    fireplaces="FIREPLACES",
    garage="BSMTGARAGE",
    subtype="USECODE",
    style="STYLE",
    exterior="EXTERIORFINISH",
    roof="ROOF",
    basement="BASEMENT",
    grade="GRADE",
    condition="CONDITION",
    cdu="CDU",
    hvac="HEATINGCOOLING",
    school="SCHOOLCODE",
    district="NEIGHCODE",
    zip="PROPERTYZIP",
    municipality="MUNIDESC",
    land_value="COUNTYLAND",
    building_value="COUNTYBUILDING",
    total_value="COUNTYTOTAL",
)
DEFINITIONS = {
    "area": "finished living area, sq ft",
    "lot": "lot area, sq ft",
    "built": "year built, 1600 through valuation year",
    "age": "calendar years since construction",
    "bath_eq": "full + half/2",
    "sqft_bed": "sq ft per bedroom",
    "bath_bed": "bath equivalents per bedroom",
    "building_lot": "area / lot",
    "bed_density": "beds per 1000 sq ft",
    "age_band": "20 year bins",
    "size_band": "500 sq ft bins",
    "assessment_days": "days from observation",
    "latitude": "degrees N",
    "longitude": "degrees E",
    "downtown": "approx miles from 40.441,-80",
    "grid": "0.01 degree cell",
    "missing": "missing core inputs",
    "comp_distance": "median miles",
    "comp_days": "median days at cutoff",
    "similarity": "mean inverse penalized distance",
    "available": "at least 5 within three miles",
    "trend": "last year / prior year municipal median unit price",
    "comp_n": "sales within three miles",
    "volume": "municipal sales",
    "prior_days": "elapsed days",
    "season_sin": "sine of month phase",
    "season_cos": "cosine of month phase",
    "mo": "month",
    "yr": "year",
    "qtr": "quarter",
    "district": "assessment neighborhood code",
    "school": "school district code",
    "garage": "basement garage spaces",
    "comp_mean": "similarity-weighted consideration, USD",
    "comp_sd": "population SD of consideration, USD",
    "comp_median": "median consideration, USD",
    "comp_estimate": "local or municipal median unit price times area, USD",
    "comp_ppsf": "median USD/sq ft among 20 most similar",
    "market_ppsf": "municipal median USD/sq ft",
    "hood_ppsf": "within-municipality neighborhood median USD/sq ft",
    "tract_ppsf": "within-municipality tract median USD/sq ft",
    "prior_price": "prior development market sale, USD",
    "cdu": "county composite desirability/utility code",
    "hvac": "combined heating and cooling code",
    "neighborhood": "Pittsburgh neighborhood ID",
    "zcta": "Census ZIP tabulation area",
    "tract": "Census tract ID",
    "subtype": "county use code",
    "exterior": "exterior finish code",
}


def describe(key: str) -> str:
    """State the cutoff window, units and neighborhood of each aggregate."""
    if key.startswith("nearest"):
        return f"median USD/sq ft among nearest {key[7:]} sales within 3 miles"
    if key.startswith("window"):
        return f"median USD/sq ft within 3 miles and {key[6:]} days"
    if key.startswith("radius"):
        return f"sales within {int(key[6:]) / 100:g} miles"
    if key in VALUES:
        return key.replace("_", " ") + " in USD"
    return DEFINITIONS.get(
        key, key.replace("_", " ") + (" category" if key in CATEGORICAL else " count")
    )


def dictionary(folder: Path) -> None:
    """Summarize availability, field distributions, sources and population shift."""
    path = folder / "dictionary.csv"
    if path.exists() and (folder / "field-inventory.json").exists():
        return
    header = json.loads((PROJECTION / "archive.json").read_bytes())["header"]
    archives = json.loads(SOURCE.read_bytes())["members"]
    names = PHYSICAL + GEO + TIME + MARKET + COMPS + VALUES + PRIOR
    with (
        duckdb.connect() as c,
        (folder / "dictionary.partial").open("w", newline="", encoding="utf8") as out,
    ):
        c.execute("set threads=2")
        c.execute(
            """create table inputs as select * from read_parquet(?) where not validation and cohort<>'shadow'
                   union all by name select * from read_parquet(?)""",
            [str(DATA / "features.parquet"), str(folder / "rolling.parquet")],
        )
        w = csv.writer(out)
        w.writerow(
            [
                "feature",
                "source",
                "type",
                "definition_or_units",
                "eligibility",
                "evidence",
                "cohort",
                "n",
                "missing_pct",
                "unique",
                "min_p25_median_p75_max_or_top5",
            ]
        )
        for key in names:
            source = DIRECT.get(
                key,
                "observation"
                if key in PHYSICAL
                else "fixed geography"
                if key in GEO
                else "valuation day"
                if key in TIME
                else "earlier v2 sales",
            )
            col = '"' + key + '"'
            dist = (
                f"approx_top_k({col},5)"
                if key in CATEGORICAL
                else f"quantile_cont({col},[0,.25,.5,.75,1])"
            )
            for row in c.execute(
                f"select cohort,count(*),100-100*count({col})/count(*),count(distinct {col}),{dist} from inputs group by cohort order by cohort"
            ).fetchall():
                evidence = (
                    "dated observation, publication unknown"
                    if key in PHYSICAL + VALUES or key in DIRECT
                    else "March 2025 centroid and fixed boundaries"
                    if key in GEO
                    else "calendar"
                    if key in TIME
                    else "strictly earlier recording, release timing unknown"
                )
                w.writerow(
                    [
                        key,
                        source,
                        "categorical" if key in CATEGORICAL else "numeric",
                        describe(key),
                        "diagnostic only, timing risk"
                        if key in VALUES + PRIOR
                        else "training and shadow",
                        evidence,
                        *row,
                    ]
                )
        numeric = [k for k in PHYSICAL if k not in CATEGORICAL]
        corr = c.execute(
            "select "
            + ",".join(f"corr({k},area)" for k in numeric)
            + " from inputs where cohort='development'"
        ).fetchone()
        summary = c.execute("""select cohort,count(*),count(distinct property_id),median(area),median(age),
          median(assessment_days),median(price),median(price/area),median(comp_n),count(latitude),count(distinct municipality),
          count(distinct subtype),countif(assessment_days>1826) from inputs group by cohort order by 1""").fetchall()
        if not (folder / "field-inventory.json").exists():
            commit(
                folder / "field-inventory.json",
                dict(
                    raw={
                        name: next(
                            (k for k, v in DIRECT.items() if v == name),
                            "join or eligibility"
                            if name in ["PARID", "ASOFDATE", "CLASS"]
                            else "excluded",
                        )
                        for name in header
                    },
                    availability=[
                        {
                            k: m[k]
                            for k in [
                                "observed",
                                "publication",
                                "retrieved_at",
                                "sha256",
                            ]
                        }
                        for m in archives
                    ],
                    current_retrieved=json.loads(
                        CURRENT.with_name("metadata.json").read_bytes()
                    )["retrieved_at"],
                    area_correlations=dict(zip(numeric, corr or (), strict=True)),
                    summary_fields="cohort,events,parcels,median_area,median_age,median_assessment_days,median_price,median_unit_price,median_comps,coordinates,municipalities,subtypes,older_than_1826_days",
                    summary=summary,
                ),
            )
    (folder / "dictionary.partial").replace(path)
