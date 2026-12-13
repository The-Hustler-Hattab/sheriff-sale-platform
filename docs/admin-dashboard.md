# Local administration dashboard

The dashboard is a localhost developer interface for the sheriff sale pipeline. Use it to inspect the real configured PostgreSQL schema, run existing commands, and trace extracted data back to a local PDF.

## Start

```powershell
uv sync --group admin
uv run --group admin streamlit run admin/app.py --server.address 127.0.0.1
```

Open the localhost address printed by Streamlit. Windows users can also use `.\admin\start.ps1`. The existing `POSTGRES_URL`, `POSTGRES_SCHEMA` and `SHERIFF_DATA_DIR` settings apply. The database must be at the current migration revision for the Overview and Data Quality pages. Database diagnostics remain available for checking the revision. Verify the displayed database and schema before approving a write.

The optional `admin` dependency group contains Streamlit, Plotly and the interactive tooling. The production image installs the pipeline without this group. Kubernetes continues to use the normal CLI and its scheduled batch jobs.

## Pages and workflows

| Page | Workflow |
| --- | --- |
| Overview | Check connection and freshness, view unfiltered profile totals, and filter the PostgreSQL activity charts. |
| Pipeline | Select and validate a CLI action, or inspect an earlier run and its redacted output. |
| Documents | Search source versions, preview one archived page, compare its extracted rows, and inspect findings or revisions. |
| Sales | Select published or historical rows, filter and sort in PostgreSQL, then follow a sale/case pair through document snapshots. |
| Properties | Browse property rows and trace exact shared raw parcel identifiers. |
| Quarantine | Open an issue, inspect the stored evidence and original PDF page, and explicitly request reprocessing. |
| Data Quality | Compare completeness, distinct keys, recorded validity findings, structural consistency, and timeliness. |
| Database | Review revision, privileges, counts and sizes. Run connectivity, status, validation, or SQLite dry-run commands. |
| Architecture | Follow workflow, versioning and table diagram views. Trace a real sale to its archived PDF page. |
| Documentation | Use My First Ingestion, terminology search, CLI examples and maintained repository references. |
| Settings | Review the selected target, local data directory, tool versions and installed parser capabilities. |

Learning Mode is enabled for new sessions. Toggle it in the sidebar to collapse the educational explanations. Tooltips, filters, effects and status messages remain available in either mode.

## Jobs and storage

The dashboard starts one allowlisted local worker per data directory. The worker runs the existing CLI with validated options. It writes job state and redacted output to `admin-jobs/` inside the data directory. Active worker identities use both PID and process birth time. After a dashboard restart, the monitor reads the recorded state and reports an interrupted job if the worker and final result are unavailable. The worker uses the same PostgreSQL advisory lock as any other CLI operation.

Actions that write to PostgreSQL require confirmation of the shown database and schema. The database page provides read-only management commands. CLI schema upgrades remain an explicit operation outside the dashboard. The dashboard retains Streamlit's built-in protection settings and binds to localhost. It displays sanitized settings and redacts connection strings and configured passwords from job output. Keep the local data directory under your own account's control.

Most explorer lists show 25 SQL-filtered rows per page. Related records are exact-key lookups capped at 100. To change the short query cache interval, set `SHERIFF_ADMIN_CACHE_TTL` to a number of seconds between 1 and 300. The default is 30. Use Refresh data after a change made through another tool. Locally observed job completion also clears cached reads.

PDF previews render only the requested page. Missing files can occur when a Kubernetes job wrote to another volume. The official source link may serve newer bytes. The dashboard does not join property rows by address alone and does not provide valuation or external enrichment.

## Troubleshooting

- If a page cannot query PostgreSQL, open Database to check the schema and pending revisions.
- If the PDF preview is unavailable, check `SHERIFF_DATA_DIR` and confirm that the archived relative path exists locally.
- If a run exits nonzero, read its final JSON and follow the source document or quarantine reference. The preserved snapshot can still be current.
- To enable rendered discovery, install Chromium with `uv run playwright install chromium`. To enable eligible OCR, install Tesseract on PATH.
- If freshness or trends are unavailable, run an ingestion or profile explicitly and retain its JSON report. Source discovery by itself does not persist a discovery timestamp.

## Verification

Dashboard integration tests use `TEST_POSTGRES_URL`. Set it to a disposable database. Use the same optional PDF fixture settings as the pipeline suite. Run the checks with the admin group installed.

```powershell
uv run --group admin ruff format .
uv run --group admin ruff check .
uv run --group admin mypy --strict src admin tests
uv run --group admin pytest
```

