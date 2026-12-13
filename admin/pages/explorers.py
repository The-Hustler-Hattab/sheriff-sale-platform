"""Document, sale, property, and quarantine views with source provenance."""

from decimal import Decimal

import streamlit as st

from admin.jobs import JobRequest, Operation
from admin.queries import MISSING_PROPERTY, Entity, Filters, Record, Scope
from admin.ui import (
    Context,
    action,
    dates,
    describe_filter,
    integer,
    introduction,
    list_page,
    local_pdf,
    option,
    options,
    page_offset,
    pdf_preview,
    query_id,
    related,
    select_record,
    shown,
    table,
)

DOCUMENT_COLUMNS = (
    "id",
    "original_filename",
    "document_type",
    "sale_date",
    "processing_status",
    "is_current",
    "downloaded_at",
    "file_size_bytes",
    "page_count",
    "records_extracted",
    "parser_version",
    "content_hash",
    "source_url",
    "local_availability",
)
SALE_COLUMNS = (
    "id",
    "sale_number",
    "case_number",
    "sale_date",
    "sale_status",
    "cost_and_tax_bid",
    "sale_price",
    "original_filename",
    "source_page_number",
    "is_current",
)
PROPERTY_COLUMNS = (
    "id",
    "property_address",
    "municipality",
    "city",
    "state",
    "zip_code",
    "parcel_ids",
    "sale_number",
    "sale_date",
    "sale_status",
    "source_document_id",
    "source_page_number",
)
FINDING_COLUMNS = (
    "id",
    "source_document_id",
    "original_filename",
    "source_page_number",
    "record_index",
    "reason",
    "category",
    "blocking",
    "parser_version",
    "created_at",
    "resolved_at",
)


def _reprocess(context: Context, document_id: int, key: str) -> None:
    with st.expander("Reprocess this archived document"):
        action(
            context,
            JobRequest(
                operation=Operation.REPROCESS,
                data_dir=context.data_dir,
                document_id=document_id,
                ocr=context.settings.ocr,
            ),
            key=key,
        )


def _doc_link(record: Record) -> None:
    doc = integer(record, "source_document_id")
    page = integer(record, "source_page_number")
    if doc is not None:
        st.link_button(
            f"View source document #{doc}" + (f" · page {page}" if page else ""),
            f"/documents?document={doc}" + (f"&page={page}" if page else ""),
        )


