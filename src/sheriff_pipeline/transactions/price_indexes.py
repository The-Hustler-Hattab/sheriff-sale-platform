"""Official index archives, validated observations and complete calendar quarters."""

import csv
import io
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from enum import StrEnum
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, Field

from sheriff_pipeline.assessments.csv_layout import file_hash


class SeriesId(StrEnum):
    """Separate housing, primary inflation and sensitivity measures."""

    HPI = "ATNHPIUS38300Q"
    CPI = "CUUR0100SA0"
    SENSITIVITY = "CUUR0120SA0"


class Quarter(BaseModel, frozen=True):
    """Validated calendar quarter, independent of recording date."""

    year: int = Field(ge=1900, le=2199)
    quarter: int = Field(ge=1, le=4)

    @classmethod
    def parse(cls, value: str) -> "Quarter":
        """Accept explicit YYYYQn or YYYY-Qn, never a guessed date."""
        match = re.fullmatch(r"(\d{4})-?Q([1-4])", value)
        if not match:
            raise ValueError("Reference quarter must be YYYYQ1 through YYYYQ4.")
        return cls(year=int(match[1]), quarter=int(match[2]))

    @classmethod
    def of(cls, value: date) -> "Quarter":
        """Assign a sale or monthly observation to its calendar quarter."""
        return cls(year=value.year, quarter=(value.month - 1) // 3 + 1)

    @property
    def start(self) -> date:
        return date(self.year, 3 * self.quarter - 2, 1)

    @property
    def next_start(self) -> date:
        return date(self.year + (self.quarter == 4), self.quarter % 4 * 3 + 1, 1)

    @property
    def end(self) -> date:
        """Last calendar day, for an inclusive historical cutoff."""
        return self.next_start - timedelta(days=1)

    def __str__(self) -> str:
        return f"{self.year}Q{self.quarter}"


class IndexPoint(BaseModel):
    """Original provider period and numeric value; explicit gaps stay null."""

    period: date
    value: Decimal | None


class RawIndexFile(BaseModel):
    """Immutable response provenance; no API key is required or recorded."""

    filename: str
    url: str
    sha256: str
    retrieved_at: datetime
    last_modified: str | None = None


class IndexSnapshot(BaseModel):
    """A named provider series with its observed vintage and limitations."""

    series_id: SeriesId
    provider: str
    geography: str
    frequency: str
    seasonal_adjustment: str = "Not seasonally adjusted"
    units: str
    coverage: str
    revision_policy: str
    vintage: str
    available_by: datetime
    availability_evidence: str
    files: list[RawIndexFile]
    points: list[IndexPoint]


class IndexBundle(BaseModel):
    """All three independent source snapshots required for a reproducible run."""

    version: str = "official-price-index-archive-v1"
    series: list[IndexSnapshot]


class BlsPoint(BaseModel):
    """BLS API period fields, validated before conversion to decimal values."""

    year: int
    period: str
    value: str


class BlsSeries(BaseModel):
    """One named series in the official API envelope."""

    seriesID: str
    data: list[BlsPoint]


class BlsResults(BaseModel):
    """Official API result collection."""

    series: list[BlsSeries]


class BlsResponse(BaseModel):
    """Success status and returned data must agree before use."""

    status: str
    message: list[str]
    Results: BlsResults


def positive(value: str) -> Decimal | None:
    """Missing provider markers are gaps; nonpositive or malformed values are errors."""
    if value.strip() in ("", "-", "."):
        return None
    try:
        number = Decimal(value.strip())
    except InvalidOperation as exc:
        raise ValueError("Malformed index observation.") from exc
    if not number.is_finite() or number <= 0:
        raise ValueError("Index observations must be finite and positive.")
    return number


def parse_fhfa(payload: str) -> list[IndexPoint]:
    """Read the official headerless MSA all-transactions layout, CBSA 38300 only."""
    points: list[IndexPoint] = []
    for row in csv.reader(io.StringIO(payload)):
        if not row or len(row) < 2 or row[1].strip() != "38300":
            continue
        if len(row) != 6 or row[0].strip() != "Pittsburgh, PA":
            raise ValueError("Unexpected FHFA Pittsburgh series layout/geography.")
        quarter = Quarter(year=int(row[2]), quarter=int(row[3]))
        points.append(IndexPoint(period=quarter.start, value=positive(row[4])))
    if not points:
        raise ValueError("Requested Pittsburgh FHFA series was not found.")
    return points


def parse_bls(payload: bytes, series: SeriesId) -> list[IndexPoint]:
    """Read only the requested monthly CPI series; annual M13 is not a month."""
    response = BlsResponse.model_validate_json(payload)
    if response.status != "REQUEST_SUCCEEDED" or len(response.Results.series) != 1:
        raise ValueError("BLS did not return one successful series response.")
    result = response.Results.series[0]
    if result.seriesID != series:
        raise ValueError("BLS series ID differs from the requested series.")
    points: list[IndexPoint] = []
    for row in result.data:
        if row.period == "M13":
            continue
        if not re.fullmatch(r"M(0[1-9]|1[012])", row.period):
            raise ValueError("Unexpected BLS monthly period.")
        points.append(
            IndexPoint(
                period=date(row.year, int(row.period[1:]), 1), value=positive(row.value)
            )
        )
    if not points:
        raise ValueError("BLS response contains no monthly observations.")
    return points


def quarterly(snapshot: IndexSnapshot) -> dict[str, Decimal]:
    """Require unique periods and all three CPI months; never impute gaps."""
    seen: set[date] = set()
    groups: dict[str, list[IndexPoint]] = {}
    for point in snapshot.points:
        if point.period in seen or point.period.day != 1:
            raise ValueError("Duplicate or invalid index observation period.")
        seen.add(point.period)
        if point.value is not None and (
            not point.value.is_finite() or point.value <= 0
        ):
            raise ValueError("Index observations must be finite and positive.")
        q = Quarter.of(point.period)
        if snapshot.series_id == SeriesId.HPI and point.period != q.start:
            raise ValueError("FHFA observation is not a quarterly period.")
        groups.setdefault(str(q), []).append(point)
    result: dict[str, Decimal] = {}
    for key, group in groups.items():
        expected = 1 if snapshot.series_id == SeriesId.HPI else 3
        values = [p.value for p in group if p.value is not None]
        if len(group) == expected and len(values) == expected:
            with localcontext() as context:
                context.prec = 50
                result[key] = sum(values, Decimal(0)) / expected
    if not result:
        raise ValueError("Index has no complete usable quarters.")
    return result


def load_indexes(folder: Path) -> IndexBundle:
    """Verify raw response hashes and reparse them, rather than trusting normalized edits."""
    bundle = IndexBundle.model_validate_json((folder / "manifest.json").read_bytes())
    if {s.series_id for s in bundle.series} != set(SeriesId) or len(bundle.series) != 3:
        raise ValueError(
            "Index archive must contain exactly the three requested series."
        )
    for snapshot in bundle.series:
        parsed: list[IndexPoint] = []
        for source in snapshot.files:
            path = (folder / source.filename).resolve()
            if (
                not path.is_relative_to(folder.resolve())
                or file_hash(path) != source.sha256
            ):
                raise ValueError("Index archive path or source hash mismatch.")
            if (
                source.retrieved_at.tzinfo is None
                or snapshot.available_by.tzinfo is None
            ):
                raise ValueError("Index provenance requires timezone-aware timestamps.")
            parsed.extend(
                parse_fhfa(path.read_text(encoding="utf-8-sig"))
                if snapshot.series_id == SeriesId.HPI
                else parse_bls(path.read_bytes(), snapshot.series_id)
            )
        if not snapshot.files or sorted(parsed, key=lambda p: p.period) != sorted(
            snapshot.points, key=lambda p: p.period
        ):
            raise ValueError(
                "Normalized index values disagree with archived provider bytes."
            )
        # A retrieval proves availability by retrieval time, not by an earlier release guess.
        if snapshot.available_by != max(f.retrieved_at for f in snapshot.files):
            raise ValueError("Unverified index-vintage availability timestamp.")
        quarterly(snapshot)
    return bundle


def download_indexes(root: Path) -> Path:
    """Archive direct FHFA and BLS responses, without substituting other series."""
    folder = (
        root
        / "raw/transactions/price-indexes"
        / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    )
    folder.mkdir(parents=True)
    snapshots: list[IndexSnapshot] = []
    year = datetime.now(ZoneInfo("America/New_York")).year
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        for series in SeriesId:
            urls = (
                [
                    "https://www.fhfa.gov/hpi/download/quarterly_datasets/hpi_at_metro.csv"
                ]
                if series == SeriesId.HPI
                else [
                    f"https://api.bls.gov/publicAPI/v2/timeseries/data/{series}?startyear={start}&endyear={min(start + 9, year)}"
                    for start in range(
                        2012 if series == SeriesId.CPI else 2017, year + 1, 10
                    )
                ]
            )
            files: list[RawIndexFile] = []
            points: list[IndexPoint] = []
            for ordinal, url in enumerate(urls):
                response = client.get(url)
                response.raise_for_status()
                path = (
                    folder
                    / f"{series}-{ordinal}.{'csv' if series == SeriesId.HPI else 'json'}"
                )
                path.write_bytes(response.content)
                retrieved = datetime.now(UTC)
                files.append(
                    RawIndexFile(
                        filename=path.name,
                        url=url,
                        sha256=file_hash(path),
                        retrieved_at=retrieved,
                        last_modified=response.headers.get("last-modified"),
                    )
                )
                points.extend(
                    parse_fhfa(response.text)
                    if series == SeriesId.HPI
                    else parse_bls(response.content, series)
                )
            snapshots.append(
                IndexSnapshot(
                    series_id=series,
                    provider="FHFA" if series == SeriesId.HPI else "BLS",
                    geography="Pittsburgh, PA MSA (CBSA 38300)"
                    if series == SeriesId.HPI
                    else "Northeast urban"
                    if series == SeriesId.CPI
                    else "Middle Atlantic urban (NJ, NY, PA)",
                    frequency="Quarterly"
                    if series == SeriesId.HPI
                    else "Monthly; complete three-month quarter average",
                    units="1995Q1=100"
                    if series == SeriesId.HPI
                    else "1982-84=100"
                    if series == SeriesId.CPI
                    else "December 2017=100",
                    coverage="Single-family Enterprise mortgage purchase and refinance/appraisal observations; regional, not individual appreciation"
                    if series == SeriesId.HPI
                    else "All items, all urban consumers; consumer purchasing power, not house-price appreciation",
                    revision_policy="Historical estimates revised with new repeat transactions and mortgage data"
                    if series == SeriesId.HPI
                    else "Not-seasonally-adjusted CPI generally final when published; corrections remain possible",
                    vintage=f"Provider snapshot retrieved {files[-1].retrieved_at.isoformat()}; no immutable release identifier supplied",
                    available_by=max(f.retrieved_at for f in files),
                    availability_evidence="Observed provider bytes at retrieval; HTTP Last-Modified retained as a hint only, not historical vintage proof",
                    files=files,
                    points=sorted(points, key=lambda p: p.period),
                )
            )
    bundle = IndexBundle(series=snapshots)
    (folder / "manifest.json").write_text(
        bundle.model_dump_json(indent=2), encoding="utf-8"
    )
    load_indexes(folder)
    return folder
