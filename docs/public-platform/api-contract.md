# Public API

The versioned read API uses /api/v1. OpenAPI documents field names, nullability, filter bounds and pagination. Listings, calendar, map, filters, permanent property identities and occurrence details share one publication. A null numeric value means unknown. Dollar amounts are nominal decimal strings. Market estimates require a dated, versioned validated point and interval with coverage and methodology.

Requests use bound values and allowlisted sort keys. Each paged endpoint enforces a limit. Validation returns 422, unknown identities return 404 and an unavailable publication returns 503. Responses exclude source payloads, names, review notes and local file paths.