def documents(context: Context) -> None:
    """Search preserved source versions and compare their original PDF to extracted sales."""
    introduction(
        context,
        "Document Explorer",
        "Review each discovered PDF, its processing outcome and the records extracted from it.",
        "Each source_documents row is one source URL and SHA-256 version. Publication status identifies the selected snapshot independently of the latest processing attempt. Local availability checks the configured data directory. The county URL can serve newer bytes than the archive.",
    )
    focus = query_id("document")
    search = st.text_input(
        "Search documents",
        help="Find a filename, source URL, document ID or SHA-256 value.",
    )
    left, right = st.columns(2)
    with left:
        kind = option(options(context)["Document type"], "Document type", "doc-type")
    with right:
        states = ["", "DOWNLOADED", "PROCESSED", "FAILED"]
        status = st.selectbox(
            "Processing status",
            states,
            index=3 if st.query_params.get("status") == "FAILED" else 0,
            format_func=lambda value: value or "All",
            help="Match the latest recorded processing attempt.",
        )
    start, end = dates("documents")
    filters = Filters(
        search=search,
        document_type=kind,
        status=status,
        start=start,
        end=end,
        document_id=focus,
        offset=0 if focus else page_offset("doc-page"),
    )
    page = list_page(context, Entity.DOCUMENTS, filters)
    rows = [
        dict(
            row,
            local_availability="Available"
            if local_pdf(context, row)
            else "Unavailable",
        )
        for row in page.rows
    ]
    if focus:
        st.link_button("Clear document link filter", "/documents")
    table(
        context,
        rows,
        source="source_documents · local filesystem",
        key="documents",
        columns=DOCUMENT_COLUMNS,
        total=page.total,
        filters=describe_filter(filters),
    )
    picked = select_record(
        context, rows, "Inspect document", key=f"pick-document-{focus}", preferred=focus
    )
    if picked is None or (document_id := integer(picked, "id")) is None:
        return
    st.subheader(f"Document #{document_id}")
    with st.expander("Document metadata", expanded=False):
        table(context, [picked], source="source_documents", key="doc-metadata")
    upper = max(integer(picked, "page_count") or query_id("page") or 1, 1)
    page_number = int(
        st.number_input(
            "Original PDF page",
            min_value=1,
            max_value=upper,
            value=min(query_id("page") or 1, upper),
            key=f"page-{document_id}-{focus}",
            help="One-based PDF page number, including any cover page.",
        )
    )
    visual, extracted = st.columns([1.2, 1])
    with visual:
        pdf_preview(
            context, picked, page_number, key=f"doc-{document_id}", download=True
        )
    with extracted:
        st.markdown(f"**Extracted sales on PDF page {page_number}**")
        matches = list_page(
            context,
            Entity.SALES,
            Filters(scope=Scope.HISTORY, document_id=document_id, pdf_page=page_number),
        )
        table(
            context,
            matches.rows,
            source="sale_records",
            columns=SALE_COLUMNS[:8],
            key="doc-extract",
            total=matches.total,
            filters="Sale page range includes the selected PDF page.",
        )
        focal = select_record(
            context,
            matches.rows,
            "Compare a sale",
            key=f"doc-compare-{document_id}-{page_number}",
        )
        if focal:
            st.caption(
                f"Source page {shown(context, focal.get('source_page_number'))} · Court case {shown(context, focal.get('case_number'))}"
            )
            if row_id := integer(focal, "id"):
                st.link_button("Open sale details", f"/sales?sale={row_id}")
    with st.expander("Document revisions"):
        table(
            context,
            related(context, "revisions", picked),
            source="source_documents",
            key="doc-revisions",
            filters="Exact same source URL, newest downloads first. Up to 100 versions.",
        )
    with st.expander("Quarantine findings"):
        result = list_page(context, Entity.FINDINGS, Filters(document_id=document_id))
        table(
            context,
            result.rows,
            source="quarantine_records",
            key="doc-findings",
            columns=FINDING_COLUMNS,
            total=result.total,
        )
        st.link_button(
            "Investigate document findings", f"/quarantine?document={document_id}"
        )
    _reprocess(context, document_id, "doc-reprocess")


def sales(context: Context) -> None:
    """Filter sale snapshots and trace recorded outcomes to the county PDF."""
    introduction(
        context,
        "Sale Explorer",
        "Search extracted sheriff sales and inspect their source and historical appearances.",
        "Published snapshots use current_sale_records. All stored snapshots uses sale_records and can repeat an exact sale number and court case across versions. Cost and tax bid is an amount printed by the sheriff. Sale price is the reported auction outcome. Assessed value is a tax assessment, and market value is an estimate. The source provides neither valuation here.",
    )
    focus = query_id("sale")
    filters_lookup = options(context)
    scope = st.radio(
        "Snapshot scope",
        list(Scope),
        index=1 if focus or st.query_params.get("scope") == "history" else 0,
        horizontal=True,
        help="Published snapshots can include completed auctions. Use all stored snapshots to compare versions.",
    )
    search = st.text_input(
        "Sale number or court case",
        help="Case-insensitive partial search in the two source identifiers.",
    )
    start, end = dates("sales")
    cols = st.columns(3)
    with cols[0]:
        municipality = option(
            filters_lookup["Municipality"], "Municipality", "sale-muni"
        )
    with cols[1]:
        status = option(filters_lookup["Sale status"], "Sale status", "sale-status")
    with cols[2]:
        ordering = st.selectbox(
            "Sort results",
            ["Newest", "Oldest", "Highest bid", "Lowest bid"],
            help="Sorted in PostgreSQL before pagination. Bid sorting puts missing bids last.",
        )
    with st.expander("Bid amount filters"):
        min_bid = st.number_input(
            "Minimum cost and tax bid",
            min_value=0.0,
            value=None,
            help="Include bids at or above this dollar amount.",
        )
        max_bid = st.number_input(
            "Maximum cost and tax bid",
            min_value=0.0,
            value=None,
            help="Include bids at or below this dollar amount.",
        )
    filters = Filters(
        scope=scope,
        start=start,
        end=end,
        search=search,
        municipality=municipality,
        status=status,
        sort=ordering,
        min_bid=Decimal(str(min_bid)) if min_bid is not None else None,
        max_bid=Decimal(str(max_bid)) if max_bid is not None else None,
        sale_id=focus,
        missing="No property rows"
        if st.query_params.get("missing") == "properties"
        else "",
        offset=0 if focus else page_offset("sale-page"),
    )
    page = list_page(context, Entity.SALES, filters)
    source = "current_sale_records" if scope == Scope.CURRENT else "sale_records"
    if focus or filters.missing:
        st.link_button("Clear linked filter", "/sales")
    table(
        context,
        page.rows,
        source=f"{source} · source_documents",
        key="sales",
        columns=SALE_COLUMNS,
        total=page.total,
        filters=describe_filter(filters),
    )
    picked = select_record(
        context, page.rows, "Inspect sale", key=f"pick-sale-{focus}", preferred=focus
    )
    if picked:
        sale_details(context, picked)


