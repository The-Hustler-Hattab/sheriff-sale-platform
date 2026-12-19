"""Regression coverage for historical deed attribution and dated evidence."""

import csv
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from sheriff_pipeline.transactions.analysis import import_csv, prepare
from sheriff_pipeline.transactions.linkage import link


def test_deeds_and_listing_cutoffs(tmp_path: Path) -> None:
    """Repeated consideration, source revisions and later area cannot leak into the sample."""
    path = tmp_path / "sales.csv"
    names = "_id PARID SALEDATE RECORDDATE PRICE DEEDBOOK DEEDPAGE SALECODE SALEDESC".split()
    with path.open("w", newline="") as output:
        w = csv.writer(output)
        w.writerow(names)
        for n in (1, 2, 3):
            w.writerow(
                [
                    n,
                    f"00{n}",
                    "2020-01-01",
                    "2020-01-02",
                    180000,
                    "01",
                    "01",
                    "0",
                    "VALID SALE",
                ]
            )
        for n, sold, page in [
            (4, "2020-01-01", "02"),
            (5, "2020-01-01", "02"),
            (6, "2021-01-01", "03"),
            (7, "2022-01-01", "04"),
            (8, "01/02/2021", "05"),
            (9, "2020-01-01", ""),
        ]:
            w.writerow(
                [n, "001", sold, "2022-01-02", 200000, "02", page, "0", "VALID SALE"]
            )
        for code, desc in [("0", "VALID SALE"), ("3", "LOVE AND AFFECTION SALE")]:
            w.writerow(
                [10, "001", "2021-03-03", "2021-03-04", 120000, "03", "01", code, desc]
            )
    (tmp_path / "identities.csv").write_text("parid,active\n001,True\n")
    (tmp_path / "observations.csv").write_text(
        "parid,source_id,observed,source_modified_at,published_at,downloaded_at,until_date,class_code,area,is_current\n001,1,2026-11-30,2026-12-01,,2026-12-10,,R,1000,True\n"
    )
    (tmp_path / "listings.csv").write_text(
        "parid,sale_property_id,document_type,sale_date,publication,published,upcoming,current_class_code\n001,1,LISTINGS,2021-02-01,2021-01-01,True,False,R\n001,2,LISTINGS,2021-04-01,2021-03-01,False,False,R\n"
    )
    with duckdb.connect() as c:
        prepare(c, import_csv(c, path, "raw"))
        assert c.execute(
            "select consideration from deeds where parcels=3"
        ).fetchone() == (Decimal("180000"),)
        assert c.execute(
            "select count(*) from events where decision='eligible' and amount=180000"
        ).fetchone() == (0,)
        result = link(c, tmp_path, tmp_path)
        assert (
            result["sheriff_strict"],
            result["sheriff_proxy"],
            result["county_proxy"],
        ) == (0, 1, 3)
        assert c.execute("select count(*) from latest_sales").fetchone() == (1,)
        assert c.execute(
            "select count(*) from events where book='03' and decision='eligible'"
        ).fetchone() == (0,)


def test_incomplete_csv_rejected(tmp_path: Path) -> None:
    """A truncated logical row must fail before publishing."""
    p = tmp_path / "broken.csv"
    p.write_text(
        "PARID,SALEDATE,RECORDDATE,PRICE,DEEDBOOK,DEEDPAGE,SALECODE,SALEDESC\n01,2020-01-01\n"
    )
    with duckdb.connect() as c, pytest.raises(ValueError, match="field count"):
        import_csv(c, p, "raw")


def test_dated_membership_interval_and_proxy_cutoff(tmp_path: Path) -> None:
    """Keep vanished memberships and expired versions out of a historical sale."""
    path = tmp_path / "sales.csv"
    path.write_text(
        "PARID,SALEDATE,RECORDDATE,PRICE,DEEDBOOK,DEEDPAGE,SALECODE,SALEDESC\n"
        "001,2019-06-01,2019-06-20,200000,01,01,0,VALID SALE\n"
        "001,2020-06-01,2020-06-02,210000,02,01,0,VALID SALE\n"
        "002,2020-07-01,2020-07-10,190000,03,01,0,VALID SALE\n"
    )
    (tmp_path / "identities.csv").write_text("parid,active\n001,True\n002,True\n")
    (tmp_path / "observations.csv").write_text(
        "parid,source_id,observed,source_modified_at,published_at,downloaded_at,until_date,class_code,area,is_current\n"
        "001,1,2019-01-01,2019-01-02,,2026-01-01,,R,2000,False\n"
        "002,2,2020-01-01,2020-01-02,,2026-01-01,2020-06-01,R,1500,False\n"
    )
    (tmp_path / "listings.csv").write_text(
        "parid,sale_property_id,document_type,sale_date,publication,published,upcoming,current_class_code\n"
        "001,1,LISTINGS,2020-06-01,,True,False,R\n002,2,RESULTS,2020-09-01,,True,False,R\n"
    )
    with duckdb.connect() as c:
        prepare(c, import_csv(c, path, "raw"))
        result = link(c, tmp_path, tmp_path)
        assert result["county_strict"] == result["sheriff_strict"] == 1
        assert c.execute(
            "select basis,public_before_sale,retrieved_before_sale from linked where area_evidence='prior residential area'"
        ).fetchone() == ("auction proxy", True, False)
        assert c.execute(
            "select count(*) from linked where area_evidence='unusable or missing'"
        ).fetchone() == (2,)
