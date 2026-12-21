"""Checks for rolling publication safeguards and historically dated evidence."""

from datetime import date
from pathlib import Path

import duckdb
import pytest
from pydantic import ValidationError

from sheriff_pipeline.rolling_market import CompositeWeights, complete_end


def test_recording_watermark_and_configuration() -> None:
    """The last complete month respects the observed tail and the minimum lag."""
    assert complete_end(date(2026, 12, 8), 59.1) == date(2026, 9, 30)
    assert complete_end(date(2026, 12, 8), 90.1) == date(2026, 8, 31)
    with pytest.raises(ValidationError):
        CompositeWeights(turnover=75)


def test_dated_inventory_and_confidence() -> None:
    """Replicate historical samples and confirm that a later inventory cannot leak back."""
    sql = Path(__file__).parents[1] / "src/sheriff_pipeline/rolling_market.sql"
    with duckdb.connect() as db:
        db.execute("""CREATE TABLE geography AS SELECT 'municipality' AS level,i::varchar code
            FROM range(5) g(i) UNION ALL SELECT 'county','42003'""")
        db.execute("""CREATE TABLE sales AS SELECT level,code,(i*100+month)::varchar parcel_key,
            DATE '2018-01-01' + CAST(month AS INTEGER)* INTERVAL 1 MONTH sold, sold recorded,
            200000 price, 150 ppsf FROM geography CROSS JOIN range(36) s(month)
            CROSS JOIN range(6) n(i)""")
        db.execute("""CREATE TABLE periods AS SELECT * FROM (VALUES
            (DATE '2020-12-31'),(DATE '2021-01-31')) d(cutoff)""")
        db.execute("""CREATE TABLE inventory AS SELECT DATE '2021-01-01' observed,
            'test' digest,level,code,500 n FROM geography""")
        for name, weight in CompositeWeights().model_dump().items():
            db.execute(f"SET VARIABLE weight_{name} = ?", [weight])
        db.execute(sql.read_text())
        rows = db.sql("""SELECT cutoff,confidence,inventory,activity_score,turnover
            FROM published WHERE level='municipality' AND code='0' AND months=12
            ORDER BY cutoff""").fetchall()
        assert rows[0][1:] == ("Limited", None, None, None)
        # County recorded no eligible sale in January, so the annual rank is withheld.
        assert rows[1][1:4] == ("High", 500, None)
        assert rows[1][4] == pytest.approx(13.2)
        # Reuse the same geography with distinct sample counts at every threshold.
        for table in (
            "published",
            "ranked",
            "measured",
            "regularity",
            "grouped",
            "windows",
        ):
            db.execute(f"DROP TABLE {table}")
        db.execute("""DELETE FROM sales WHERE level='municipality' AND
            (CAST(code AS INTEGER) IN (0,1,2,3)) AND parcel_key IN
            (SELECT parcel_key FROM (SELECT code,parcel_key,
            row_number() OVER(PARTITION BY code,year(sold) ORDER BY
                parcel_key::integer/100,month(sold)) seq
            FROM sales WHERE level='municipality') r
            WHERE r.code=sales.code AND seq>CASE r.code
                WHEN '0' THEN 4 WHEN '1' THEN 19 WHEN '2' THEN 20 ELSE 59 END)""")
        db.execute("UPDATE inventory SET observed=DATE '2020-12-01'")
        db.execute(sql.read_text())
        evidence = db.sql("""SELECT transactions, confidence FROM published
            WHERE level='municipality' AND cutoff=DATE '2020-12-31' AND months=12
            ORDER BY code""").fetchall()
        assert evidence == [
            (4, "Insufficient Data"),
            (19, "Limited"),
            (20, "Moderate"),
            (59, "Moderate"),
            (72, "High"),
        ]