def sale_details(context: Context, record: Record) -> None:
    """Render the stored sale and exact sale/case history with source-page links."""
    st.subheader(
        f"Sale {shown(context, record.get('sale_number'))} · {shown(context, record.get('case_number'))}"
    )
    table(
        context,
        [record],
        source="sale_records · source_documents",
        key="sale-detail",
        columns=(
            "sale_number",
            "case_number",
            "sale_date",
            "sale_type",
            "sale_status",
            "sale_status_original",
            "cost_and_tax_bid",
            "sale_price",
            "number_of_tracts",
            "postponed_to_date",
            "comments",
            "source_document_id",
            "source_page_number",
        ),
    )
    _doc_link(record)
    if row_id := integer(record, "id"):
        page = list_page(
            context, Entity.PROPERTIES, Filters(sale_id=row_id, scope=Scope.HISTORY)
        )
        table(
            context,
            page.rows,
            source="sale_properties · sale_records",
            key="sale-properties",
            columns=PROPERTY_COLUMNS,
            total=page.total,
            filters="Properties belonging to this exact sale row. A verified blank source can have zero property rows.",
        )
    history = related(context, "appearances", record)
    st.markdown("**Snapshot timeline**")
    st.caption(
        "Earliest auction first. Each row matches both the sheriff sale number and the court case number. Up to 100 appearances."
    )
    table(
        context, history, source="sale_records · source_documents", key="sale-history"
    )
    if origin := related(context, "document", record):
        with st.expander("Preview the source page"):
            if st.checkbox("Render PDF page", key="sale-render"):
                pdf_preview(
                    context,
                    origin[0],
                    integer(record, "source_page_number") or 1,
                    key="sale-preview",
                )


def properties(context: Context) -> None:
    """Explore property rows and follow exact shared raw parcel identifiers."""
    introduction(
        context,
        "Property Explorer",
        "Browse property rows attached to extracted sales and compare their parcel identifiers.",
        "sale_properties joins to sale_records by sale record ID. parcel_ids is a JSONB array of printable raw strings. Several identifiers can be attached to one row. Shared raw parcel IDs are a useful lead. Similar addresses alone do not establish property identity.",
    )
    lookup = options(context)
    scope = st.radio(
        "Snapshot scope",
        list(Scope),
        index=1 if st.query_params.get("scope") == "history" else 0,
        horizontal=True,
        help="Choose published property rows or every stored revision.",
    )
    text_search = st.text_input(
        "Property or parcel search",
        help="Search address, municipality, ZIP, parcel text, sale number or case.",
    )
    start, end = dates("property")
    cols = st.columns(3)
    with cols[0]:
        municipality = option(lookup["Municipality"], "Municipality", "prop-muni")
    with cols[1]:
        zip_code = st.text_input(
            "ZIP code",
            max_chars=10,
            help="Exact stored ZIP code including leading zeros.",
        )
    with cols[2]:
        selections = ["", *MISSING_PROPERTY]
        requested = st.query_params.get("missing", "")
        missing = st.selectbox(
            "Completeness filter",
            selections,
            index=selections.index(requested) if requested in selections else 0,
            format_func=lambda value: value or "All",
            help="Match a specific missing field or rows with more than one distinct raw parcel ID.",
        )
    filters = Filters(
        scope=scope,
        search=text_search,
        start=start,
        end=end,
        municipality=municipality,
        zip_code=zip_code,
        missing=missing,
        offset=page_offset("property-page"),
    )
    page = list_page(context, Entity.PROPERTIES, filters)
    table(
        context,
        page.rows,
        source="sale_properties · sale_records",
        key="properties",
        columns=PROPERTY_COLUMNS,
        total=page.total,
        filters=describe_filter(filters),
    )
    picked = select_record(context, page.rows, "Inspect property", key="pick-property")
    if picked:
        table(
            context,
            [picked],
            source="sale_properties · sale_records",
            key="property-detail",
            columns=PROPERTY_COLUMNS,
        )
        _doc_link(picked)
        if row := integer(picked, "sale_record_id"):
            st.link_button("Open associated sale", f"/sales?sale={row}")
        if picked.get("parcel_ids"):
            table(
                context,
                related(context, "parcel_matches", picked),
                source="sale_properties · sale_records",
                key="parcel-links",
                filters="Exact shared raw parcel IDs across stored snapshots. Up to 100 records.",
            )
        else:
            st.info(
                "The source supplied no parcel identifier for this property. Address similarity is insufficient to link it to another record."
            )


