"""Official sales resources and archive selection."""

import csv
import json
from pathlib import Path

from sheriff_pipeline.assessments.csv_layout import file_hash, inspect_layout
from sheriff_pipeline.assessments.source import (
    AssessmentError,
    Catalog,
    Resource,
    atomic_text,
    discover,
    download,
    http_client,
    newest,
)
from sheriff_pipeline.settings import Settings
from sheriff_pipeline.transactions.datastore import fetch, paginate

COMBINED = "5bbe6c55-bce6-4edb-9d04-68edeb6bf7b1"


def inputs(
    settings: Settings,
    root: Path,
    year: int | None,
    *,
    refresh: bool,
    catalog_only: bool = False,
) -> Path:
    """Resolve a verified catalog resource and reuse its local immutable archive."""
    catalog_path = root / "raw/transactions/catalog.json"
    with http_client(settings.assessment_timeout) as client:
        if refresh or not catalog_path.exists():
            catalog = discover(client, "real-estate-sales")
            atomic_text(catalog_path, catalog.model_dump_json(indent=2))
        else:
            catalog = Catalog.model_validate_json(catalog_path.read_bytes())
        if catalog_only:
            return catalog_path
        resources: list[Resource] = [
            r
            for r in catalog.resources
            if (
                r.year == year and r.name.endswith("Property Sales Transactions")
                if year
                else r.id == COMBINED
            )
        ]
        if len(resources) != 1:
            raise ValueError(
                "No unique sales CSV for this year in the official catalog."
            )
        resource = resources[0]
        folder = catalog_path.parent / (str(year) if year else "combined")
        previous = newest(root, resource, archive_folder=folder)
        if previous and file_hash(previous[0]) != previous[1].sha256:
            raise AssessmentError(
                "Cached transaction archive failed its SHA-256 check."
            )
        if previous and not refresh:
            return previous[0]
        expected, _ = fetch(client, resource, 0, 0)
        headers = [col.id for col in expected.fields]

        def validate(path: Path) -> None:
            layout = inspect_layout(path, "none")
            if layout.columns != headers:
                raise AssessmentError("The dump columns differ from DataStore.")
            with path.open(encoding=layout.encoding, newline="") as source:
                reader = csv.reader(source)
                next(reader)
                count = 0
                for count, row in enumerate(reader, 1):
                    if len(row) != len(headers):
                        raise AssessmentError("Truncated sales record in dump.")
            if not count or count != expected.total:
                raise AssessmentError("Bulk dump count differs from DataStore.")

        try:
            path, _ = download(
                client,
                root,
                catalog,
                resource,
                retries=settings.assessment_retries,
                archive_folder=folder,
                validate_file=validate,
            )
        except AssessmentError:
            return paginate(
                client, resource, catalog, folder, settings.assessment_retries
            )
        atomic_text(
            path.parent / "validation.json",
            json.dumps({"headers": headers, "datastore_rows": expected.total}),
        )
        return path