def quarantine(context: Context) -> None:
    """Inspect validation evidence and retry an archived report explicitly."""
    introduction(
        context,
        "Quarantine",
        "Investigate issues reported by the parser and see which findings can block publication.",
        "quarantine_records retains the source evidence, severity, parser version, and resolution date. A repeated unresolved issue reuses its open fingerprint. A later recurrence after resolution has its own historical occurrence. A failed parse leaves the published snapshot and unresolved history available.",
    )
    focus = query_id("document")
    search = st.text_input(
        "Search reasons and categories",
        value=st.query_params.get("reason", ""),
        help="Search reason, finding category, or original filename.",
    )
    cols = st.columns(3)
    state = cols[0].selectbox(
        "Finding state",
        ["", "Open", "Resolved"],
        index=1 if st.query_params.get("state") == "Open" else 0,
        format_func=lambda value: value or "All",
        help="Open means no resolved timestamp is recorded.",
    )
    severity = cols[1].selectbox(
        "Severity",
        ["", "Blocking", "Nonblocking"],
        index=1 if st.query_params.get("severity") == "Blocking" else 0,
        format_func=lambda value: value or "All",
        help="A blocking finding prevents the attempted snapshot from publishing.",
    )
    document_id = cols[2].number_input(
        "Document ID",
        min_value=1,
        value=focus,
        help="Exact source_documents identifier. Leave empty for all documents.",
    )
    filters = Filters(
        search=search,
        finding_state=state,
        severity=severity,
        document_id=int(document_id) if document_id else None,
        offset=page_offset("quarantine-page"),
    )
    page = list_page(context, Entity.FINDINGS, filters)
    table(
        context,
        page.rows,
        source="quarantine_records · source_documents",
        key="quarantine",
        columns=FINDING_COLUMNS,
        total=page.total,
        filters=describe_filter(filters),
    )
    finding = select_record(context, page.rows, "Inspect finding", key="pick-finding")
    if finding is None:
        return
    if finding.get("blocking"):
        st.error(
            "Blocking finding · the affected processing attempt could not publish."
        )
    else:
        st.warning("Nonblocking finding · a valid snapshot could still publish.")
    st.markdown(shown(context, finding.get("reason")))
    category = finding.get("category")
    remedy = {
        "SOURCE_OMISSION": "Compare the source cells with the payload. A confirmed blank stays blank and needs no manual repair.",
        "DOCUMENT_FAILURE": "Check archived bytes, page count and printed report totals before attempting another run.",
        "PARSER_FAILURE": "Compare the original page with the extracted layout and confirm the parser version supports it.",
        "VALIDATION_FAILURE": "Review the original status, monetary value or date and compare it with the reported validation rule.",
    }.get(
        str(category),
        "Review the archived PDF and the parser version. Older findings may lack specific classification.",
    )
    st.caption(remedy)
    with st.expander("Original evidence", expanded=True):
        st.code(shown(context, finding.get("payload")), language=None)
    _doc_link(finding)
    with st.expander("Finding occurrences"):
        table(
            context,
            related(context, "finding_history", finding),
            source="quarantine_records",
            key="finding-history",
            filters="Same document and fingerprint when available. Legacy history matches reason and recorded location.",
        )
    if origin := related(context, "document", finding):
        with st.expander("Original PDF evidence"):
            original_page = integer(finding, "source_page_number")
            if original_page is None:
                st.info("This document-level finding does not name a PDF page.")
            elif st.checkbox("Render evidence page", key="finding-render"):
                pdf_preview(context, origin[0], original_page, key="finding-preview")
    if doc_id := integer(finding, "source_document_id"):
        _reprocess(context, doc_id, "finding-reprocess")
